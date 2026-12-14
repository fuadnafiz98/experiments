"""Cross-route contract tests derived from the public API examples."""

import base64
import json
import struct

import pytest
from fastapi.testclient import TestClient

from reef import index, operations, readers
from reef.api import create_app
from reef.store import Store

BASE = "/v2/namespaces/team-a"
RECALL = "/v1/namespaces/team-a/_debug/recall"
ASYNC = {"Prefer": "respond-async"}


def auth(key):
    return {"Authorization": f"Bearer {key}"}


@pytest.fixture
def client(tmp_path, monkeypatch):
    grants = [
        {"key": "scoped", "prefix": "team-", "permissions": ["read", "list", "write"]},
        {"key": "list", "prefix": "team-", "permissions": ["list"]},
        {"key": "read", "prefix": "team-", "permissions": ["read"]},
        {"key": "write", "prefix": "team-", "permissions": ["write"]},
    ]
    path = tmp_path / "access.json"
    path.write_text(json.dumps(grants))
    monkeypatch.setenv("REEF_ACCESS_FILE", str(path))
    with TestClient(create_app(tmp_path / "test.db", "admin"), headers=auth("admin")) as c:
        for name in ("team-a", "team-b", "outside"):
            r = c.post(
                "/v2/namespaces/" + name,
                json={
                    "sharding": {"num_shards": 3},
                    "distance_metric": "cosine_distance",
                    "upsert_rows": [{"id": 1, "vector": [1, 0]}, {"id": 2, "vector": [0, 1]}],
                },
            )
            assert r.is_success, r.text
        yield c


def test_grants(client):
    page = client.get("/v1/namespaces?page_size=1", headers=auth("list")).json()
    assert page["namespaces"] == [{"id": "team-a"}]
    assert client.get(
        "/v1/namespaces", params={"cursor": page["next_cursor"]}, headers=auth("list")
    ).json()["namespaces"] == [{"id": "team-b"}]
    assert client.get("/v1/namespaces?prefix=out", headers=auth("scoped")).json()["namespaces"] == []
    assert client.get("/v1/namespaces", headers=auth("read")).status_code == 403
    assert client.get(BASE + "/metadata", headers=auth("list")).status_code == 403
    assert client.get(BASE + "/metadata", headers=auth("read")).is_success
    assert client.get("/v1/namespaces/outside", headers=auth("scoped")).status_code == 403
    assert client.delete(BASE, headers=auth("scoped")).status_code == 403
    for route in (
        "/v1/namespaces/team-copy",
        "/v2/namespaces/team-copy",
        "/v2/namespaces/team-copy/async",
    ):
        for field in ("copy_from_namespace", "branch_from_namespace"):
            for value in ("outside", {"source_namespace": "outside"}):
                assert client.post(route, headers=auth("scoped"), json={field: value}).status_code == 403
    assert (
        client.post(
            "/v2/namespaces/team-copy", headers=auth("write"), json={"copy_from_namespace": "team-a"}
        ).status_code
        == 403
    )
    assert client.post(
        "/v2/namespaces/team-copy", headers=auth("scoped"), json={"copy_from_namespace": "team-a"}
    ).is_success


def test_async_recall_and_polling(client):
    vector = base64.b64encode(struct.pack("<ff", 1, 0)).decode()
    response = client.post(
        RECALL,
        headers={**ASYNC, **auth("read")},
        json={"rank_by": ["vector", "ANN", vector], "include_ground_truth": True, "top_k": 1},
    )
    assert response.status_code == 202
    path = response.headers["location"]
    assert client.get(path.replace("team-a", "team-b")).status_code == 404
    op = client.get(path, headers=auth("read")).json()
    assert op["status"] == "finished"
    result = op["result"]["success"]
    assert result["ground_truth"][0]["query_vector"] == [1, 0]
    assert result["ground_truth"][0]["nearest_neighbors"][0]["id"] == 1
    assert result["avg_ann_count"] == result["avg_exhaustive_count"] == result["avg_recall"] == 1
    failure = client.post(RECALL, headers=ASYNC, json={"num": 0})
    assert client.get(failure.headers["location"]).json()["result"]["error"]["status_code"] == 400


def test_recall_detects_lost_candidate(client, monkeypatch):
    monkeypatch.setenv("REEF_INDEX", "0")  # the shard-local merge serves unindexed namespaces
    monkeypatch.setattr(readers, "partitioned", lambda *args: ({"rows": [{"id": 1}]}, 1, 2))
    measurement = client.post(RECALL, json={"num": 2, "top_k": 2}).json()
    assert measurement == {"avg_ann_count": 1, "avg_exhaustive_count": 2, "avg_recall": 0.5}


def test_recall_measures_the_index(client, monkeypatch):
    monkeypatch.setattr(index, "select", lambda source, *args: list(source.fetch(["1"]).values()))
    measurement = client.post(RECALL, json={"num": 2, "top_k": 2}).json()
    assert measurement == {"avg_ann_count": 1, "avg_exhaustive_count": 2, "avg_recall": 0.5}


def test_async_recovery_and_encrypted_results(tmp_path, monkeypatch):
    path = tmp_path / "keys.json"
    path.write_text(json.dumps({"abc": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(path))
    store = Store(tmp_path / "secret.db")
    with store.transaction(write=True) as db:
        store.write(
            db,
            "x",
            {
                "encryption": {"mode": "customer-managed", "key_name": "abc"},
                "distance_metric": "cosine_distance",
                "upsert_rows": [{"id": 1, "vector": [1, 0]}],
            },
        )
    token = operations.schedule_recall(store, "x", {"include_ground_truth": True, "num": 1})
    with store.transaction() as db:
        assert json.loads(db.execute("SELECT result FROM operations").fetchone()[0])["progress"]
    operations.recover(Store(store.path))
    with store.transaction() as db:
        raw = db.execute("SELECT result FROM operations").fetchone()[0]
        assert "sealed" in json.loads(raw)
        assert b"nearest_neighbors" not in raw
        assert json.loads(operations.unpack(store, token, raw))["result"]["success"]["avg_recall"] == 1


def test_error_shape_and_performance(client):
    response = client.get("/v1/namespaces?page_size=bad")
    assert response.status_code == 400 and response.json()["status"] == "error"
    stats = client.post(BASE + "/query", json={"rank_by": ["id", "asc"], "limit": 1}).json()[
        "performance"
    ]
    assert stats["approx_namespace_size"] == 2
    assert stats["last_included_write_at"]
