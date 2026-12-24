"""Vector, full-text, and attribute scoring for the public query API."""

import base64
import heapq
import math
import re
from collections import Counter
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from datetime import UTC, datetime

import numpy as np

from .deadline import check, checked
from .schema import is_vector_type, parse_datetime, type_of
from .text import tokenize as tokenize
from .text import tokenize_query


def _number(value):
    if type(value) not in (int, float):
        raise ValueError("expected finite number")
    try:
        if math.isfinite(value):
            return float(value)
    except OverflowError:
        pass
    raise ValueError("expected finite number")


def _schema_config(schema, field):
    config = schema.get(field)
    return config if isinstance(config, dict) else {"type": config}


def _bm25_query(field, query, schema, options=None):
    config = _schema_config(schema, field).get("full_text_search")
    if config is None or config is False:
        unknown = "" if field in schema else f": unknown attribute {field!r}"
        raise ValueError(f"{field} must have full_text_search enabled{unknown}")
    if options is None:
        options = {}
    if (
        not isinstance(options, dict)
        or set(options) - {"last_as_prefix"}
        or type(options.get("last_as_prefix", False)) is not bool
    ):
        raise ValueError("invalid BM25 options")
    if isinstance(query, str):
        length = len(query)
    elif isinstance(query, (list, tuple)):
        length = sum(len(term) for term in query if isinstance(term, str))
    else:
        length = 0
    if length > 8192:
        raise ValueError("Full-text query exceeds 8192 characters")
    tokens, prefix = tokenize_query(query, config, last_as_prefix=options.get("last_as_prefix", False))
    query_terms = Counter(tokens)
    opts = config if isinstance(config, dict) else {}
    k1 = _number(opts.get("k1", 1.2))
    b = _number(opts.get("b", 0.75))
    k3 = _number(opts.get("k3", 8.0))
    if k1 <= 0 or k3 <= 0 or not 0 <= b <= 1:
        raise ValueError("invalid BM25 parameters")
    return config, query_terms, prefix, k1, b, k3


@dataclass
class BM25Field:
    total: int
    frequencies: Counter
    documents: dict
    lengths: dict


@dataclass
class BM25Corpus:
    population: int
    fields: dict[str, BM25Field]
    # {id(clause): IDs} for clauses of the rank expression that match no other documents.
    matching: dict = dataclass_field(default_factory=dict)


def bm25_page(ids, corpus, expr, schema, needed):
    """Select the top unfiltered posting IDs with the same tie order as rank()."""
    field, _, query, *options = expr
    scores = _bm25(ids, corpus, field, query, schema, *options, ids_only=True)
    hits = ((-_number(score), key) for key, score in zip(ids, scores, strict=True) if score != 0)
    return [str(key) for _, key in heapq.nsmallest(needed, hits)]


def _bm25_weights(query_terms, frequencies, population, k3):
    """IDF times query-term saturation of each distinct query term, in query order.

    A document frequency never exceeds the population, so the argument of log1p is positive and
    every weight is greater than zero, also for a term that every document contains.
    """
    return {
        term: math.log1p((population - frequencies[term] + 0.5) / (frequencies[term] + 0.5))
        * (qtf * (k3 + 1) / (qtf + k3))
        for term, qtf in query_terms.items()
    }


def _bm25_contributions(weight, frequencies, lengths, mean_length, k1, b):
    """One term's share of ``_bm25``'s score for float64 arrays of tf (at least 1) and length."""
    with np.errstate(over="ignore", invalid="ignore", divide="ignore"):
        normalizer = k1 * (1 - b + b * lengths / mean_length)
        return weight * frequencies * (k1 + 1) / (frequencies + normalizer)


def _require_finite(scores):
    if not np.isfinite(scores).all():
        raise ValueError("expected finite number")
    return scores


