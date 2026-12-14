import gzip
import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from reef.api import create_app
from reef.store import Store

BASE = "/v2/namespaces/library"
HEADERS = {"Authorization": "Bearer local-test"}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path / "test.db", "local-test"), headers=HEADERS) as c:
        yield c


def fetch(client, path=BASE):
    result = client.post(
        path + "/query", json={"rank_by": ["id", "asc"], "top_k": 100, "include_attributes": True}
    )
    assert result.status_code == 200, result.text
    return result.json()


def test_auth_compression_and_validation(client):
    assert client.get("/healthz", headers={"Authorization": ""}).status_code == 200
    assert client.get("/v1/namespaces", headers={"Authorization": "Bearer wrong"}).status_code == 401
    doc = {"upsert_rows": [{"id": 1, "n": 2}]}
    assert (
        client.post(
            BASE,
            content=gzip.compress(json.dumps(doc).encode()),
            headers={"content-encoding": "gzip", "content-type": "application/json"},
        ).status_code
        == 200
    )
    assert client.post(BASE, content=b"bad", headers={"content-encoding": "gzip"}).status_code == 400
    assert fetch(client)["rows"] == doc["upsert_rows"]


def test_restart_rollback_and_copy_on_write(client, tmp_path):
    original = [{"id": 1, "n": 1}, {"id": 2, "n": 2}]
    assert client.post(BASE, json={"upsert_rows": original}).is_success
    assert (
        client.post(BASE, json={"upsert_rows": [{"id": 1, "new": 1}, {"id": "bad"}]}).status_code == 400
    )
    assert "new" not in client.get("/v1/namespaces/library/schema").json()
    branch = "/v2/namespaces/work"
    assert client.post(branch, json={"branch_from_namespace": "library"}).is_success
    assert client.post(BASE, json={"patch_rows": [{"id": 1, "n": 5}]}).is_success
    assert client.delete(BASE).is_success
    with TestClient(create_app(tmp_path / "test.db", "local-test"), headers=HEADERS) as fresh:
        assert fetch(fresh, branch)["rows"] == original
        assert fresh.get(branch + "/metadata").json()["branching"] == {"parent": "library", "depth": 1}
        assert fresh.delete(branch).is_success
    with Store(tmp_path / "test.db").transaction() as db:
        assert db.execute("SELECT COUNT(*) FROM payloads").fetchone()[0] == 0


def test_pin_and_schema_changes(client):
    assert client.post(BASE, json={"upsert_rows": [{"id": 9, "name": "old"}]}).is_success
    meta = "/v1/namespaces/library/metadata"
    assert client.patch(meta, json={"pinning": {"replicas": 2}}).is_success
    assert fetch(client)["performance"]["cache_hit_ratio"] == 0
    assert fetch(client)["performance"]["cache_hit_ratio"] == 1
    assert client.post(BASE, json={"patch_rows": [{"id": 9, "name": "new"}]}).is_success
    assert fetch(client)["rows"][0]["name"] == "new"
    assert client.post("/v1/namespaces/library/schema", json={"name": {"drop": True}}).is_success
    assert fetch(client)["rows"] == [{"id": 9}]
    assert client.patch(meta, json={"pinning": None, "read_only": True}).is_success
    assert client.post(BASE, json={"deletes": [9]}).status_code == 400


def test_concurrent_conditional_writes(tmp_path):
    store = Store(tmp_path / "counter.db")

    def write(n):
        with store.transaction(write=True) as db:
            store.write(
                db,
                "counter",
                {"upsert_rows": [{"id": 1, "n": n}], "upsert_condition": ["n", "Lt", {"$ref_new": "n"}]},
            )

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(40)))
    assert store.snapshot("counter")[1] == [{"id": 1, "n": 39}]


def test_legacy_and_pagination(client):
    assert client.post(
        "/v1/namespaces/library",
        json={"ids": [1, 2], "vectors": [[1, 0], [0, 1]], "distance_metric": "cosine_distance"},
    ).is_success
    assert client.get("/v1/namespaces/library?page_size=1").json()["next_cursor"] == "1"
    assert client.post("/v2/namespaces/lib_2", json={"copy_from_namespace": "library"}).is_success
    page = client.get("/v1/namespaces?prefix=lib&page_size=1").json()
    assert page["namespaces"] == [{"id": "lib_2"}]
    second = client.get("/v1/namespaces", params={"cursor": page["next_cursor"], "prefix": "lib"}).json()
    assert second["namespaces"] == [{"id": "library"}]
    assert (
        client.post(
            "/v1/namespaces/library/_debug/recall", json={"num": 1, "include_ground_truth": True}
        ).json()["avg_ann_count"]
        == 2
    )


def test_backup_includes_committed_data(client, tmp_path):
    from reef.backup import backup

    docs = [{"id": 100, "title": "Sea otters"}]
    assert client.post(BASE, json={"upsert_rows": docs}).is_success
    target = tmp_path / "restore.db"
    with target.open("xb") as output:
        backup(tmp_path / "test.db", output)
    assert Store(target).snapshot("library")[1] == docs
