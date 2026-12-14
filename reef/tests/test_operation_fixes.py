import json
import sqlite3

from fastapi.testclient import TestClient

from reef import operations
from reef.api import create_app
from reef.store import Store

HEADERS = {"Authorization": "Bearer local-test"}


def busy_store(path, failures):
    store = Store(path)
    real = store.transaction
    calls = {"left": failures}

    def transaction(write=False):
        if write and calls["left"]:
            calls["left"] -= 1
            raise sqlite3.OperationalError("database is locked")
        return real(write)

    store.transaction = transaction
    return store, real


def test_background_completion_retries_busy_lock(tmp_path):
    store = Store(tmp_path / "ops.db")
    with store.transaction(write=True) as db:
        store.write(db, "src", {"upsert_rows": [{"id": 1}]})
    token = operations.enqueue(store, "dst", {"copy_from_namespace": "src"})
    busy, _ = busy_store(store.path, 3)
    sleeps = []
    operations.run(busy, token, sleep=sleeps.append)
    assert sleeps == [0.5, 1, 2]
    with store.transaction() as db:
        assert not db.execute("SELECT * FROM pending").fetchall()
        op = json.loads(db.execute("SELECT result FROM operations").fetchone()[0])
    assert op["status"] == "finished"
    assert op["result"]["success"]["rows_affected"] == 1


def test_background_completion_left_for_recovery(tmp_path):
    store = Store(tmp_path / "ops.db")
    with store.transaction(write=True) as db:
        store.write(db, "src", {"upsert_rows": [{"id": 1}]})
    token = operations.enqueue(store, "dst", {"copy_from_namespace": "src"})
    busy, _ = busy_store(store.path, 99)
    sleeps = []
    operations.run(busy, token, sleep=sleeps.append)
    assert len(sleeps) == 4
    with store.transaction() as db:
        assert [row[0] for row in db.execute("SELECT token FROM pending")] == [token]
    operations.recover(store)
    assert store.snapshot("dst")[1] == [{"id": 1}]


def test_unexpected_completion_error_is_terminal(tmp_path, monkeypatch):
    store = Store(tmp_path / "ops.db")
    token = operations.enqueue(store, "dst", {"copy_from_namespace": "src"})

    def boom(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(store, "write", boom)
    operations.run(store, token, sleep=lambda delay: None)
    with store.transaction() as db:
        assert not db.execute("SELECT * FROM pending").fetchall()
        op = json.loads(db.execute("SELECT result FROM operations").fetchone()[0])
    assert op["status"] == "finished"
    assert op["result"]["error"]["status_code"] == 500


def test_namespace_delete_forgets_operations(tmp_path):
    path = tmp_path / "ops.db"
    with TestClient(create_app(path, "local-test"), headers=HEADERS) as client:
        rows = [{"id": i, "vector": [float(i), 1.0]} for i in range(3)]
        assert client.post(
            "/v2/namespaces/secret", json={"upsert_rows": rows, "distance_metric": "euclidean_squared"}
        ).is_success
        response = client.post(
            "/v1/namespaces/secret/_debug/recall",
            json={"rank_by": ["vector", "ANN", [0, 1]], "include_ground_truth": True},
            headers={"Prefer": "respond-async"},
        )
        assert response.status_code == 202
        location = response.headers["Location"]
        assert "ground_truth" in client.get(location).json()["result"]["success"]
        assert client.delete("/v2/namespaces/secret").is_success
        assert client.get(location).status_code == 404
        assert client.post("/v2/namespaces/secret", json={"upsert_rows": [{"id": 99}]}).is_success
        assert client.get(location).status_code == 404
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM operations").fetchone() == (0,)


def test_pending_copy_into_deleted_namespace_is_cancelled(tmp_path):
    path = tmp_path / "ops.db"
    with TestClient(create_app(path, "local-test"), headers=HEADERS) as client:
        assert client.post("/v2/namespaces/src", json={"upsert_rows": [{"id": 1}]}).is_success
        assert client.post("/v2/namespaces/dst", json={"upsert_rows": [{"id": 2}]}).is_success
        store = Store(path)
        token = operations.enqueue(store, "dst", {"copy_from_namespace": "src"})
        assert client.delete("/v2/namespaces/dst").is_success
        assert client.get(f"/v1/namespaces/dst/operations/{token}").status_code == 404
        operations.complete(store, token)
        assert client.get("/v2/namespaces/dst/metadata").status_code == 404
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM pending").fetchone() == (0,)


def test_poll_expires_old_results(tmp_path):
    path = tmp_path / "ops.db"
    with TestClient(create_app(path, "local-test"), headers=HEADERS) as client:
        assert client.post("/v2/namespaces/src", json={"upsert_rows": [{"id": 1}]}).is_success
        old = client.post("/v2/namespaces/a/async", json={"copy_from_namespace": "src"})
        fresh = client.post("/v2/namespaces/b/async", json={"copy_from_namespace": "src"})
        with sqlite3.connect(path) as db:
            db.execute("UPDATE operations SET created=created-7200 WHERE name='a'")
        assert client.get(fresh.headers["Location"]).status_code == 200
        with sqlite3.connect(path) as db:
            assert db.execute("SELECT name FROM operations").fetchall() == [("b",)]
        assert client.get(old.headers["Location"]).status_code == 404