class BM25Union:
    """Scores of an exact-term BM25 leaf over many documents, bit-identical to ``_bm25``.

    Each document has a slot. ``add`` must be called for each document's terms in the order of
    ``terms``, the order in which ``_bm25`` sums them; a term the document lacks is left out.

    Why the result is exact: every contribution is computed by the same IEEE operations in the same
    order as in ``_bm25``. ``_bm25`` adds them with the builtin ``sum``, which since Python 3.12
    does not round after each float addition but carries the lost low-order part in a second
    variable (Neumaier's algorithm) and adds it at the end. ``add`` performs that algorithm's step
    per slot. ``sum`` starts from integer 0 and its first step returns the first contribution
    unchanged with no compensation, which is also what the step yields from (0.0, 0.0).
    Contributions are never negative (see _bm25_weights), so no signed zero can appear, and adding
    the prefix score 0.0 is exact.
    """

    def __init__(self, corpus, expr, schema, slots):
        """Prepare ``slots`` empty documents; a leaf with a prefix is not accepted."""
        field, _, query, *options = expr
        _, query_terms, prefix, self._k1, self._b, k3 = _bm25_query(field, query, schema, *options)
        if prefix is not None:
            raise ValueError("BM25Union requires exact terms")
        stats = corpus.fields[field]
        self._mean_length = stats.total / corpus.population or 1.0
        self._weights = _bm25_weights(query_terms, stats.frequencies, corpus.population, k3)
        self.terms = list(query_terms)
        self._sums = np.zeros(slots)
        self._lost = np.zeros(slots)

    def add(self, term, slots, frequencies, lengths):
        """Add one term's contribution to distinct ``slots``, from float64 arrays aligned with them."""
        added = _bm25_contributions(
            self._weights[term], frequencies, lengths, self._mean_length, self._k1, self._b
        )
        sums = self._sums[slots]
        with np.errstate(over="ignore", invalid="ignore"):
            totals = sums + added
            self._lost[slots] += np.where(
                np.abs(sums) >= np.abs(added), (sums - totals) + added, (added - totals) + sums
            )
        self._sums[slots] = totals

    def scores(self, used):
        """Scores of the first ``used`` slots; non-finite ones raise ValueError like ``rank``.

        An infinite or NaN partial sum stays non-finite, so checking the end result is enough.
        """
        with np.errstate(over="ignore", invalid="ignore"):
            return _require_finite(self._sums[:used] + self._lost[:used])


def bm25_term_scores(frequencies, lengths, corpus, expr, schema):
    """Scores of one exact-term BM25 leaf over indexed documents, equal to ``_bm25``.

    ``frequencies`` and ``lengths`` are float64 arrays with one entry per document, holding
    the term frequency of the leaf's only distinct term (at least 1) and the document length.
    Every operation is the same IEEE operation, in the same order, that ``_bm25`` applies to
    one document, so each score is bit-identical. Non-finite scores raise ValueError like
    ``rank``. A leaf with a prefix or more than one distinct term is not accepted.
    """
    field, _, query, *options = expr
    _, query_terms, prefix, k1, b, k3 = _bm25_query(field, query, schema, *options)
    if prefix is not None or len(query_terms) != 1:
        raise ValueError("bm25_term_scores requires exactly one exact term")
    stats = corpus.fields[field]
    population = corpus.population
    if not population:
        return np.zeros(len(lengths))
    mean_length = stats.total / population or 1.0
    ((_, weight),) = _bm25_weights(query_terms, stats.frequencies, population, k3).items()
    # `_bm25` adds this to an integer 0 and then the 0.0 prefix score; both are exact.
    return _require_finite(_bm25_contributions(weight, frequencies, lengths, mean_length, k1, b))


def _bm25(rows, corpus, field, query, schema, options=None, *, ids_only=False):
    config, query_terms, prefix, k1, b, k3 = _bm25_query(field, query, schema, options)
    indexed = isinstance(corpus, BM25Corpus)
    if indexed:
        stats = corpus.fields[field]
        population = corpus.population
        documents, total, doc_freq = stats.documents, stats.total, stats.frequencies
    else:
        documents = {row["id"]: Counter(tokenize(row.get(field), config)) for row in checked(corpus)}
        population = len(documents)
        total = sum(words.total() for words in documents.values())
        doc_freq = Counter(term for words in documents.values() for term in words if term in query_terms)
    if not population or (not query_terms and prefix is None):
        return [0.0] * len(rows)
    mean_length = total / population or 1.0
    term_weight = _bm25_weights(query_terms, doc_freq, population, k3)
    scores = []
    for row in checked(rows):
        key = row if ids_only else row["id"]
        words = documents.get(key)
        if words is None:
            words = Counter() if indexed else Counter(tokenize(row.get(field), config))
        length = stats.lengths.get(key, 0) if indexed else words.total()
        normalizer = k1 * (1 - b + b * length / mean_length)
        exact_score = sum(
            weight * frequency * (k1 + 1) / (frequency + normalizer)
            for term, weight in term_weight.items()
            if (frequency := words.get(term))
        )
        prefix_score = (
            1.0 if prefix is not None and any(term.startswith(prefix) for term in words) else 0.0
        )
        scores.append(exact_score + prefix_score)
    return scores


