"""Which way each part of a query is answered, and why one reads every document.

The differential harness, REEF_DISABLE_PATHS and the README rely on SWITCHES, which has to list
every name that the code looks up in `index_settings.disabled`.
"""

from typing import NamedTuple

from . import attributes, ordered, text_index
from .config import env_names, index_settings
from .ranking import _bm25_query
from .schema import type_of

PATHS = (
    "candidates",
    "ordered-walk",
    "count-index",
    "group-index",
    "bm25-stream",
    "bm25-filtered",
    "bm25-combined",
    "vector-exact",
    "vector-probe",
    "sparse-index",
    "formula-index",
    "scan",
)
SCAN = "scan"


class Switch(NamedTuple):
    """A name that index_settings.disabled can hold, which switches a way of answering queries off."""

    text: str
    paths: frozenset | None = None


def _switch(text, *paths):
    return Switch(text, frozenset(paths) or None)


_FILTERED = tuple(path for path in PATHS if path != SCAN)
SWITCHES = {
    "array-ranges": _switch("compares the elements of arrays in the ordered index", *_FILTERED),
    "bm25-filter": _switch("ranks one text query under a filter from its postings", "bm25-filtered"),
    "bm25-filter-composite": _switch(
        "ranks several text queries together from their postings",
        *("bm25-stream", "bm25-filtered", "bm25-combined"),
    ),
    "bm25-formula-stats": _switch(
        "takes the word statistics of a score formula from the index", SCAN, "candidates"
    ),
    "bm25-prefix": _switch(
        "ranks a text query whose last word is a prefix from its postings",
        *("bm25-stream", "bm25-filtered", "bm25-combined"),
    ),
    "bulk": _switch("reads index entries as arrays instead of row by row"),
    "computed-page": _switch(
        "computes highlights and vector distances for the page only",
        *(path for path in PATHS if path != SCAN),
    ),
    "count-predicate": _switch("counts the matches of a filter with one statement", "count-index"),
    "filter-memo": _switch("evaluates a filter that several queries of a request share once"),
    "float-equality": _switch("looks floats and datetimes up in the ordered index", *_FILTERED),
    "formula-columns": _switch(
        "scores attributes, distances and sparse vectors in a score formula from the index",
        *("bm25-combined", "formula-index"),
    ),
    "fuzzy-prefilter": _switch("rules strings out before the edit distance is computed"),
    "fuzzy-grams": _switch(
        "finds the strings that a Fuzzy can match by their trigrams",
        *("candidates", "count-index", "group-index", "bm25-filtered", "bm25-combined"),
    ),
    "glob-prefix": _switch(
        "reads only values that begin like a glob pattern",
        *("candidates", "count-index", "group-index", "bm25-filtered", "bm25-combined"),
    ),
    "group-predicate": _switch(
        "counts groups and distinct values in the index", "group-index", "count-index"
    ),
    "in-set": _switch("looks values up in the list of an In as a set"),
    "in-stream": _switch("reads the matches of an In as one stream for a text ranking", "bm25-filtered"),
    "matching-predicate": _switch(
        "finds the few matches of words and negations in the index", "candidates"
    ),
    "normalise": _switch("plans And and Or without superfluous levels"),
    "pattern-grams": _switch(
        "finds the strings that a Regex, Glob or IGlob can match by their trigrams",
        *("candidates", "count-index", "group-index", "bm25-filtered", "bm25-combined"),
    ),
    "per-deepen": _switch(
        "answers limit.per from longer and longer pages",
        *("ordered-walk", "bm25-stream", "bm25-filtered", "bm25-combined", "vector-exact"),
    ),
    "phrase-prefilter": _switch("rules texts out before they are split into words"),
    "pinned-index": _switch("reads pinned namespaces through their index"),
    "rank-clause-candidates": _switch(
        "finds the matches of word conditions in a score formula in the index", SCAN, "candidates"
    ),
    "sparse-index": _switch(
        "ranks sparse vector queries from their postings",
        "bm25-combined",
        "sparse-index",
        "formula-index",
    ),
    "stem-cache": _switch("remembers the stems of words"),
    "term-budget": _switch(
        "counts only postings that exist towards the limit", "bm25-filtered", "bm25-combined"
    ),
    "text-ranges": _switch("compares strings and UUIDs in the ordered index", *_FILTERED),
    "vector-cache": _switch("keeps scanned vector columns in memory", "vector-exact", "candidates"),
    "vector-membership": _switch(
        "tests the filter of a vector search in the index", "vector-exact", "vector-probe"
    ),
    "vector-stubs": _switch(
        "reads documents of a vector search for the page only",
        *("vector-exact", "vector-probe", "candidates"),
    ),
    "walk-documents": _switch(
        "tests what the index cannot answer of the filter of a sort on documents in order",
        "ordered-walk",
    ),
    "walk-predicate": _switch("tests the filter of a sort in the index", "ordered-walk"),
    "walk-two-keys": _switch("reads a sort by two attributes in index order", "ordered-walk"),
    "wide-vector": _switch(
        "plans two rows for one of a very wide cosine column",
        *("vector-exact", "vector-probe", "candidates"),
    ),
}


index_settings.disabled |= env_names("REEF_DISABLE_PATHS", SWITCHES)

NOT_IN_USE = "the index is switched off (REEF_INDEX=0)"
ENCRYPTED = "an encrypted namespace has no index"
NOT_BUILT = "the index is not built"
PINNED = "the namespace is pinned and served from memory"
ALREADY_READ = "an earlier query of this request read every document"
MANY_OPERANDS = "the filter lists more values than the namespace has documents"
AGGREGATION = "the aggregation needs more than the index holds or can combine"


