"""Vector, full-text, and attribute scoring for the public query API."""

import base64
import heapq
import math
import re
from collections import Counter
from dataclasses import dataclass
from dataclasses import field as dataclass_field
from typing import NamedTuple

import numpy as np

from .deadline import check, checked
from .filters import _datetime
from .schema import is_vector_type, type_of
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


class CompensatedSums:
    """Sums of float64 numbers in many slots, bit-identical to the builtin ``sum`` in each slot.

    The rounding error of each addition is carried like ``sum`` of Python 3.12 and later does it, so
    the numbers of a slot must be added in the same order. An infinite or NaN partial sum stays
    non-finite, so checking the totals is enough to find one.
    """

    def __init__(self, slots):
        self._sums = np.zeros(slots)
        self._lost = np.zeros(slots)

    def add(self, slots, added):
        """Add one number to each of the ``slots``, which are distinct, or a slice."""
        sums = self._sums[slots]
        with np.errstate(over="ignore", invalid="ignore"):
            totals = sums + added
            self._lost[slots] += np.where(
                np.abs(sums) >= np.abs(added), (sums - totals) + added, (added - totals) + sums
            )
        self._sums[slots] = totals

    def totals(self, used):
        """The sums of the first ``used`` slots."""
        with np.errstate(over="ignore", invalid="ignore"):
            return self._sums[:used] + self._lost[:used]


class BM25Union:
    """Scores of an exact-term BM25 leaf over many documents, bit-identical to ``_bm25``.

    Each document has a slot. ``add`` must be called for each document's terms in the order of
    ``terms``, the order in which ``_bm25`` sums them; a term the document lacks is left out.
    The sums are CompensatedSums, so the results agree bit for bit.
    """

    def __init__(self, corpus, expr, schema, slots, *, exact_part=False):
        """Prepare ``slots`` empty documents.

        A leaf with a prefix is accepted only for its ``exact_part``: the caller adds the prefix.
        """
        field, _, query, *options = expr
        _, query_terms, prefix, self._k1, self._b, k3 = _bm25_query(field, query, schema, *options)
        if prefix is not None and not exact_part:
            raise ValueError("BM25Union requires exact terms")
        stats = corpus.fields[field]
        self._mean_length = stats.total / corpus.population or 1.0
        self._weights = _bm25_weights(query_terms, stats.frequencies, corpus.population, k3)
        self.terms = list(query_terms)
        self._sums = CompensatedSums(slots)

    def add(self, term, slots, frequencies, lengths):
        """Add one term's contribution to distinct ``slots``, from float64 arrays aligned with them."""
        added = _bm25_contributions(
            self._weights[term], frequencies, lengths, self._mean_length, self._k1, self._b
        )
        self._sums.add(slots, added)

    def scores(self, used):
        """Scores of the first ``used`` slots; non-finite ones raise ValueError like ``rank``."""
        return _require_finite(self._sums.totals(used))


LARGEST_EXACT = 2**53


class Inexact(Exception):
    """Integers in a formula are too large for the arrays, which hold them as floats."""


class Numbers(NamedTuple):
    """Numbers of `_score` in an array; `whole` marks those that are of type int there, if any is."""

    values: np.ndarray
    whole: np.ndarray | None = None


def formula_scores(expr, size, clause_scores):
    """An array of what `_score` returns for a valid formula over `size` documents, bit for bit.

    ``clause_scores`` returns the Numbers of a clause that reads documents: BM25, SparseKNN, a filter,
    an Attribute, or the Dist of one. Raises ValueError for a number that is not finite, also inside
    the formula, where ``_score`` may still get a finite result, and Inexact for some large integers.
    """
    return _require_finite(_formula(expr, size, clause_scores).values)


def _formula(expr, size, clause_scores):
    if type(expr) in (int, float):
        return Numbers(np.full(size, _number(expr)))
    op = expr[0]
    if op in ("Sum", "Max") and len(expr) == 2:
        clauses = [_formula(clause, size, clause_scores) for clause in expr[1]]
        for values, whole in clauses:
            if whole is not None and np.abs(values[whole]).max(initial=0) * len(clauses) > LARGEST_EXACT:
                raise Inexact
        return _sums(clauses, size) if op == "Sum" else _greatest(clauses)
    if op == "Product" and len(expr) == 3:
        weight, operand = expr[1:] if type(expr[1]) in (int, float) else expr[:0:-1]
        if (weight := _number(weight)) < 0:
            raise ValueError("Product weight must be non-negative")
        with np.errstate(over="ignore"):
            values = weight * _formula(operand, size, clause_scores).values
        return Numbers(_require_finite(values))
    if op == "Dist" and len(expr) == 3 and not reads_attribute(expr[1]):
        with np.errstate(over="ignore"):
            values = np.abs(_formula(expr[1], size, clause_scores).values - _number(expr[2]))
        return Numbers(_require_finite(values))
    if op in ("Saturate", "Decay") and len(expr) == 3 and isinstance(expr[2], dict):
        return Numbers(_saturated(op, expr[2], _formula(expr[1], size, clause_scores).values))
    return clause_scores(expr)


def reads_attribute(expr):
    """Whether a score expression is the value of an attribute."""
    return (
        isinstance(expr, (list, tuple))
        and len(expr) == 2
        and expr[0] == "Attribute"
        and isinstance(expr[1], str)
    )