def _late_interaction(rows, field, query, metric, dim):
    if not isinstance(query, (list, tuple)) or not query:
        raise ValueError("late-interaction query requires an array of vectors")
    if any(not isinstance(token, (list, tuple)) or len(token) != dim for token in query):
        raise ValueError("query vector dimension does not match schema")
    query = np.asarray([[_number(n) for n in token] for token in query])
    if metric not in {"cosine_distance", "euclidean_squared"}:
        raise ValueError(f"unknown distance metric: {metric}")
    q_norms = np.linalg.norm(query, axis=1)
    pairs = []
    for row in checked(rows):
        if not row.get(field):
            continue
        tokens = np.asarray(row[field], dtype=np.float64)
        if tokens.ndim != 2 or tokens.shape[1] != dim:
            raise ValueError("stored token vector dimension does not match schema")
        token_norms = np.linalg.norm(tokens, axis=1)
        score = 0.0
        with np.errstate(over="ignore", invalid="ignore"):
            for query_token, q_norm in zip(query, q_norms):
                if metric == "cosine_distance":
                    divisor = token_norms * q_norm
                    similarities = np.divide(
                        tokens @ query_token, divisor, where=divisor != 0, out=np.zeros(len(tokens))
                    )
                    score += 1 - np.clip(np.max(similarities), -1, 1)
                else:
                    diff = tokens - query_token
                    score += np.min(np.einsum("ij,ij->i", diff, diff))
        pairs.append((row, _number(float(score))))
    return sorted(pairs, key=lambda pair: (pair[1], pair[0]["id"]))


def dense_query(query, vector_type, dim):
    if isinstance(query, str):
        try:
            decoded = base64.b64decode(query, validate=True)
            query = np.frombuffer(decoded, dtype="<f4")
        except ValueError as exc:
            raise ValueError("invalid base64 float32 query vector") from exc
    elif isinstance(query, (list, tuple)):
        query = np.asarray([_number(n) for n in query])
    else:
        raise ValueError("query vector must be an array or base64-encoded float32")
    if not len(query) or not np.isfinite(query).all():
        raise ValueError("query vector must contain finite values")
    if (
        dim
        and vector_type.endswith("i8")
        and (np.any(query != np.trunc(query)) or np.any(query < -128) or np.any(query > 127))
    ):
        raise ValueError("Invalid i8 coordinates")
    if dim and int(dim.group(2)) != len(query):
        raise ValueError("query vector dimension does not match schema")
    return query


def dense_distances(matrix, query, metric):
    # Row by row rather than BLAS matmul, whose rounding depends on how many rows are scored.
    with np.errstate(over="ignore", invalid="ignore"):
        if metric == "euclidean_squared":
            squared = matrix - query
            np.square(squared, out=squared)
            return squared.sum(axis=1)
        dots = np.einsum("ij,j->i", matrix, query)
        if metric == "dot_product":
            distances = -dots
        else:
            denominator = np.linalg.norm(matrix, axis=1) * np.linalg.norm(query)
            similarity = np.divide(dots, denominator, where=denominator != 0, out=np.zeros(len(matrix)))
            distances = 1 - np.clip(similarity, -1, 1)
    return distances


