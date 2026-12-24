"""A filtered query with an invalid plan fails before documents are read, unless one could fail first."""

import base64
import json

import pytest
from fastapi.testclient import TestClient

from reef.api import create_app
from reef.filters import compile_filter
from reef.query import _plan
from reef.source import IndexedSource
from reef.store import Store

SCHEMA = {
    "id": "uint",
    "cat": "string",
    "n": "int",
    "nums": "[]int",
    "text": {"type": "string", "full_text_search": True},
    "vec": {"type": "[2]f32", "ann": True},
}
ROWS = [
    {
        "id": i,
        "cat": "ab"[i % 2],
        "n": i if i % 3 else None,
        "nums": [1, i],
        "text": "coral",
        "vec": [i, 1],
    }
    for i in range(1, 9)
]
# No document can make these fail.
SAFE = [
    ["cat", "Eq", "a"],
    ["n", "Lt", 5],
    ["n", "Gte", None],
    ["nums", "Contains", 1],
    ["nums", "Lt", [1, 3]],
    ["nope", "Lt", 3],
    ["text", "ContainsAllTokens", "coral"],
    ["Not", ["cat", "Eq", "zz"]],
    ["And", []],
    ["Or", [["cat", "Eq", "a"], ["n", "In", [1, 2]]]],
]
# Comparing [1, i] with [1, None] fails: the first elements tie and the second has no order.
FAILING = [
    ["nums", "Lt", [1, None]],
    ["Not", ["nums", "Gte", [1, None]]],
    ["And", [["cat", "Eq", "a"], ["nums", "Lt", [1, None]]]],
    ["Or", [["cat", "Eq", "a"], ["nums", "Lt", [1, None]]]],
]
# The same comparison, but no stored document reaches it.
HARMLESS = [["nums", "Lt", [9, None]], ["And", [["cat", "Eq", "zz"], ["nums", "Lt", [1, None]]]]]
INVALID = [
    ["cat", "Bogus", 1],
    ["cat"],
    ["n", "Eq", "text"],
    ["vec", "Eq", 1],
    ["n", "Lt", {"$ref_new": "n"}],
]
RANKED = [
    {"rank_by": ["id", "asc"], "limit": 3},
    {"rank_by": ["vec", "ANN", [1, 0]], "limit": 3},
    {"rank_by": ["text", "BM25", "coral"], "limit": 3},
    # Invalid too, but ranking comes after the plan.
    {"rank_by": ["vec", "ANN", [1]], "limit": 3},
    {"rank_by": ["cat", "up"], "limit": 3},
]
BAD_PLANS = [
    {"limit": -1},
    {"limit": "3"},
    {"limit": 3, "top_k": 3},
    {"limit": 3, "offset": -1},
    {"limit": {"total": 3, "per": {"attributes": ["nope"], "limit": 1}}},
    {"include_attributes": ["nope"]},
    {"include_attributes": ["cat"], "exclude_attributes": ["n"]},
    {"group_by": ["cat"]},
]
BAD_AGGREGATES = [
    {"aggregate_by": {}},
    {"aggregate_by": {"n": ["Sum", "cat"]}},
    {"aggregate_by": {"n": ["Count"]}, "group_by": ["nope"]},
    {"aggregate_by": {"n": ["Count"]}, "group_by": []},
    {"aggregate_by": {"n": ["Count"]}, "offset": 1},
    {"aggregate_by": {"n": ["Count"]}, "include_attributes": True},
]
# Every plan with one ranking, and every ranking with one plan.
BAD = [RANKED[0] | change for change in BAD_PLANS]
BAD += [ranked | {"include_attributes": ["nope"]} for ranked in RANKED[1:]] + BAD_AGGREGATES
LAYOUTS = {
    "plain": {},
    "pinned": {},
    "sharded": {"sharding": {"num_shards": 2}},
    "sealed": {"encryption": {"mode": "customer-managed", "key_name": "local"}},
}
SETTINGS = [
    ("plain", "1"),
    ("plain", "0"),
    ("pinned", "1"),
    ("pinned", "0"),
    ("sharded", "0"),
    ("sealed", "1"),
    ("sealed", "0"),
]


