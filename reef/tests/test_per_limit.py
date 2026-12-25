"""Pages with limit.per from the index, and work that the parts of a multi-query share."""

import json
import random

import pytest

from reef import counts, source
from reef.config import index_settings
from reef.source import IndexedSource
from reef.store import Store
from tests.differential import replaced

URL = "/v2/namespaces/docs"
SCHEMA = {
    "text": {"type": "string", "full_text_search": True},
    "group": "string",
    "tags": "[]string",
    "n": "int",
    "f": "float",
    "day": "datetime",
    "hidden": {"type": "string", "filterable": False},
    "same": "string",
    "vec": {"type": "[3]f32", "ann": True},
    "other": {"type": "[2]f32", "ann": True},
}
SIZE = 300
LONG = "long " * 80
# Every document has the word, so a filter on it is answered from the index but bounds nothing.
BROAD = ["n", "Gte", 0]
RANKINGS = {
    "bm25": {"rank_by": ["text", "BM25", "coral"]},
    "words": {"rank_by": ["Sum", [["text", "BM25", "coral reef"], ["text", "BM25", "kelp"]]]},
    "prefix": {"rank_by": ["text", "BM25", "co", {"last_as_prefix": True}]},
    "bm25_filter": {"rank_by": ["text", "BM25", "coral reef"], "filters": BROAD},
    "sort": {"rank_by": ["n", "desc"]},
    "sort_filter": {"rank_by": ["n", "asc"], "filters": ["group", "NotEq", "g1"]},
    "two_sorts": {"rank_by": [["n", "desc"], ["day", "asc"]]},
    "ann": {"rank_by": ["vec", "ANN", [1, 0, 0]]},
    "knn_filter": {"rank_by": ["vec", "kNN", [0, 1, 0]], "filters": BROAD},
}
GROUPS = [["group"], ["tags"], ["n"], ["f"], ["day"], ["hidden"], ["same"], ["id"], ["group", "f"]]
GROUPS += [["vec"], ["text"]]


def documents():
    """Documents with many ties, in groups of every kind of value: null, missing, long, empty."""
    rng = random.Random(44)
    rows = []
    for i in range(SIZE):
        row = {
            "id": i,
            "text": " ".join(rng.choices(["coral", "reef", "kelp"], k=rng.randint(1, 4))),
            "group": rng.choice(["g1", "g2", "g3", None, "", LONG, LONG + "b", '"g1"']),
            "tags": rng.choice([None, [], ["a", "b"], ["b", "a"], ["a", "b", "a"]]),
            "n": rng.choice([0, 1, 2, 3, None]),
            "f": rng.choice([0.0, -0.0, 0.1, 0.30000000000000004, 0.3, None]),
            "day": rng.choice(["2024-01-01", "2024-01-01T00:00:00.001Z", None]),
            "hidden": rng.choice(["x", "y", None]),
            "same": "all",
            "vec": rng.choice([[1, 0, 0], [0, 1, 0], [1, 1, 0], [0, 0, 1]]),
            "other": [i % 3, 1],
        }
        kept = ("id", "vec", "other")
        rows.append({name: row[name] for name in row if name in kept or rng.random() < 0.95})
    return rows


@pytest.fixture
def docs(client, monkeypatch):
    monkeypatch.setenv("REEF_INDEX", "1")
    body = {"schema": SCHEMA, "distance_metric": "cosine_distance", "upsert_rows": documents()}
    response = client.post(URL, json=body)
    assert response.is_success, response.text
    return client


@pytest.fixture
def scans(monkeypatch):
    """The names of the methods that read every document, one entry for each call."""
    seen = []

    def spy(owner, name):
        original = getattr(owner, name)

        def called(*args, **options):
            seen.append(name)
            return original(*args, **options)

        monkeypatch.setattr(owner, name, called)

    spy(Store, "scan")
    spy(IndexedSource, "_scan_partial")
    return seen


def ask(client, body):
    """(status, the answer without its times and the reader cache, the plan header)."""
    response = client.post(f"{URL}/query", json=body)
    answer = response.json()
    if response.is_success:
        performance = answer["performance"]
        for name in ("server_total_ms", "query_execution_ms", "cache_hit_ratio", "cache_temperature"):
            del performance[name]
    # Text, not values: the order of the attributes in a hit is part of the response.
    return response.status_code, json.dumps(answer), response.headers.get("x-reef-plan")


