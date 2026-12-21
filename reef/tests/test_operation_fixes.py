import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event

import pytest
from fastapi.testclient import TestClient

from reef import operations
from reef.api import create_app
from reef.store import Missing, Store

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
    assert op["result"]["error"] == {
        "status_code": 500,
        "detail": {"error": "Operation failed", "status": "error"},
    }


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


def operation_result(store, token):
    with store.transaction() as db:
        raw = db.execute("SELECT result FROM operations WHERE token=?", (token,)).fetchone()[0]
        assert db.execute("SELECT 1 FROM pending WHERE token=?", (token,)).fetchone() is None
    state = json.loads(operations.unpack(store, token, raw))
    assert state["status"] == "finished"
    return state["result"]


def test_restarted_copy_rejects_recreated_source(tmp_path):
    store = Store(tmp_path / "ops.db")
    store.submit("src", {"upsert_rows": [{"id": 1}]})
    token = operations.enqueue(store, "dst", {"copy_from_namespace": "src"})
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='src'")
    store.submit("src", {"upsert_rows": [{"id": 2}]})

    restarted = Store(store.path)
    operations.recover(restarted)
    assert operation_result(restarted, token)["error"]["status_code"] == 409
    assert restarted.snapshot("src")[1] == [{"id": 2}]
    with pytest.raises(Missing):
        restarted.snapshot("dst")


@pytest.mark.parametrize("operation", ["copy_from_namespace", "branch_from_namespace"])
def test_pending_copy_detects_replacement_of_empty_source(tmp_path, operation):
    store = Store(tmp_path / "ops.db")
    store.submit("src", {"create_namespace": True, "schema": {"id": "uint"}})
    store.submit("replacement", {"upsert_rows": [{"id": 5}]})
    token = operations.enqueue(store, "dst", {"copy_from_namespace": "src"})
    store.submit("src", {operation: "replacement"})
    operations.complete(store, token)
    assert operation_result(store, token)["error"]["status_code"] == 409
    with pytest.raises(Missing):
        store.snapshot("dst")


@pytest.mark.parametrize("transient", [False, True])
def test_pending_copy_cannot_replace_new_destination_lifetime(tmp_path, transient):
    store = Store(tmp_path / "ops.db")
    store.submit("src", {"upsert_rows": [{"id": 1}]})
    token = operations.enqueue(store, "dst", {"copy_from_namespace": "src"})
    store.submit("dst", {"create_namespace": True, "schema": {"id": "uint"}})
    if transient:
        # Keep the operation row to exercise the lifetime check independently of API deletion.
        with store.transaction(write=True) as db:
            db.execute("DELETE FROM namespaces WHERE name='dst'")
    operations.complete(store, token)
    assert operation_result(store, token)["error"]["status_code"] == 409
    if transient:
        with pytest.raises(Missing):
            store.snapshot("dst")
    else:
        assert store.snapshot("dst")[1] == []


def test_legacy_unbound_copy_fails_after_migration(tmp_path):
    store = Store(tmp_path / "ops.db")
    store.submit("src", {"upsert_rows": [{"id": 1}]})
    old_token = operations.enqueue(store, "old-dst", {"copy_from_namespace": "src"})
    with store.transaction(write=True) as db:
        db.execute("DROP TRIGGER namespace_created")
        db.execute("DROP TRIGGER namespace_deleted")
        db.execute("DROP TABLE namespace_lifetimes")
        db.execute("ALTER TABLE pending DROP COLUMN lifetimes")
    restarted = Store(store.path)
    new_token = operations.enqueue(restarted, "new-dst", {"copy_from_namespace": "src"})
    operations.recover(Store(restarted.path))
    assert operation_result(restarted, old_token)["error"]["status_code"] == 409
    with pytest.raises(Missing):
        restarted.snapshot("old-dst")
    assert operation_result(restarted, new_token)["success"]["rows_affected"] == 1
    assert restarted.snapshot("new-dst")[1] == [{"id": 1}]


def test_simultaneous_copy_completion_publishes_once_with_latest_source_data(tmp_path, monkeypatch):
    store = Store(tmp_path / "ops.db")
    store.submit("src", {"upsert_rows": [{"id": 1}]})
    store.submit("dst", {"create_namespace": True, "schema": {"id": "uint"}})
    token = operations.enqueue(store, "dst", {"copy_from_namespace": "src"})
    store.submit("src", {"upsert_rows": [{"id": 2}]})
    store.submit("dst", {"schema": {"other": "string"}})
    start = Barrier(2)
    original = store.write
    writes = []

    def observe(*args, **kwargs):
        writes.append(1)
        return original(*args, **kwargs)

    def complete():
        start.wait(timeout=5)
        operations.complete(store, token)

    monkeypatch.setattr(store, "write", observe)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(complete) for _ in range(2)]
        for future in futures:
            future.result(timeout=5)
    assert writes == [1]
    assert operation_result(store, token)["success"]["rows_affected"] == 2
    assert sorted(store.snapshot("dst")[1], key=lambda row: row["id"]) == [{"id": 1}, {"id": 2}]


def test_recall_rechecks_lifetime_under_publication_lock(tmp_path, monkeypatch):
    store = Store(tmp_path / "ops.db")
    store.submit(
        "vec", {"upsert_rows": [{"id": 1, "vector": [1, 0]}], "distance_metric": "cosine_distance"}
    )
    token = operations.schedule_recall(store, "vec", {"num": 1, "include_ground_truth": True})
    computed, publish = Event(), Event()
    original = operations.recall.evaluate

    def pause(*args, **kwargs):
        result = original(*args, **kwargs)
        computed.set()
        assert publish.wait(5)
        return result

    monkeypatch.setattr(operations.recall, "evaluate", pause)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(operations.complete, store, token)
        try:
            assert computed.wait(5)
            with store.transaction(write=True) as db:
                db.execute("DELETE FROM namespaces WHERE name='vec'")
                store.write(
                    db,
                    "vec",
                    {"upsert_rows": [{"id": 2, "vector": [1, 0]}], "distance_metric": "cosine_distance"},
                )
        finally:
            publish.set()
        future.result(timeout=5)
    result = operation_result(store, token)
    assert "success" not in result
    assert result["error"]["status_code"] == 409