def _sums(clauses, size):
    """The Numbers that the builtin ``sum`` returns for each document.

    Python adds integers exactly up to the first float, and it carries no rounding error of adding an
    integer to a float, nor of the first float added to integers.
    """
    if all(whole is None for _, whole in clauses):
        sums = CompensatedSums(size)
        for values, _ in clauses:
            sums.add(slice(None), values)
        return Numbers(_require_finite(sums.totals(size)))
    totals, lost, rounded = np.zeros(size), np.zeros(size), np.zeros(size, dtype=bool)
    with np.errstate(over="ignore", invalid="ignore"):
        for values, whole in clauses:
            added = totals + values
            larger = np.abs(totals) >= np.abs(values)
            errors = np.where(larger, (totals - added) + values, (values - added) + totals)
            floats = np.ones(size, dtype=bool) if whole is None else ~whole
            lost += np.where(rounded & floats, errors, 0)
            rounded |= floats
            totals = added
        return Numbers(_require_finite(totals + lost), ~rounded)


def _greatest(clauses):
    """The Numbers that the builtin ``max`` returns for each document: the first of equal ones."""
    values, whole = clauses[0]
    for others, others_whole in clauses[1:]:
        larger = others > values
        if whole is not None or others_whole is not None:
            none = np.zeros(len(values), dtype=bool)
            whole = np.where(
                larger,
                none if others_whole is None else others_whole,
                none if whole is None else whole,
            )
        values = np.where(larger, others, values)
    return Numbers(values, whole)


def bm25_term_scores(frequencies, lengths, corpus, expr, schema):
    """Scores of one exact-term BM25 leaf over indexed documents, bit-identical to ``_bm25``.

    ``frequencies`` and ``lengths`` are float64 arrays with one entry per document, holding the term
    frequency of the leaf's only distinct term (at least 1) and the document length. Non-finite
    scores raise ValueError like ``rank``. A leaf with a prefix or more than one distinct term is
    not accepted.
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


def _wrong_dimensions(given, stored):
    return ValueError(
        f"Invalid query dimensions! Query has dimensions={given}, but index has dimensions={stored}"
    )


def _late_interaction(rows, field, query, metric, dim):
    if not isinstance(query, (list, tuple)) or not query:
        raise ValueError("late-interaction query requires an array of vectors")
    if any(not isinstance(token, (list, tuple)) for token in query):
        raise ValueError("late-interaction query requires an array of vectors")
    if wrong := next((token for token in query if len(token) != dim), None):
        raise _wrong_dimensions(len(wrong), dim)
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
        raise _wrong_dimensions(len(query), int(dim.group(2)))
    return query


def dense_distances(matrix, query, metric):
    """The distances of the rows of a matrix from a query vector.

    It goes row by row, as the rounding of a BLAS matmul depends on how many rows are scored.
    """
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


def _curve(op, options):
    """(midpoint, exponent) of a Saturate or Decay clause."""
    midpoint = _duration(options.get("midpoint"))
    exponent = _number(options.get("exponent", 1))
    if midpoint <= 0 or exponent <= 0:
        raise ValueError(f"{op} parameters must be positive")
    return midpoint, exponent


def saturations(op, options, values):
    """What a Saturate or Decay clause with a dict of valid options makes of each value."""
    midpoint, exponent = _curve(op, options)
    results = []
    for value in values:
        value = max(_number(value), 0)
        if value == 0:
            results.append(float(op == "Decay"))
            continue
        ratio = exponent * (math.log(value) - math.log(midpoint))
        if op == "Saturate":
            ratio = -ratio
        results.append(1 / (1 + math.exp(min(ratio, 709))))
    return results


_LOGARITHMS = np.frompyfunc(math.log, 1, 1)
_POWERS = np.frompyfunc(math.exp, 1, 1)


def _saturated(op, options, values):
    """``saturations`` of a float64 array, bit for bit; NumPy's own log and exp round differently."""
    midpoint, exponent = _curve(op, options)
    results = np.full(len(values), float(op == "Decay"))
    positive = values > 0
    if positive.any():
        with np.errstate(over="ignore"):
            logarithms = _LOGARITHMS(values[positive]).astype(np.float64)
            ratios = exponent * (logarithms - math.log(midpoint))
        ratios = np.minimum(-ratios if op == "Saturate" else ratios, 709)
        results[positive] = 1 / (1 + _POWERS(ratios).astype(np.float64))
    return results


def _score(rows, expr, schema, corpus, *, depth=0, guarded=False):
    """The value of a score expression for each row.

    An origin is cut to whole milliseconds like stored values, and a document without a value counts
    as one at the epoch.
    """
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
            if not isinstance(origin, str):
                raise ValueError("Datetime Dist requires an ISO string origin")
            origin = _datetime(origin, operand[1])
            return [float(abs((_datetime(row.get(operand[1])) or 0) - origin)) for row in rows]
        origin = _number(origin)
        return [abs(_number(value) - origin) for value in child(operand, safe=True)]
    if op in {"Saturate", "Decay"} and len(expr) == 3 and isinstance(expr[2], dict):
        saturations(op, expr[2], ())
        return saturations(op, expr[2], child(expr[1], safe=True))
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

    if len(expr) == 2 and op not in ("And", "Or", "Not"):
        raise ValueError(
            f"Invalid ranking that begins with {op!r}: expected [attribute, 'asc' or 'desc'], "
            "[attribute, operator, value] or a score expression"
        )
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