def reference(client, body):
    """What ask() returns when every document is read."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("REEF_INDEX", "0")
        return ask(client, body)[:2]


@pytest.mark.parametrize("groups", GROUPS, ids=",".join)
@pytest.mark.parametrize("ranking", RANKINGS)
def test_pages_equal_the_scan(docs, ranking, groups):
    rng = random.Random(f"{ranking}{groups}")
    answered = 0
    for _ in range(12):
        # From pages found at once to groups that no page of the budget can fill.
        settings = (
            (source, "PER_DEPTH", rng.choice([1, 2, 4])),
            (source, "PER_GROWTH", rng.choice([2, 4])),
            (source, "SIZE_BATCH", rng.choice([2, 1000])),
            (index_settings, "filter_budget", rng.choice([20, 100, 20_000])),
        )
        per = {"attributes": groups, "limit": rng.choice([1, 2, 7])}
        body = RANKINGS[ranking] | {"limit": {"total": rng.choice([1, 3, 10, 40]), "per": per}}
        body["offset"] = rng.choice([0, 0, 1, 5])
        body["include_attributes"] = rng.choice([False, True, ["group"], ["other", "f"], []])
        with replaced(*settings):
            status, text, plan = ask(docs, body)
        assert (status, text) == reference(docs, body), body
        assert status == 200
        answered += plan != "scan"
    assert answered or groups == ["vec"]


@pytest.mark.parametrize("ranking", RANKINGS)
def test_no_scan_when_the_first_rows_settle_the_page(docs, scans, ranking):
    body = RANKINGS[ranking] | {"limit": {"total": 3, "per": {"attributes": ["group"], "limit": 1}}}
    status, text, plan = ask(docs, body)
    assert status == 200 and "scan" not in plan and not scans
    with replaced((index_settings, "disabled", {"per-deepen"})):
        assert ask(docs, body) == (status, text, "scan")
    assert scans


def test_a_ranking_that_ends_early_needs_no_scan(docs, scans):
    """All documents are in one group: the page ends with the ranking, not with the limit."""
    per = {"attributes": ["same"], "limit": 300}
    body = {"rank_by": ["n", "asc"], "limit": {"total": 9000, "per": per}}
    assert ask(docs, body)[2] == "ordered-walk" and not scans
    assert ask(docs, body)[:2] == reference(docs, body)


def test_too_many_rows_before_the_page_ends_are_a_scan(docs, scans):
    """One group and a second wanted row: the walk stops at its budget and says why it scans."""
    body = RANKINGS["bm25"] | {"limit": {"total": 9, "per": {"attributes": ["hidden"], "limit": 1}}}
    with replaced((index_settings, "filter_budget", 40)):
        assert ask(docs, body)[2] == "scan"
        text = docs.post(f"{URL}/explain_query", json=body).json()["plan_text"]
        assert ask(docs, body)[:2] == reference(docs, body)
    assert scans
    assert text.startswith("bm25-stream")  # Only the documents tell the hidden values.


def test_a_computed_attribute_and_a_projection_read_the_page(docs, scans):
    per = {"attributes": ["group"], "limit": 1}
    body = {
        "rank_by": ["text", "BM25", "coral"],
        "limit": {"total": 4, "per": per},
        "include_attributes": ["other"],
        "compute_attributes": {
            "marked": ["Highlight", "text"],
            "far": ["vec", "VectorDist", [0, 1, 0]],
        },
    }
    found = ask(docs, body)
    assert found[2] == "bm25-stream" and not scans
    assert found[:2] == reference(docs, body)


FILTER = ["And", [["n", "Gte", 1], ["text", "ContainsAnyToken", "coral"]]]
UNINDEXED = ["group", "Glob", "g*"]
COUNT = {"aggregate_by": {"n": ["Count"]}}
PARTS = [
    COUNT | {"filters": FILTER},
    COUNT | {"filters": FILTER, "group_by": ["group"]},
    COUNT | {"filters": FILTER, "group_by": ["tags"]},
    COUNT | {"filters": UNINDEXED},
    COUNT | {"filters": UNINDEXED, "group_by": ["group"]},
    {"aggregate_by": {"s": ["Sum", "f"]}, "filters": FILTER},
    {"aggregate_by": {"s": ["Sum", "f"]}, "filters": ["n", "Gte", 1]},
    {"aggregate_by": {"s": ["Sum", "f"]}, "filters": ["n", "Gte", 1.0]},
    {"aggregate_by": {"d": ["Distinct", "hidden"]}, "filters": FILTER},
    {"rank_by": ["n", "desc"], "limit": 5, "filters": FILTER},
    {"rank_by": ["hidden", "asc"], "limit": 5, "filters": FILTER, "include_attributes": True},
    {"rank_by": ["n", "desc"], "limit": 5, "filters": UNINDEXED, "include_attributes": True},
    {"rank_by": ["text", "BM25", "coral reef"], "limit": 5, "filters": FILTER},
    {"rank_by": ["vec", "ANN", [1, 0, 0]], "limit": 5, "filters": FILTER},
    RANKINGS["bm25"] | {"limit": {"total": 3, "per": {"attributes": ["group"], "limit": 1}}},
]
INVALID = [
    COUNT | {"filters": ["n", "Eq", "x"]},
    {"rank_by": ["n", "desc"], "limit": -1},
    {"rank_by": ["tags", "asc"], "limit": 1},
    {"rank_by": ["vec", "ANN", [1]], "limit": 1},
]


def test_a_multi_query_equals_its_parts_alone(docs):
    rng = random.Random(7)

    def alone(part):
        response = docs.post(f"{URL}/query", json=part)
        answer = response.json()
        answer.pop("billing", None), answer.pop("performance", None)
        return response.status_code, answer

    for run in range(60):
        parts = rng.choices(PARTS, k=rng.randint(2, 6))
        if run % 4 == 0:
            parts.insert(2, rng.choice(INVALID))
        budget = rng.choice([10, 150, 20_000])
        with replaced((index_settings, "filter_budget", budget)):
            status, together = alone({"queries": parts})
            answers = [alone(part) for part in parts]
        failed = next((answer for answer in answers if answer[0] != 200), None)
        if failed:
            assert (status, together) == failed, parts
        else:
            assert (status, together) == (200, {"results": [answer for _, answer in answers]}), parts
        assert (status, together) == alone({"queries": parts})


def test_parts_with_one_filter_share_its_keys_and_rows(docs, scans, monkeypatch):
    counted, tested = [], []
    matching, passing = counts.matching, IndexedSource.passing
    monkeypatch.setattr(counts, "matching", lambda *args: counted.append(1) or matching(*args))

    def spied(self, rows, expr, matches):
        return passing(self, rows, expr, lambda row: tested.append(row["id"]) or matches(row))

    monkeypatch.setattr(IndexedSource, "passing", spied)
    asked = {"queries": [COUNT | {"filters": FILTER}] * 4}
    assert ask(docs, asked)[2] == ",".join(["count-index"] * 4)
    assert len(counted) == 1
    facets = [
        COUNT | {"filters": UNINDEXED, "group_by": [name, "hidden"]} for name in ("group", "same", "f")
    ]
    once = ask(docs, {"queries": facets})
    assert once[0] == 200, once
    assert scans == ["_scan_partial"] and len(tested) == SIZE
    with replaced((index_settings, "disabled", {"filter-memo"})):
        assert ask(docs, {"queries": facets}) == once
        assert ask(docs, asked)[2] == ",".join(["count-index"] * 4)
    assert len(tested) == 4 * SIZE and len(counted) == 5


def test_equal_numbers_of_another_type_are_another_filter(docs):
    """1 and 1.0 are equal in Python, but an integer attribute refuses the second."""
    parts = [COUNT | {"filters": ["n", "Eq", value]} for value in (1, 1.0, True)]
    for first in parts:
        for second in parts:
            together = docs.post(f"{URL}/query", json={"queries": [first, second]})
            alone = [docs.post(f"{URL}/query", json=part) for part in (first, second)]
            failed = [answer.json() for answer in alone if not answer.is_success]
            assert together.status_code == (400 if failed else 200)
            if failed:
                assert together.json() == failed[0]
