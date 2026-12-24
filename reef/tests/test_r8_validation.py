"""Requests that are invalid whatever the documents fail before any document is loaded."""

import base64
import json

import pytest
from fastapi.testclient import TestClient

from reef import models
from reef.api import create_app
from reef.models import search
from reef.source import ListSource
from reef.store import Store

SCHEMA = {
    "id": "uint",
    "cat": "string",
    "n": "int",
    "tags": "[]string",
    "text": {"type": "string", "full_text_search": True},
    "raw": {"type": "string", "filterable": False},
    "vec": {"type": "[2]f32", "ann": True},
}
ROWS = [
    {"id": i, "cat": "ab"[i % 2], "n": i, "tags": ["x"], "text": "coral reef", "vec": [i, 1]}
    for i in range(1, 9)
]
ORDER = {"rank_by": ["id", "asc"], "limit": 3}
COUNT = {"aggregate_by": {"n": ["Count"]}}
ANN = {"rank_by": ["vec", "ANN", [1, 0]], "limit": 3}
BASES = (ORDER, COUNT, ANN)

# Rejected before the first document is needed, whatever else the query says.
EARLY = [
    {"bogus": 1},
    {"distance_metric": "manhattan"},
    {"vector_encoding": "hex"},
    {"consistency": "strong"},
    {"consistency": {"level": "weird"}},
    {"consistency": {"level": "strong", "max_staleness_seconds": 5}},
    {"consistency": {"level": "eventual", "max_staleness_seconds": 0}},
    {"limit": -1},
    {"limit": 10_001},
    {"limit": "3"},
    {"limit": True},
    {"limit": {"total": 3, "extra": 1}},
    {"limit": {"per": {"attributes": ["cat"], "limit": 1}}},
    {"limit": {"total": 3, "per": {"attributes": [], "limit": 1}}},
    {"limit": {"total": 3, "per": {"attributes": ["nope"], "limit": 1}}},
    {"limit": {"total": 3, "per": {"attributes": ["cat"], "limit": 0}}},
    {"limit": 3, "top_k": 3},
    {"limit": 3, "offset": -1},
    {"limit": 3, "offset": 9_999},
    {"limit": 3, "offset": "1"},
    {"rank_by": None, "aggregate_by": None},
    {"rank_by": ["id", "asc"], "aggregate_by": {"n": ["Count"]}, "limit": 3},
    {"rank_by": ["nope", "asc"]},
    {"rank_by": [["nope", "asc"]]},
    {"rank_by": ["nope", "ANN", [1, 0]]},
    {"queries": []},
    {"queries": 5},
    {"queries": [1]},
    {"queries": [ORDER], "bogus": 1},
    {"queries": [{**ORDER, "limit": -1}]},
    {"queries": [{}]},
    {"rerank_by": {"model": "x"}},
    {"rerank_by": {"model": "nope", "query": "q", "attribute": "text"}},
]
# The filter is checked before documents are read, and so is everything else when there is none.
EARLY += [
    {"filters": ["cat", "Bogus", 1]},
    {"filters": ["cat"]},
    {"filters": "cat"},
    {"filters": ["n", "Eq", "text"]},
    {"filters": ["raw", "Eq", "x"]},
    {"filters": ["vec", "Eq", 1]},
    {"filters": ["text", "Glob", "["]},
    {"filters": ["n", "Lt", {"$ref_new": "n"}]},
    {"filters": ["Xor", [["cat", "Eq", "a"]]]},
    {"include_attributes": ["nope"]},
    {"include_attributes": ["cat"], "exclude_attributes": ["n"]},
    {"group_by": ["nope"]},
    {"group_by": []},
]
# Need documents first: a filter could fail on one, or ranking reports the error.
LATE = [
    {"filters": ["cat", "Eq", "a"], "limit": -1},
    {"filters": ["cat", "Eq", "a"], "offset": -1, "limit": 3},
    {"filters": ["tags", "Lt", ["x", None]], "limit": -1},
    {"compute_attributes": 5},
    {"compute_attributes": {"id": ["vec", "VectorDist", [1, 0]]}},
    {"rank_by": ["tags", "asc"]},
    {"rank_by": ["cat", "up"]},
    {"rank_by": ["vec", "ANN", [1]]},
    {"rank_by": ["vec", "ANN", "%%"]},
    {"rank_by": ["cat", "BM25", "coral"]},
    {"rank_by": ["text", "BM25", 5]},
    {"queries": [ORDER, {**ORDER, "limit": -1}]},
    {"queries": [ORDER, ORDER], "limit": 3},
    {"queries": [ORDER], "rerank_by": ["RRF"]},
]
AGGREGATES = [
    {"aggregate_by": spec}
    for spec in (
        {},
        [],
        "Count",
        {"n": []},
        {"n": ["Sum"]},
        {"n": ["Sum", "cat"]},
        {"n": ["Min", "vec"]},
    )
]
LEGACY = [
    {"include_vectors": 1},
    {"include_attributes": "cat"},
    {"top_k": -1},
    {"filters": {"cat": "a"}},
    {"filters": {"cat": [["Eq"]]}},
    {"rank_by": ["nope", "asc"]},
    {"vector_encoding_format": "hex"},
    {"consistency": 5},
    {"distance_metric": "x"},
]


