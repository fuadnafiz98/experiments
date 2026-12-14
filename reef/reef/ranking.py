"""Vector, full-text, and attribute scoring for the public query API."""

import base64
import math
import re
import unicodedata
from collections import Counter
from datetime import UTC, datetime
from functools import lru_cache

import numpy as np

_WORDS = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)


_STOPWORD_LANGUAGES = {
    "danish": "da",
    "dutch": "nl",
    "english": "en",
    "finnish": "fi",
    "french": "fr",
    "german": "de",
    "hungarian": "hu",
    "italian": "it",
    "norwegian": "no",
    "portuguese": "pt",
    "russian": "ru",
    "spanish": "es",
    "swedish": "sv",
}


@lru_cache(maxsize=32)
def _stopwords(language):
    if language not in _STOPWORD_LANGUAGES:
        raise ValueError(f"unsupported stopword language: {language}")
    import stopwordsiso

    return stopwordsiso.stopwords(_STOPWORD_LANGUAGES[language])


def _stemmer(language):
    import snowballstemmer

    if language not in snowballstemmer.algorithms():
        raise ValueError(f"unsupported stemming language: {language}")
    # Snowball stemmers maintain mutable state while processing a token.
    return snowballstemmer.stemmer(language)


def tokenize(value, config=None):
    """Analyze strings or string arrays with an attribute's full-text configuration."""
    config = config if isinstance(config, dict) else {}
    tokenizer = config.get("tokenizer", "word_v4")
    if tokenizer not in {
        "word_v0",
        "word_v1",
        "word_v2",
        "word_v3",
        "word_v4",
        "whitespace",
        "pre_tokenized_array",
    }:
        raise ValueError(f"unsupported tokenizer: {tokenizer}")
    if value is None:
        return []
    parts = value if isinstance(value, (tuple, list)) else [value]
    if not all(isinstance(part, str) for part in parts):
        raise ValueError("text must be a string or an array of strings")
    if tokenizer == "pre_tokenized_array":
        if isinstance(value, str):
            raise ValueError("pre-tokenized text requires an array of strings")
        return list(parts)
    language = config.get("language", "english")
    stopwords = _stopwords(language) if config.get("remove_stopwords") else set()
    stemmer = _stemmer(language) if config.get("stemming") else None
    components = []
    for part in parts:
        if not config.get("case_sensitive"):
            part = part.lower()
        words = part.split() if tokenizer == "whitespace" else _WORDS.findall(part)
        if stopwords:
            words = [word for word in words if word not in stopwords]
        if stemmer is not None:
            words = stemmer.stemWords(words)
        if config.get("ascii_folding"):
            words = [
                "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c))
                for word in words
            ]
        components.extend(
            word for word in words if len(word.encode()) <= config.get("max_token_length", 39)
        )
    return components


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