def _dense(rows, field, query, metric, schema):
    column = _schema_config(schema, field)
    vector_type = column.get("type")
    if isinstance(column.get("ann"), dict):
        metric = column["ann"].get("distance_metric", metric)
    dim = re.fullmatch(r"(\[\])?\[(\d+)\](?:f16|f32|i8)", vector_type or "")
    if dim and dim.group(1):
        return _late_interaction(rows, field, query, metric, int(dim.group(2)))
    query = dense_query(query, vector_type, dim)
    if metric not in {"cosine_distance", "euclidean_squared", "dot_product"}:
        raise ValueError(f"unknown distance metric: {metric}")
    present = [row for row in checked(rows) if row.get(field) is not None]
    if not present:
        return []
    if any(
        not isinstance(row[field], (tuple, list)) or len(row[field]) != len(query) for row in present
    ):
        message = "query vector dimension does not match stored vectors"
        if not is_vector_type(vector_type):
            message += f": {field!r} is not a vector attribute"
            if embed := column.get("embed"):
                message += f"; rank by its vector attribute {embed['attribute']!r}"
        raise ValueError(message)
    matrix = np.asarray([row[field] for row in present], dtype=np.float64)
    check()
    distances = dense_distances(matrix, query, metric)
    check()
    if not np.isfinite(distances).all():
        raise ValueError("non-finite vector distance")
    return sorted(zip(present, distances.tolist()), key=lambda pair: (pair[1], pair[0]["id"]))


