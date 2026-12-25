"""Which way each part of a query is answered, and why one reads every document."""

from typing import NamedTuple

from . import attributes, ordered, text_index
from .ranking import _bm25_query
from .schema import type_of

# The documents of a filter (or more), a sort read in index order, counts and aggregates from the
# index, words ranked from their postings without and with a filter, all vectors or some clusters of
# them compared, and every document read.
PATHS = (
    "candidates",
    "ordered-walk",
    "count-index",
    "group-index",
    "bm25-stream",
    "bm25-filtered",
    "vector-exact",
    "vector-probe",
    "scan",
)
SCAN = "scan"


class Switch(NamedTuple):
    """A name that index_settings.disabled can hold, which switches a way of answering queries off."""

    # What it does while it is on.
    text: str
    # The PATHS of the query parts that it can have answered, or None if it takes part wherever its
    # name is looked up.
    paths: frozenset | None = None
    # Whether it can be looked up for a part after the plan of the part is recorded.
    late: bool = False


def _switch(text, *paths, late=False):
    return Switch(text, frozenset(paths) or None, late)


# Every name of index_settings.disabled. The differential harness, REEF_SHADOW_PATHS and the README
# go by this list, and tests/test_switches.py compares it with the names that the code looks up.
SWITCHES = {
    "bm25-filter": _switch("ranks one text query under a filter from its postings", "bm25-filtered"),
    "bm25-filter-composite": _switch(
        "ranks several text queries together from their postings", "bm25-stream", "bm25-filtered"
    ),
    "bm25-formula-stats": _switch(
        "takes the word statistics of a score formula from the index", SCAN, "candidates"
    ),
    "bm25-prefix": _switch(
        "ranks a text query whose last word is a prefix from its postings",
        *("bm25-stream", "bm25-filtered"),
    ),
    "bulk": _switch("reads index entries as arrays instead of row by row"),
    "computed-page": _switch(
        "computes highlights and vector distances for the page only",
        *(path for path in PATHS if path != SCAN),
    ),
    "count-predicate": _switch("counts the matches of a filter with one statement", "count-index"),
    "filter-memo": _switch("evaluates a filter that several queries of a request share once"),
    "fuzzy-prefilter": _switch("rules strings out before the edit distance is computed"),
    "group-predicate": _switch(
        "counts groups and distinct values in the index", "group-index", "count-index"
    ),
    "in-set": _switch("looks values up in the list of an In as a set"),
    "in-stream": _switch("reads the matches of an In as one stream for a text ranking", "bm25-filtered"),
    "matching-predicate": _switch(
        "finds the few matches of words and negations in the index", "candidates"
    ),
    "normalise": _switch("plans And and Or without superfluous levels"),
    "per-deepen": _switch(
        "answers limit.per from longer and longer pages",
        *("ordered-walk", "bm25-stream", "bm25-filtered", "vector-exact"),
    ),
    "pinned-index": _switch("reads pinned namespaces through their index"),
    "rank-clause-candidates": _switch(
        "finds the matches of word conditions in a score formula in the index", SCAN, "candidates"
    ),
    "recall-loop": _switch(
        "adapts the number of probed clusters to the measured recall", "vector-exact", "vector-probe"
    ),
    "stem-cache": _switch("remembers the stems of words"),
    "term-budget": _switch("counts only postings that exist towards the limit", "bm25-filtered"),
    "vector-cache": _switch(
        "keeps scanned vector columns in memory", "vector-exact", "candidates", late=True
    ),
    "vector-membership": _switch(
        "tests the filter of a vector search in the index", "vector-exact", "vector-probe"
    ),
    "vector-stubs": _switch(
        "reads documents of a vector search for the page only",
        *("vector-exact", "vector-probe", "candidates"),
        late=True,
    ),
    "walk-predicate": _switch("tests the filter of a sort in the index", "ordered-walk"),
    "walk-two-keys": _switch("reads a sort by two attributes in index order", "ordered-walk"),
    "wide-vector": _switch(
        "plans two rows for one of a very wide cosine column",
        *("vector-exact", "vector-probe", "candidates"),
        late=True,
    ),
}


def answered_by(name, looked_up, paths):
    """Whether a switch can have answered a query part, and did not only decline one.

    `looked_up` are the numbers of plans recorded each time that the name was looked up, and `paths`
    are the recorded paths of all parts of the query that ran with it.
    """
    switch = SWITCHES[name]
    if switch.paths is None:
        return bool(looked_up)
    parts = {*looked_up}
    if switch.late:
        parts |= {part - 1 for part in looked_up if part and paths[part - 1 : part] == ["candidates"]}
    return any(paths[part] in switch.paths for part in parts if part < len(paths))


# Reasons for a scan that concern the namespace, not the query.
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


def declined(part, schema):
    """Why no planner could answer a part whose filter is valid, from the part and the schema alone.

    What no change to the filter would help comes before the filter.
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
    if (pairs := _sort(rank)) is not None:
        sorts = pairs[:-1] if pairs[1:] and pairs[-1] == ["id", "asc"] else pairs
        two = len(sorts) == 2 and all(field in ordered.fields(schema) for field, _ in sorts)
        if len(sorts) > 1 and not two:
            return "sorting by more than one attribute", None
        field = pairs[0][0]
        by_key = field == "id" and type_of(schema.get("id")) in ("string", "uuid")
        if not by_key and field not in ordered.fields(schema):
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
    field, op, value = expr[:3]
    kind = attributes.fields(schema).get(field)
    if op in ("Lt", "Lte", "Gt", "Gte"):
        return None if field in ordered.fields(schema) and value is not None else op
    if kind is None or op not in ("Eq", "In", "Contains", "ContainsAny"):
        return op
    array = kind.startswith("[]")
    values = value if op in ("In", "ContainsAny") or op == "Eq" and array else [value]
    if op == "Eq" and array and not values or not array and None in values:
        return op
    if not attributes.may_be_unposted(kind.removeprefix("[]")):
        return None
    return None if all(attributes.postable(attributes._value(item)) for item in values) else op


def describe(body, records, documents, budget):
    """The plan text: a line per part, each beginning with its path, and one for a fusion."""
    lines = []
    parts = body.get("queries", [body])
    for part, record in zip(parts, records, strict=True):
        notes = [f"{documents} documents"]
        if record.path == SCAN:
            notes.append(f"reads every one: {record.reason}")
        elif record.path.startswith("vector") and part.get("filters") is not None:
            notes.append(
                "reads those that can match, or, unless the index can test the filter, every one, "
                f"if the page is not settled by the nearest {budget}"
            )
        elif record.path != "candidates" and isinstance(part.get("limit"), dict):
            if "per" in part["limit"]:
                notes.append(f"or every one, if its first {min(budget, 10_000)} rows hold no full page")
        steps = [
            f"{record.path} ({'; '.join(notes)})",
            "Filter" if part.get("filters") is not None else None,
            "Aggregate" if "aggregate_by" in part else "Exact ranking",
            "Project",
        ]
        lines.append(" -> ".join(filter(None, steps)))
    if isinstance(rerank := body.get("rerank_by"), list):
        lines.append("RRF")
    elif rerank is not None:
        lines.append("Model reranking")
    return "\n".join(lines)
