"""Operability: background startup work, metrics and access log, disk space, shutdown, container."""

import sqlite3
import threading

import pytest
from fastapi.testclient import TestClient

from reef import api, index
from reef.store import Store

KEY = "operability-admin-key"
HEADERS = {"Authorization": f"Bearer {KEY}"}
WAIT = 30
DOCS = 200


def seed(path, names=("ns",), docs=DOCS):
    """Write `docs` tagged documents into each namespace, then mark every index as an older format."""
    store = Store(path)
    rows = [{"id": i, "tag": f"t{i % 10}", "v": [float(i), 1.0]} for i in range(docs)]
    for name in names:
        store.submit(name, {"upsert_rows": rows, "distance_metric": "euclidean_squared"})
    with sqlite3.connect(path) as db:
        db.execute("UPDATE index_meta SET version=version-1")
    return store


def blocked_backfill(monkeypatch):
    """Make index.backfill wait for the returned Event before running."""
    release = threading.Event()
    original = index.backfill

    def wait_then_backfill(store, stop=None):
        assert release.wait(WAIT)
        original(store, stop)

    monkeypatch.setattr(index, "backfill", wait_then_backfill)
    return release


TAG_QUERY = {"filters": ["tag", "Eq", "t3"], "rank_by": ["id", "asc"], "top_k": 100}


def test_healthz_answers_while_backfill_runs_and_queries_fall_back_to_scans(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    seed(path)
    release = blocked_backfill(monkeypatch)
    app = api.create_app(path, KEY)
    with TestClient(app, headers=HEADERS) as client:
        health = client.get("/healthz")
        assert health.status_code == 200 and health.headers["x-reef-startup"] == "running"
        meta = client.get("/v2/namespaces/ns/metadata").json()
        assert meta["index"]["status"] == "updating" and meta["index"]["unindexed_bytes"] > 0
        scanned = client.post("/v2/namespaces/ns/query", json=TAG_QUERY).json()
        assert scanned["performance"]["exhaustive_search_count"] == DOCS
        release.set()
        assert app.state.startup.wait(WAIT)
        assert client.get("/healthz").headers["x-reef-startup"] == "done"
        assert client.get("/v2/namespaces/ns/metadata").json()["index"] == {"status": "up-to-date"}
        indexed = client.post("/v2/namespaces/ns/query", json=TAG_QUERY).json()
        assert indexed["rows"] == scanned["rows"] and len(indexed["rows"]) == DOCS // 10
        assert indexed["performance"]["exhaustive_search_count"] < DOCS


def test_backfill_logs_progress_and_stops_between_namespaces(tmp_path, monkeypatch, caplog):
    path = tmp_path / "old.db"
    store = seed(path, names=("a", "b", "c"), docs=20)
    stop = threading.Event()
    rebuild = index.rebuild

    def rebuild_then_stop(*args):
        rebuild(*args)
        stop.set()

    monkeypatch.setattr(index, "rebuild", rebuild_then_stop)
    with caplog.at_level("INFO", logger="reef.index"):
        index.backfill(store, stop)
    with store.transaction() as db:
        valid = {n: index.valid(db, store.info(db, n)) for n in "abc"}
    assert valid == {"a": True, "b": False, "c": False}
    messages = [record.getMessage() for record in caplog.records]
    assert any("1 of 3" in m and "done in" in m for m in messages)
    assert any("stopped after 1 of 3" in m for m in messages)


def test_recovery_stops_between_operations(tmp_path):
    from reef import operations

    store = Store(tmp_path / "ops.db")
    store.submit("src", {"upsert_rows": [{"id": 1}]})
    tokens = [operations.enqueue(store, f"dst{i}", {"copy_from_namespace": "src"}) for i in range(2)]
    stop = threading.Event()
    stop.set()
    operations.recover(store, stop)
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM pending").fetchone()[0] == len(tokens)


def test_shutdown_stops_startup_work(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    seed(path, names=("a", "b"), docs=20)
    seen = []
    backfill_one = index._backfill_one

    def slow_one(store, name, position, total):
        seen.append(name)
        return backfill_one(store, name, position, total)

    monkeypatch.setattr(index, "_backfill_one", slow_one)
    release = blocked_backfill(monkeypatch)
    app = api.create_app(path, KEY)
    with TestClient(app, headers=HEADERS):
        pass  # Shutdown sets the stop event before the backfill is released.
    release.set()
    assert app.state.startup.wait(WAIT)
    assert seen == []


def test_metadata_stays_up_to_date_when_the_index_is_disabled(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    seed(path)
    monkeypatch.setenv("REEF_INDEX", "0")
    with TestClient(api.create_app(path, KEY), headers=HEADERS) as client:
        assert client.get("/v2/namespaces/ns/metadata").json()["index"] == {"status": "up-to-date"}
