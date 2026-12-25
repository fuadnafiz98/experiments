"""Reference rankings. Each entry is (id, score, tie_key): equal tie keys imply bit-identical
engine arithmetic, so only those ties must be broken by ascending id."""

from collections import Counter
from fractions import Fraction

from .bm25 import DEFAULTS, bm25
from .distance import METRICS, late_interaction, sparse_dot, stored
from .filters import matches
from .tokens import config_of, tokens
from .values import comparable, datetime_ms, kind

_DURATIONS = {"s": 1000, "m": 60_000, "h": 3_600_000, "d": 86_400_000, "w": 604_800_000}


def vector_ranking(docs, schema, field, query, metric):
    """Ascending (distance, id); documents without the vector are not candidates."""
    typ = kind(schema, field)
    dtype = typ.rsplit("]", 1)[1]
    ann = schema[field].get("ann") if isinstance(schema[field], dict) else None
    if isinstance(ann, dict):
        metric = ann.get("distance_metric", metric)
    ranked = []
    if typ.startswith("[]"):
        for doc in docs:
            if doc.get(field):  # no vectors, no closest vector
                vectors = [stored(vector, dtype) for vector in doc[field]]
                distance = late_interaction(vectors, query, metric)
                ranked.append((doc["id"], distance, tuple(map(tuple, vectors))))
        return sorted(ranked, key=lambda entry: (entry[1], entry[0]))
    for doc in docs:
        if doc.get(field) is None:
            continue
        vector = stored(doc[field], dtype)
        distance = METRICS[metric](vector, query)
        # Orthogonal or zero vectors give exactly 1.0 in any correct float implementation.
        orthogonal = sum(Fraction(x) * Fraction(y) for x, y in zip(vector, query)) == 0
        zero = metric == "cosine_distance" and orthogonal
        if dtype == "i8" and metric == "euclidean_squared":
            key = distance
        else:
            key = "one" if zero else tuple(vector)
        ranked.append((doc["id"], distance, key))
    return sorted(ranked, key=lambda entry: (entry[1], entry[0]))


def _fts(schema, field):
    config = config_of(schema, field)
    return {name: config.get(name, value) for name, value in DEFAULTS.items()}


def _curve(op, value, options):
    """Saturate or Decay of a value, by the formulas in the full-text search reference."""
    midpoint, exponent = options["midpoint"], options.get("exponent", 1)
    if isinstance(midpoint, str):
        midpoint = float(midpoint[:-1]) * _DURATIONS[midpoint[-1]]
    ratio = (max(value, 0) / midpoint) ** exponent
    return ratio / (1 + ratio) if op == "Saturate" else 1 / (1 + ratio)


def _distance(expr, candidates, corpus, schema):
    _, operand, origin = expr
    if operand[0] == "Attribute" and kind(schema, operand[1]) == "datetime":
        # COMPATIBILITY.md: a missing date counts as the epoch, a missing number as 0.
        origin = datetime_ms(origin)
        values = {doc["id"]: comparable(doc.get(operand[1]), "datetime") or 0 for doc in candidates}
    else:
        inner = scores(operand, candidates, corpus, schema)
        values = {key: value for key, (value, _) in inner.items()}
    return {key: (abs(value - origin), value) for key, value in values.items()}


