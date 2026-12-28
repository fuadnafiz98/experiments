import pytest

from reef.models import LEXICAL, search
from reef.query import query
from reef.source import ListSource

SCHEMA = {
    "n": "uint",
    "text": {"type": "string", "full_text_search": True},
    "v": {"type": "[2]f32"},
}
ROWS = [
    {"id": i, "n": i % 3, "text": text, "v": [float(i), 1.0]}
    for i, text in enumerate(
        [
            "red fox runs",
            "brown bear sleeps",
            "red bear and red fox",
            "quick fox",
            "lazy dog sleeps",
            "red red red",
            "fox and dog",
        ],
        1,
    )
]


class Recording:
    def __init__(self, rows, keep, corpus=None):
        self._rows = rows
        self.subset = [row for row in rows if row["id"] in keep]
        self.corpus = self.subset if corpus is None else corpus
        self.selected = []
        self.looked_up = []

    def select(self, part, schema, metric):
        self.selected.append(part)
        return self.subset, self.corpus

    def lookup(self, ids):
        ids = list(ids)
        self.looked_up.append(ids)
        return {row["id"]: row for row in self._rows if row["id"] in ids}

    def all(self):
        raise AssertionError("engine reached around the source")


def ids(result):
    return [row["id"] for row in result["rows"]]


KEEP = {2, 3, 5, 6}


def test_ranking_and_filters_use_selected_rows():
    source = Recording(ROWS, KEEP)
    assert ids(query(source, {"rank_by": ["id", "asc"], "limit": 10}, SCHEMA, None)) == [2, 3, 5, 6]
    body = {"rank_by": ["id", "desc"], "filters": ["n", "Eq", 0], "limit": 10}
    assert ids(query(source, body, SCHEMA, None)) == [6, 3]
    assert len(source.selected) == 2


def test_aggregation_uses_selected_rows():
    source = Recording(ROWS, KEEP)
    body = {"aggregate_by": {"c": ["Count"], "s": ["Sum", "n"]}}
    assert query(source, body, SCHEMA, None) == {"aggregations": {"c": 4, "s": 4}}
    grouped = query(source, {**body, "group_by": ["n"]}, SCHEMA, None)["aggregation_groups"]
    assert [group["c"] for group in grouped] == [2, 2]


def test_bm25_uses_source_corpus():
    full = query(ROWS, {"rank_by": ["text", "BM25", "red fox"], "limit": 10}, SCHEMA, None)
    expected = {row["id"]: row["$dist"] for row in full["rows"]}
    body = {"rank_by": ["text", "BM25", "red fox"], "limit": 10}
    narrow = query(Recording(ROWS, KEEP), body, SCHEMA, None)["rows"]
    wide = query(Recording(ROWS, KEEP, corpus=ROWS), body, SCHEMA, None)["rows"]
    assert {row["id"] for row in wide} == {3, 6}
    assert all(row["$dist"] == pytest.approx(expected[row["id"]]) for row in wide)
    assert [row["$dist"] for row in narrow] != [row["$dist"] for row in wide]


def test_rrf_fetches_fused_rows_through_lookup():
    source = Recording(ROWS, KEEP)
    body = {
        "queries": [
            {"rank_by": ["id", "asc"], "limit": 3},
            {"rank_by": ["text", "BM25", "red"], "limit": 3},
        ],
        "rerank_by": ["RRF"],
        "limit": 10,
    }
    result = query(source, body, SCHEMA, None)["results"][0]
    assert set(ids(result)) <= KEEP
    assert sorted(source.looked_up[0]) == sorted(ids(result))


def test_model_rerank_fetches_candidates_through_lookup():
    source = Recording(ROWS, KEEP)
    body = {
        "rank_by": ["id", "asc"],
        "limit": 10,
        "rerank_by": {"model": LEXICAL, "query": "red", "attribute": "text"},
    }
    result, _ = search(source, body, SCHEMA, None)
    assert ids(result) == [3, 6, 2, 5]
    assert source.looked_up == [[2, 3, 5, 6]]


BODIES = [
    {"rank_by": ["v", "ANN", [1.0, 0.5]], "limit": 3, "include_attributes": True},
    {"rank_by": ["text", "BM25", "red fox"], "filters": ["n", "NotEq", 2], "limit": 4},
    {"aggregate_by": {"c": ["Count"]}, "group_by": ["n"]},
    {
        "queries": [
            {"rank_by": ["text", "BM25", "fox"], "limit": 5},
            {"rank_by": ["v", "kNN", [2.0, 1.0]], "limit": 5},
        ]
    },
    {
        "queries": [
            {"rank_by": ["text", "BM25", "dog"], "limit": 5},
            {"rank_by": ["n", "asc"], "limit": 5},
        ],
        "rerank_by": ["RRF", {"rank_constant": 10}],
        "limit": 4,
    },
    {
        "rank_by": ["text", "BM25", "red bear"],
        "limit": 5,
        "include_attributes": ["text"],
        "rerank_by": {"model": LEXICAL, "query": "bear", "attribute": "text"},
    },
    {
        "rank_by": ["text", "BM25", "fox"],
        "limit": 3,
        "compute_attributes": {"hit": ["Highlight", "text", {"fragment_by": "none"}]},
    },
]


@pytest.mark.parametrize("body", BODIES)
def test_list_source_matches_plain_list(body):
    assert search(ListSource(ROWS), body, SCHEMA, "cosine_distance") == search(
        ROWS, body, SCHEMA, "cosine_distance"
    )
    if "rerank_by" not in body or isinstance(body["rerank_by"], list):
        assert query(ListSource(ROWS), body, SCHEMA, "cosine_distance") == query(
            ROWS, body, SCHEMA, "cosine_distance"
        )


def test_list_source_accounting():
    source = ListSource(ROWS, 123)
    assert (source.count, source.examined, source.size) == (7, 7, 123)
    assert source.all() is ROWS
    assert source.lookup([3, 99, 1]) == {3: ROWS[2], 1: ROWS[0]}
    assert ListSource([]).size == 0