def _bm25(rows, corpus, field, query, schema, options=None):
    config = _schema_config(schema, field).get("full_text_search")
    if config is None or config is False:
        raise ValueError(f"{field} must have full_text_search enabled")
    if options is None:
        options = {}
    if (
        not isinstance(options, dict)
        or set(options) - {"last_as_prefix"}
        or type(options.get("last_as_prefix", False)) is not bool
    ):
        raise ValueError("invalid BM25 options")
    tokens = tokenize(query, config)
    prefix = tokens.pop() if tokens and options.get("last_as_prefix") else None
    query_terms = Counter(tokens)
    opts = config if isinstance(config, dict) else {}
    k1 = _number(opts.get("k1", 1.2))
    b = _number(opts.get("b", 0.75))
    k3 = _number(opts.get("k3", 8.0))
    if k1 <= 0 or k3 <= 0 or not 0 <= b <= 1:
        raise ValueError("invalid BM25 parameters")
    documents = {row["id"]: Counter(tokenize(row.get(field), config)) for row in corpus}
    population = len(documents)
    if not population or (not query_terms and prefix is None):
        return [0.0] * len(rows)
    doc_freq = Counter(term for words in documents.values() for term in words if term in query_terms)
    mean_length = sum(words.total() for words in documents.values()) / population or 1.0
    term_weight = {
        term: math.log1p((population - doc_freq[term] + 0.5) / (doc_freq[term] + 0.5))
        * (qtf * (k3 + 1) / (qtf + k3))
        for term, qtf in query_terms.items()
    }
    scores = []
    for row in rows:
        words = documents.get(row["id"])
        if words is None:
            words = Counter(tokenize(row.get(field), config))
        normalizer = k1 * (1 - b + b * words.total() / mean_length)
        exact_score = sum(
            weight * words[term] * (k1 + 1) / (words[term] + normalizer)
            for term, weight in term_weight.items()
            if words[term]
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
    for row in rows:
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


def _dense(rows, field, query, metric, schema):
    column = _schema_config(schema, field)
    vector_type = column.get("type")
    if isinstance(column.get("ann"), dict):
        metric = column["ann"].get("distance_metric", metric)
    dim = re.fullmatch(r"(\[\])?\[(\d+)\](?:f16|f32|i8)", vector_type or "")
    if dim and dim.group(1):
        return _late_interaction(rows, field, query, metric, int(dim.group(2)))
    if isinstance(query, str):
        try:
            decoded = base64.b64decode(query, validate=True)
            signed_bytes = dim and vector_type.endswith("i8") and len(decoded) == int(dim.group(2))
            query = np.frombuffer(decoded, dtype="i1" if signed_bytes else "<f4")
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
    if metric not in {"cosine_distance", "euclidean_squared", "dot_product"}:
        raise ValueError(f"unknown distance metric: {metric}")
    present = [row for row in rows if row.get(field) is not None]
    if not present:
        return []
    if any(
        not isinstance(row[field], (tuple, list)) or len(row[field]) != len(query) for row in present
    ):
        raise ValueError("query vector dimension does not match stored vectors")
    matrix = np.asarray([row[field] for row in present], dtype=np.float64)
    with np.errstate(over="ignore", invalid="ignore"):
        if metric == "euclidean_squared":
            diff = matrix - query
            distances = np.einsum("ij,ij->i", diff, diff)
        elif metric == "dot_product":
            distances = -(matrix @ query)
        else:
            denominator = np.linalg.norm(matrix, axis=1) * np.linalg.norm(query)
            similarity = np.divide(
                matrix @ query, denominator, where=denominator != 0, out=np.zeros(len(matrix))
            )
            distances = 1 - np.clip(similarity, -1, 1)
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


def _score(rows, expr, schema, corpus, *, depth=0):
    if depth >= 64:
        raise ValueError("rank_by expression is nested too deeply")

    def child(expression):
        return _score(rows, expression, schema, corpus, depth=depth + 1)

    if type(expr) in (int, float):
        return [_number(expr)] * len(rows)
    if not isinstance(expr, (list, tuple)) or not expr or not isinstance(expr[0], str):
        raise ValueError("invalid rank_by expression")
    op = expr[0]
    if op in {"Sum", "Max"} and len(expr) == 2:
        if not isinstance(expr[1], (list, tuple)) or not expr[1]:
            raise ValueError(f"{op} requires a non-empty list of score expressions")
        clauses = [child(clause) for clause in expr[1]]
        combine = sum if op == "Sum" else max
        return [combine(values) for values in zip(*clauses)]
    if op == "Product" and len(expr) == 3:
        weight = _number(expr[1])
        if weight < 0:
            raise ValueError("Product weight must be non-negative")
        return [weight * value for value in child(expr[2])]
    if op == "Attribute" and len(expr) == 2 and isinstance(expr[1], str):
        return [row.get(expr[1]) if row.get(expr[1]) is not None else 0 for row in rows]
    if op == "Dist" and len(expr) == 3:
        return [_distance(value, expr[2]) for value in child(expr[1])]
    if op in {"Saturate", "Decay"} and len(expr) == 3 and isinstance(expr[2], dict):
        midpoint = _duration(expr[2].get("midpoint"))
        exponent = _number(expr[2].get("exponent", 1))
        if midpoint <= 0 or exponent <= 0:
            raise ValueError(f"{op} parameters must be positive")
        results = []
        for value in child(expr[1]):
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
    return [float(predicate(row)) for row in rows]


def _attribute_sort(rows, fields):
    ordered = sorted(rows, key=lambda row: row["id"])
    for field, order in reversed(fields):
        populated = [row for row in ordered if row.get(field) is not None]
        nulls = [row for row in ordered if row.get(field) is None]
        try:
            ordered = sorted(populated, key=lambda row: row[field], reverse=order == "desc") + nulls
        except TypeError as exc:
            raise ValueError(f"incomparable values for {field}") from exc
    return [(row, None) for row in ordered]


def rank(rows, rank_by, schema, metric, *, corpus=None):
    """Return ordered (document, score) pairs, with scores absent for attribute sort."""
    schema = schema or {}
    if rank_by is None:
        return _attribute_sort(rows, [("id", "asc")])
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
        return _attribute_sort(rows, rank_by)
    if isinstance(field, str) and len(rank_by) == 2 and rank_by[1] in ("asc", "desc"):
        return _attribute_sort(rows, [rank_by])
    if isinstance(field, str) and len(rank_by) == 3 and rank_by[1] in ("ANN", "kNN", "VectorDist"):
        return _dense(rows, field, rank_by[2], metric or "cosine_distance", schema)
    scores = [
        _number(score) for score in _score(rows, rank_by, schema, rows if corpus is None else corpus)
    ]
    pairs = ((row, score) for row, score in zip(rows, scores) if score != 0)
    return sorted(pairs, key=lambda pair: (-pair[1], pair[0]["id"]))