def failure(check, *args, **options):
    """The message of the ValueError that `check` raises, or None."""
    try:
        check(*args, **options)
    except ValueError as exc:
        return str(exc)
    return None


def expected_error(body):
    """The error of a query in the documented order: filter, then documents, then plan."""
    filters = body["filters"]
    if error := failure(compile_filter, filters, SCHEMA, allow_ref_new=False):
        return error
    predicate = compile_filter(filters, SCHEMA)
    return failure(lambda: [predicate(row) for row in ROWS]) or failure(
        _plan, body, SCHEMA, "rank_by" in body
    )


@pytest.fixture
def reads(monkeypatch):
    """One entry per scan or point read of documents."""
    seen = []

    def count(owner, name):
        original = getattr(owner, name)

        def counted(*args):
            seen.append(name)
            return original(*args)

        monkeypatch.setattr(owner, name, counted)

    count(Store, "scan")
    count(IndexedSource, "_body")
    count(IndexedSource, "_scan_partial")
    return seen


@pytest.fixture
def app(tmp_path, monkeypatch):
    """A client over one namespace per layout, all with the same documents."""
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"local": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    headers = {"Authorization": "Bearer local"}
    with TestClient(create_app(tmp_path / "x.db", "local"), headers=headers) as client:
        for name, layout in LAYOUTS.items():
            body = {"schema": SCHEMA, "distance_metric": "cosine_distance", "upsert_rows": ROWS}
            assert client.post(f"/v2/namespaces/{name}", json=body | layout).is_success
        yield client


def cool(client, name):
    """Drop the snapshot of a pinned namespace, so that the next query would load it."""
    if name == "pinned":
        change = {"pinning": {"replicas": 1}}
        assert client.patch(f"/v1/namespaces/{name}/metadata", json=change).is_success


@pytest.mark.parametrize("name, enabled", SETTINGS)
def test_the_first_error_in_documented_order_wins(app, reads, monkeypatch, name, enabled):
    monkeypatch.setenv("REEF_INDEX", enabled)
    for filters in SAFE + FAILING + HARMLESS + INVALID:
        for bad in BAD:
            body = bad | {"filters": filters}
            if name == "sharded" and "ANN" in body.get("rank_by", ()) and filters in FAILING:
                continue  # Evaluated shard by shard, so a document of a later shard comes too late.
            cool(app, name)
            reads.clear()
            response = app.post(f"/v2/namespaces/{name}/query", json=body)
            assert response.status_code == (422 if "Bogus" in filters else 400), body
            assert response.json()["error"] == expected_error(body), body
            assert not reads or filters in FAILING + HARMLESS, body


def test_a_document_that_fails_the_filter_still_beats_the_plan():
    plan = {"rank_by": ["id", "asc"], "limit": -1}
    limit = "limit must be an integer from 1 to 10000"
    for filters in FAILING:
        assert expected_error(plan | {"filters": filters}) == "Incompatible values for " + (
            "Gte" if filters[0] == "Not" else "Lt"
        )
    for filters in SAFE + HARMLESS:
        assert expected_error(plan | {"filters": filters}) == limit


def test_legacy_queries_with_a_filter_fail_before_loading(app, reads):
    url = "/v1/namespaces/plain/query"
    for filters in (["cat", "Eq", "a"], {"cat": [["Eq", "a"]], "n": [["Gt", 1]]}):
        reads.clear()
        response = app.post(url, json={"top_k": -1, "filters": filters})
        assert response.status_code == 400 and "limit" in response.json()["error"]
        assert not reads
    response = app.post(url, json={"top_k": -1, "filters": {"nums": [["Lt", [1, None]]]}})
    assert response.json()["error"] == "Incompatible values for Lt" and reads