class Record(NamedTuple):
    """How one part of a query was answered: one of PATHS and, for a scan, the reason."""

    path: str
    reason: str | None = None


def text_path(part):
    """The path of a part that text_index ranked."""
    if not attributes._uses_corpus(part["rank_by"]):
        return "formula-index"
    if text_index.combines(part["rank_by"]):
        return "bm25-combined"
    return "bm25-stream" if part.get("filters") is None else "bm25-filtered"


def declined(part, schema):
    """Why no planner could answer a part whose filter is valid, from the part and the schema alone.

    Reasons that no change to the filter would remove come before those about the filter.
    """
    if isinstance(limit := part.get("limit"), dict) and "per" in limit:
        return "limit.per"
    if attributes.needs_corpus(part):
        return "a computed attribute that reads more than the documents of the page"
    needed, general = _ranking(part["rank_by"], schema) if "rank_by" in part else (None, AGGREGATION)
    if needed is None and (expr := part.get("filters")) is not None:
        if (operator := unanswered(attributes.normalised(expr), schema)) is not None:
            return f"the filter has a condition the index cannot answer: {operator}"
    return needed or general


def _sort(rank):
    """The [attribute, direction] pairs of a ranking that sorts by attributes, else None."""
    pairs = rank if isinstance(rank, list) and rank and isinstance(rank[0], list) else [rank]
    sorts = all(
        isinstance(pair, list)
        and len(pair) == 2
        and isinstance(pair[0], str)
        and pair[1] in ("asc", "desc")
        for pair in pairs
    )
    return pairs if sorts else None


def _ranking(rank, schema):
    """(why a ranking needs every document whatever the filter or None, the reason if nothing else is)."""
    if isinstance(rank, list) and len(rank) == 3 and rank[1] in ("ANN", "kNN"):
        return None, "the vector planner declined"
    if isinstance(rank, list) and len(rank) == 3 and rank[1] == "SparseKNN":
        return None, "the sparse vector index is not built yet, or declined"
    if (pairs := _sort(rank)) is not None:
        sorts = pairs[:-1] if pairs[1:] and pairs[-1] == ["id", "asc"] else pairs
        two = len(sorts) == 2 and all(field in ordered.sorted_fields(schema) for field, _ in sorts)
        if len(sorts) > 1 and not two:
            return "sorting by more than one attribute", None
        field = pairs[0][0]
        by_key = field == "id" and type_of(schema.get("id")) in ("string", "uuid")
        if not by_key and field not in ordered.sorted_fields(schema):
            return "sorting by an attribute that is not in the ordered index", None
        return None, "reading in order does not pay off for this page and filter"
    try:
        for field, _, query, *options in text_index._leaves(rank):
            _bm25_query(field, query, schema, *options)
    except (text_index._Fallback, ValueError):
        return "ranking formula", None
    return None, "the text planner declined"


def unanswered(expr, schema):
    """The operator of the first condition of a valid filter that no index planner answers, or None."""
    if len(expr) == 2:
        op, value = expr
        if op == "Not":
            return op
        found = (unanswered(child, schema) for child in value)
        return next((operator for operator in found if operator), None)
    kinds = ordered.fields(schema) | {"id": type_of(schema.get("id"))}
    if ordered.span(expr, kinds.get):
        return None
    field, op, value = expr[:3]
    kind = attributes.fields(schema).get(field)
    if kind is None or op not in ("Eq", "In", "Contains", "ContainsAny"):
        return op
    array = kind.startswith("[]")
    values = value if op in ("In", "ContainsAny") or op == "Eq" and array else [value]
    if op == "Eq" and array and not values or not array and None in values:
        return op
    if not attributes.may_be_unposted(kind.removeprefix("[]")):
        return None
    if field not in attributes.posted(schema):
        return None if all(ordered.fits(item) for item in values if isinstance(item, str)) else op
    return None if all(attributes.postable(attributes._value(item)) for item in values) else op


def describe(body, record, documents, budget):
    """The plan text of a single query: a line that begins with its path, and one for a reranking."""
    notes = [f"{documents} documents"]
    if record.path == SCAN:
        notes.append(f"reads every one: {record.reason}")
    elif record.path.startswith("vector") and body.get("filters") is not None:
        notes.append(
            "reads those that can match, or, unless the index can test the filter, every one, "
            f"if the page is not settled by the nearest {budget}"
        )
    elif record.path == "sparse-index" and body.get("filters") is not None:
        notes.append(
            "tests the best in turn if the index cannot test the filter, and every one "
            f"if the first {budget} hold no full page"
        )
    elif (
        record.path == "ordered-walk"
        and body.get("filters") is not None
        and attributes.has_phrase(body["filters"])
    ):
        notes.append("tests phrases on documents in turn, or on every one if few match")
    elif record.path != "candidates" and isinstance(body.get("limit"), dict):
        if "per" in body["limit"]:
            notes.append(f"or every one, if its first {min(budget, 10_000)} rows hold no full page")
    steps = [
        f"{record.path} ({'; '.join(notes)})",
        "Filter" if body.get("filters") is not None else None,
        "Aggregate" if "aggregate_by" in body else "Exact ranking",
        "Project",
    ]
    text = " -> ".join(filter(None, steps))
    return text if body.get("rerank_by") is None else f"{text}\nModel reranking"