def _duration(value):
    if isinstance(value, str):
        match = re.fullmatch(r"(\d+(?:\.\d+)?)([smhdw])", value)
        if not match:
            raise ValueError("invalid duration")
        units = {"s": 1000, "m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}
        return float(match[1]) * units[match[2]]
    return _number(value)


def _distance(left, right):
    if isinstance(left, str) and isinstance(right, str):
        left = datetime.fromisoformat(left)
        right = datetime.fromisoformat(right)
        if left.tzinfo is None:
            left = left.replace(tzinfo=UTC)
        if right.tzinfo is None:
            right = right.replace(tzinfo=UTC)
        return abs((left - right).total_seconds() * 1000)
    return abs(_number(left) - _number(right))


def _score(rows, expr, schema, corpus, *, depth=0, guarded=False):
    if depth >= 64:
        raise ValueError("rank_by expression is nested too deeply")

    def child(expression, *, safe=guarded):
        return _score(rows, expression, schema, corpus, depth=depth + 1, guarded=safe)

    if type(expr) in (int, float):
        return [_number(expr)] * len(rows)
    if not isinstance(expr, (list, tuple)) or not expr or not isinstance(expr[0], str):
        raise ValueError("invalid rank_by expression")
    op = expr[0]
    if op in {"Sum", "Max"} and len(expr) == 2:
        if not isinstance(expr[1], (list, tuple)) or not expr[1]:
            raise ValueError(f"{op} requires a non-empty list of score expressions")
        protects_signed = op == "Max" and any(
            type(term) in (int, float) and term >= 0 for term in expr[1]
        )
        clauses = [child(clause, safe=guarded or protects_signed) for clause in expr[1]]
        combine = sum if op == "Sum" else max
        return [combine(values) for values in zip(*clauses)]
    if op == "Product" and len(expr) == 3:
        weight, operand = expr[1:] if type(expr[1]) in (int, float) else expr[:0:-1]
        weight = _number(weight)
        if weight < 0:
            raise ValueError("Product weight must be non-negative")
        return [weight * value for value in child(operand)]
    if op == "Attribute" and len(expr) == 2 and isinstance(expr[1], str):
        kind = type_of(schema.get(expr[1]))
        if kind != "uint" and not (guarded and kind in ("int", "float")):
            raise ValueError("Attribute scores require uint or protected signed numeric attributes")
        return [row.get(expr[1]) if row.get(expr[1]) is not None else 0 for row in rows]
    if op == "Dist" and len(expr) == 3:
        operand, origin = expr[1:]
        if (
            isinstance(operand, (list, tuple))
            and len(operand) == 2
            and operand[0] == "Attribute"
            and isinstance(operand[1], str)
            and type_of(schema.get(operand[1])) == "datetime"
        ):
            epoch = "1970-01-01T00:00:00Z"
            if not isinstance(origin, str):
                raise ValueError("Datetime Dist requires an ISO string origin")
            parse_datetime(origin, operand[1])
            missing = _distance(epoch, origin)
            return [
                _distance(row[operand[1]], origin) if row.get(operand[1]) is not None else missing
                for row in rows
            ]
        _number(origin)
        return [_distance(value, origin) for value in child(operand, safe=True)]
    if op in {"Saturate", "Decay"} and len(expr) == 3 and isinstance(expr[2], dict):
        midpoint = _duration(expr[2].get("midpoint"))
        exponent = _number(expr[2].get("exponent", 1))
        if midpoint <= 0 or exponent <= 0:
            raise ValueError(f"{op} parameters must be positive")
        results = []
        for value in child(expr[1], safe=True):
            value = max(_number(value), 0)
            if value == 0:
                results.append(float(op == "Decay"))
                continue
            ratio = exponent * (math.log(value) - math.log(midpoint))
            if op == "Saturate":
                ratio = -ratio
            results.append(1 / (1 + math.exp(min(ratio, 709))))
        return results
    if len(expr) in (3, 4) and expr[1] == "BM25":
        return _bm25(rows, corpus, op, expr[2], schema, *expr[3:])
    if len(expr) == 3 and expr[1] == "SparseKNN":
        if not isinstance(expr[2], dict):
            raise ValueError("SparseKNN query must be an object")
        weights = {dimension: _number(weight) for dimension, weight in expr[2].items()}
        if not _schema_config(schema, op).get("sparse_knn"):
            raise ValueError(f"{op} must have sparse_knn enabled")
        return [
            sum(weight * values.get(dimension, 0) for dimension, weight in weights.items())
            for values in (row.get(op) or {} for row in rows)
        ]
    from .filters import compile_filter

    predicate = compile_filter(expr, schema)
    if isinstance(corpus, BM25Corpus) and (ids := corpus.matching.get(id(expr))) is not None:
        return [float(row["id"] in ids and predicate(row)) for row in rows]
    return [float(predicate(row)) for row in rows]


def _attribute_sort(rows, fields, schema):
    if len(fields) > 8:
        raise ValueError("A query can sort by at most 8 attributes")
    ordered = sorted(rows, key=lambda row: row["id"])
    for field, order in reversed(fields):
        kind = type_of(schema.get(field))
        if isinstance(kind, str) and kind.startswith("["):
            raise ValueError(f"{field} cannot be ordered as an array")
        populated = [row for row in ordered if row.get(field) is not None]
        nulls = [row for row in ordered if row.get(field) is None]
        try:
            populated = sorted(populated, key=lambda row: row[field], reverse=order == "desc")
        except TypeError as exc:
            raise ValueError(f"incomparable values for {field}") from exc
        ordered = populated + nulls if order == "desc" else nulls + populated
    return [(row, None) for row in ordered]


def rank(rows, rank_by, schema, metric, *, corpus=None):
    """Return ordered (document, score) pairs, with scores absent for attribute sort."""
    schema = schema or {}
    if rank_by is None:
        return _attribute_sort(rows, [("id", "asc")], schema)
    if not isinstance(rank_by, (list, tuple)) or not rank_by:
        raise ValueError("rank_by must be an array")
    field = rank_by[0]
    if isinstance(field, (list, tuple)):
        if not all(
            isinstance(pair, (list, tuple))
            and len(pair) == 2
            and isinstance(pair[0], str)
            and pair[1] in ("asc", "desc")
            for pair in rank_by
        ):
            raise ValueError("Invalid attribute ordering")
        return _attribute_sort(rows, rank_by, schema)
    if isinstance(field, str) and len(rank_by) == 2 and rank_by[1] in ("asc", "desc"):
        return _attribute_sort(rows, [rank_by], schema)
    if isinstance(field, str) and len(rank_by) == 3 and rank_by[1] in ("ANN", "kNN", "VectorDist"):
        return _dense(rows, field, rank_by[2], metric or "cosine_distance", schema)
    scores = [
        _number(score) for score in _score(rows, rank_by, schema, rows if corpus is None else corpus)
    ]
    pairs = ((row, score) for row, score in zip(rows, scores) if score != 0)
    return sorted(pairs, key=lambda pair: (-pair[1], pair[0]["id"]))
