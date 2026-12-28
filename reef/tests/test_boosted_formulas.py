"""Score formulas with filters and dates are ranked from the index and equal the scan."""

from itertools import product

import pytest

from reef import plan, text_index
from reef.config import index_settings
from tests import test_bm25_filtered as text
from tests.test_bm25_filtered import LEAF, URL, ask, scanned

docs, text_docs, scans = text.docs, text.text_docs, text.scans


def decay(origin, **options):
    """Return a clause that prefers documents near a day."""
    return ["Decay", ["Dist", ["Attribute", "day"], origin], {"midpoint": "7d"} | options]


KIND = ["kind", "Eq", "b"]
ANSWERED = [
    ["Sum", [LEAF, ["Product", 2, KIND]]],
    ["Sum", [LEAF, ["Product", KIND, 0.1], ["n", "Gte", 2], KIND]],
    ["Max", [["Product", 0.1, LEAF], ["Not", KIND]]],
    [
        "Sum",
        [
            LEAF,
            ["And", [["kind", "In", ["a", "c"]], ["Or", [["n", "Lt", 1], ["day", "Gt", "2024-01-20"]]]]],
        ],
    ],
    ["Sum", [["text", "BM25", "nothing"], KIND]],
    ["Sum", [["text", "BM25", "kelp cor", {"last_as_prefix": True}], ["Product", 3, KIND]]],
    ["Sum", [LEAF, decay("2024-01-20")]],
    ["Sum", [LEAF, ["Product", 0.3, decay("2024-01-20T07:08:09.123+02:00", exponent=2.5)], KIND]],
    ["Max", [LEAF, ["Product", 5, decay("1970-01-01", midpoint="3s", exponent=90)]]],
    ["Product", 2, ["Sum", [["Max", [LEAF, KIND]], decay("0001-01-01")]]],
]
LEFT = [
    ["Sum", [LEAF, ["text", "Glob", "*sand"]]],
    ["Sum", [LEAF, ["Saturate", LEAF, {"midpoint": 1}]]],
    ["Sum", [LEAF, ["Decay", ["Dist", ["Max", [0, ["Attribute", "n"]]], 1], {"midpoint": 2}]]],
    ["Sum", [KIND, decay("2024-01-20")]],
]
INVALID = [
    ["kind", "Eq"],
    ["kind", "Eq", 3],
    ["And", [KIND, []]],
    ["Decay", ["Dist", ["Attribute", "day"], "soon"], {"midpoint": "7d"}],
    ["Decay", ["Dist", ["Attribute", "day"], 3], {"midpoint": "7d"}],
    ["Decay", ["Dist", ["Attribute", "day"], "2024-01-20"], {"midpoint": "0d"}],
    ["Decay", ["Dist", ["Attribute", "day"], "2024-01-20"], {}],
    ["Decay", ["Dist", ["Attribute", "day"], "2024-01-20"], {"midpoint": "7d", "exponent": -1}],
    ["Decay", ["Dist", ["Attribute", "day"], "2024-01-20"], 7],
]


@pytest.fixture
def partly_dated(docs):
    """Add documents without a day, without any text, and with a day before the epoch."""
    ids = [500, 501, 502, 503]
    if isinstance(
        docs.post(f"{URL}/query", json={"rank_by": ["id", "asc"], "limit": 1}).json()["rows"][0]["id"],
        str,
    ):
        ids = [*map(str, ids)]
    rows = [
        {"id": ids[0], "text": "coral", "kind": "b"},
        {"id": ids[1], "kind": "b", "n": 3},
        {"id": ids[2], "day": "1901-02-03T04:05:06.789Z"},
        {"id": ids[3]},
    ]
    assert docs.post(URL, json={"upsert_rows": rows}).is_success
    return docs


@pytest.mark.parametrize("rank_by", ANSWERED, ids=str)
def test_boosts_equal_the_scan_without_reading_every_document(partly_dated, monkeypatch, scans, rank_by):
    filters = [None, text.EXACT["negated"], text.EXACT["range"], text.RESIDUAL["glob"]]
    for expr, page in product(filters, text.PAGES):
        body = {"rank_by": rank_by, "include_attributes": ["day", "kind"]} | page
        body |= {"filters": expr} if expr else {}
        assert ask(partly_dated, body) == scanned(partly_dated, monkeypatch, body), body
    assert not scans


@pytest.mark.parametrize("rank_by", LEFT, ids=str)
def test_other_clauses_are_left_to_the_scan(text_docs, monkeypatch, scans, rank_by):
    body = {"rank_by": rank_by, "limit": 9}
    assert ask(text_docs, body) == scanned(text_docs, monkeypatch, body)
    assert len(scans) <= 1


@pytest.mark.parametrize("clause", INVALID, ids=str)
def test_invalid_clauses_fail_as_the_scan_does(text_docs, monkeypatch, clause):
    for rank_by in (["Sum", [LEAF, clause]], ["Sum", [clause, ["nope", "BM25", "x"]]]):
        body = {"rank_by": rank_by, "limit": 9}
        expected = scanned(text_docs, monkeypatch, body)
        assert expected[0] == 400 and ask(text_docs, body) == expected


def test_only_the_page_is_read(text_docs, monkeypatch):
    read = []
    body_of = text.IndexedSource._body
    monkeypatch.setattr(
        text.IndexedSource, "_body", lambda self, key: read.append(key) or body_of(self, key)
    )
    for rank_by in (ANSWERED[0], ANSWERED[6]):
        read.clear()
        response = text_docs.post(f"{URL}/query", json={"rank_by": rank_by, "limit": 4})
        assert response.headers["x-reef-plan"] == "bm25-combined" in plan.PATHS
        assert len(set(read)) == 4


def test_the_limits_of_the_arrays_leave_a_boost_to_the_scan(text_docs, monkeypatch, scans):
    body = {"rank_by": ANSWERED[6], "limit": 4}
    expected = scanned(text_docs, monkeypatch, body)
    monkeypatch.setattr(text_index, "MAX_UNION_POSTINGS", text.SIZE - 1)
    assert ask(text_docs, body) == expected and len(scans) == 1
    monkeypatch.undo()
    monkeypatch.setattr(index_settings, "disabled", frozenset({"bm25-filter-composite"}))
    assert ask(text_docs, body) == expected