def invalid_bodies():
    """(body, whether it must fail without documents) for the v2 query route."""
    for base in BASES:
        for change in EARLY:
            yield base | change, True
        for change in LATE:
            yield base | change, False
    for change in AGGREGATES:
        yield change, True


@pytest.fixture
def loads(monkeypatch):
    """One entry per scan of a namespace."""
    seen = []
    scan = Store.scan

    def counted(self, db, name, partition=None):
        seen.append(name)
        return scan(self, db, name, partition)

    monkeypatch.setattr(Store, "scan", counted)
    return seen


@pytest.fixture
def app(tmp_path, monkeypatch):
    """A client over one namespace per layout, all with the same documents."""
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"local": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    layouts = {
        "plain": {},
        "pinned": {},
        "sharded": {"sharding": {"num_shards": 2}},
        "sealed": {"encryption": {"mode": "customer-managed", "key_name": "local"}},
    }
    headers = {"Authorization": "Bearer local"}
    with TestClient(create_app(tmp_path / "x.db", "local"), headers=headers) as client:
        for name, layout in layouts.items():
            body = {"schema": SCHEMA, "distance_metric": "cosine_distance", "upsert_rows": ROWS}
            assert client.post(f"/v2/namespaces/{name}", json=body | layout).is_success
        assert repin(client).is_success
        yield client


def repin(client):
    """Pin the namespace anew, which drops its cached snapshot."""
    return client.patch("/v1/namespaces/pinned/metadata", json={"pinning": {"replicas": 1}})


@pytest.mark.parametrize(
    "enabled, name", [("0", "plain"), ("0", "sharded"), ("0", "sealed"), ("1", "plain"), ("1", "sealed")]
)
def test_invalid_queries_fail_first(app, loads, monkeypatch, enabled, name):
    monkeypatch.setenv("REEF_INDEX", enabled)
    check_invalid(app, loads, name)


@pytest.mark.parametrize("enabled", ["0", "1"])
def test_invalid_queries_fail_first_on_a_cold_pin(app, loads, monkeypatch, enabled):
    monkeypatch.setenv("REEF_INDEX", enabled)
    check_invalid(app, loads, "pinned", before=lambda: repin(app))


def check_invalid(client, loads, name, before=lambda: None):
    schema = client.get(f"/v1/namespaces/{name}/schema").json()
    rows = [row | {"vec": [float(x) for x in row["vec"]]} for row in ROWS]
    rejected = 0
    for body, early in invalid_bodies():
        before()
        loads.clear()
        response = client.post(f"/v2/namespaces/{name}/query", json=body)
        if response.is_success:
            assert not early, body
            continue
        rejected += 1
        with pytest.raises(ValueError) as expected:
            search(ListSource(rows), body, schema, "cosine_distance")
        assert response.json() == {"status": "error", "error": str(expected.value)}, body
        assert not (early and loads), body
    assert rejected > 150


def test_legacy_queries_fail_before_loading(app, loads):
    for body in LEGACY:
        loads.clear()
        assert app.post("/v1/namespaces/plain/query", json=body).status_code == 400, body
        assert not loads, body
    assert app.post("/v1/namespaces/plain/query", json={}).is_success
    assert loads == ["plain"]


def test_a_missing_key_still_wins(app, loads, monkeypatch):
    store = app.app.state.startup.store
    monkeypatch.setattr(store, "keys", {})
    for enabled in "01":
        monkeypatch.setenv("REEF_INDEX", enabled)
        for version in ("v1", "v2"):
            body = {"top_k": -1, "limit": -1}
            assert app.post(f"/{version}/namespaces/sealed/query", json=body).status_code == 503


def test_embedding_queries_call_the_model_once(app, loads, monkeypatch):
    calls = []
    embed = models.embed

    def counted(*args, **kwargs):
        calls.append(args)
        return embed(*args, **kwargs)

    monkeypatch.setattr(models, "embed", counted)
    monkeypatch.setenv("REEF_INDEX", "0")
    query = ["Embed", "coral", {"model": models.HASH}]
    for name in ("plain", "pinned", "sharded"):
        calls.clear()
        body = {"rank_by": ["vec", "ANN", query], "limit": 3}
        response = app.post(f"/v2/namespaces/{name}/query", json=body)
        assert response.is_success, response.text
        assert len(calls) == 1


def test_an_invalid_query_leaves_a_cold_pin_cold(app, loads, monkeypatch):
    monkeypatch.setenv("REEF_INDEX", "0")  # With an index nothing is loaded.

    def status():
        return app.get("/v1/namespaces/pinned/metadata").json()["pinning"]["status"]["ready_replicas"]

    url = "/v2/namespaces/pinned/query"
    assert app.post(url, json=ORDER | {"limit": -1}).status_code == 400
    assert status() == 0 and not loads
    first, second = (app.post(url, json=ORDER).json() for _ in range(2))
    assert first["rows"] == second["rows"] and loads == ["pinned"]
    assert [page["performance"]["cache_hit_ratio"] for page in (first, second)] == [0, 1]
    assert app.post(url, json=ORDER | {"limit": -1}).status_code == 400 and status() == 1