def scores(expr, candidates, corpus, schema):
    """Score expression over candidates; corpus (the whole namespace) feeds BM25 statistics."""
    if isinstance(expr, (int, float)):
        return {doc["id"]: (expr, expr) for doc in candidates}
    op = expr[0]
    if op == "Attribute":
        values = {doc["id"]: doc.get(expr[1]) or 0 for doc in candidates}
        return {key: (value, value) for key, value in values.items()}
    if op == "Dist":
        return _distance(expr, candidates, corpus, schema)
    if op in {"Saturate", "Decay"}:
        inner = scores(expr[1], candidates, corpus, schema)
        return {key: (_curve(op, value, expr[2]), tie) for key, (value, tie) in inner.items()}
    if op in {"Sum", "Max"}:
        parts = [scores(child, candidates, corpus, schema) for child in expr[1]]
        result = {}
        for doc in candidates:
            values = [part[doc["id"]] for part in parts]
            if op == "Sum":
                result[doc["id"]] = (sum(v[0] for v in values), tuple(v[1] for v in values))
            else:
                # Max returns one child's float unchanged, so only the winner's arithmetic matters.
                result[doc["id"]] = max(values, key=lambda v: v[0])
        return result
    if op == "Product":
        weight, child = (expr[1], expr[2]) if isinstance(expr[1], (int, float)) else (expr[2], expr[1])
        return {
            key: (weight * score, tie)
            for key, (score, tie) in scores(child, candidates, corpus, schema).items()
        }
    if len(expr) >= 3 and expr[1] == "BM25":
        options = expr[3] if len(expr) == 4 else {}
        words = {doc["id"]: tokens(doc.get(op), schema, op) for doc in corpus}
        query = tokens(expr[2], schema, op)
        result = bm25(
            words, query, **_fts(schema, op), last_as_prefix=options.get("last_as_prefix", False)
        )
        return {doc["id"]: result[doc["id"]] for doc in candidates}
    if len(expr) == 3 and expr[1] == "SparseKNN":
        result = {}
        for doc in candidates:
            weights = {name: stored([w], "f16")[0] for name, w in (doc.get(op) or {}).items()}
            result[doc["id"]] = (sparse_dot(weights, expr[2]), tuple(sorted(weights.items())))
        return result
    return {doc["id"]: (float(matches(doc, expr, schema)),) * 2 for doc in candidates}


def score_ranking(expr, candidates, corpus, schema):
    """Descending (score, then ascending id); score-0 documents are dropped."""
    result = scores(expr, candidates, corpus, schema)
    ranked = [(key, score, tie) for key, (score, tie) in result.items() if score != 0]
    return sorted(ranked, key=lambda entry: (-entry[1], entry[0]))


def attribute_ranking(docs, schema, keys):
    """Lexicographic order over (attribute, direction) keys; nulls first in asc and last in desc,
    remaining ties by ascending id (the engine's deterministic choice)."""

    def sort_key(doc):
        parts = []
        for name, direction in keys:
            value = comparable(doc.get(name), kind(schema, name))
            if direction == "asc":
                parts.append((0,) if value is None else (1, value))
            else:
                parts.append((1,) if value is None else (0, _Desc(value)))
        return parts, doc["id"]

    return [(doc["id"], None, None) for doc in sorted(docs, key=sort_key)]


class _Desc:
    __slots__ = ("value",)

    def __init__(self, value):
        self.value = value

    def __lt__(self, other):
        return other.value < self.value

    def __eq__(self, other):
        return self.value == other.value


def paginate(ranked, docs_by_id, schema, limit, offset=0, per=None):
    if per is None:
        return ranked[offset : offset + limit]
    attributes, maximum = per
    seen, kept = Counter(), []
    for entry in ranked:
        group = tuple(
            _hashable(comparable(docs_by_id[entry[0]].get(name), kind(schema, name)))
            for name in attributes
        )
        if seen[group] < maximum:
            seen[group] += 1
            kept.append(entry)
    return kept[offset : offset + limit]


def _hashable(value):
    return tuple(value) if isinstance(value, list) else value


def rrf(pages, rank_constant=60, weights=None):
    """Reciprocal rank fusion: sum of weight / (rank_constant + 1-based rank), exact fractions."""
    weights = weights or [1] * len(pages)
    total, positions = {}, {}
    for leg, (page, weight) in enumerate(zip(pages, weights, strict=True)):
        for rank, key in enumerate(page, 1):
            total[key] = total.get(key, 0) + Fraction(weight) / (rank_constant + rank)
            positions.setdefault(key, [None] * len(pages))[leg] = rank
    ranked = [(key, float(score), tuple(positions[key])) for key, score in total.items()]
    return sorted(ranked, key=lambda entry: (-total[entry[0]], entry[0]))
