"""Regression tests for request-path limits: global query cap, health probe, recall and startup."""

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import anyio.to_thread
import pytest
from fastapi.testclient import TestClient

from reef import api
from reef.admission import QueryBusy, QueryLimit

KEY = "test-key"
HEADERS = {"Authorization": f"Bearer {KEY}"}
WAIT = 5


def make_client(tmp_path):
    """Create a test client for a fresh database."""
    return TestClient(api.create_app(tmp_path / "test.db", KEY), headers=HEADERS)


def write(client, name, rows):
    """Upsert two-dimensional vector rows into a namespace."""
    response = client.post(
        f"/v2/namespaces/{name}",
        json={"upsert_rows": rows, "distance_metric": "euclidean_squared"},
    )
    assert response.status_code == 200, response.text


def block_searches(monkeypatch):
    """Make every v2 search block until the returned event is set; count entries."""
    release = threading.Event()
    entered = threading.Semaphore(0)
    original = api.run_search

    def blocked(*args, **kwargs):
        entered.release()
        assert release.wait(WAIT)
        return original(*args, **kwargs)

    monkeypatch.setattr(api, "run_search", blocked)
    return release, entered


QUERY = {"rank_by": ["vector", "ANN", [0, 0]], "top_k": 1}


def test_query_limit_unit_bounds_tickets_and_execution():
    limit = QueryLimit(executing=1, waiting=1)
    with limit.ticket(), limit.execute(deadline=0):
        with limit.ticket():
            with pytest.raises(QueryBusy):
                with limit.ticket():
                    pass
            with pytest.raises(QueryBusy):
                with limit.execute(deadline=0):
                    pass
    assert limit.stats() == {"tickets": 0, "executing": 0}


def test_query_limit_rejects_bad_environment(monkeypatch):
    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "lots")
    with pytest.raises(ValueError, match="REEF_MAX_CONCURRENT_QUERIES"):
        QueryLimit.from_env()
    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "0")
    with pytest.raises(ValueError):
        QueryLimit.from_env()


def test_global_query_cap_across_namespaces_keeps_writes_and_health(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "2")
    monkeypatch.setenv("REEF_MAX_QUEUED_QUERIES", "1")
    with make_client(tmp_path) as client:
        names = [f"ns{i}" for i in range(5)]
        for name in names:
            write(client, name, [{"id": 1, "vector": [1, 1]}])
        release, entered = block_searches(monkeypatch)
        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            futures = [
                pool.submit(client.post, f"/v2/namespaces/{name}/query", json=QUERY) for name in names
            ]
            try:
                assert entered.acquire(timeout=WAIT) and entered.acquire(timeout=WAIT)
                # Each namespace is far below its own 16-slot budget; only the global cap applies.
                busy = [f.result(WAIT) for f in futures if f.done() or _wait(f)]
                assert sorted(r.status_code for r in busy) == [429, 429, 429]
                assert busy[0].json()["status"] == "error"
                assert not entered.acquire(timeout=0.05)
                write(client, "writer", [{"id": 2, "vector": [2, 2]}])
                assert client.get("/healthz").status_code == 200
            finally:
                release.set()
            statuses = sorted(f.result(WAIT).status_code for f in futures)
        assert statuses == [200, 200, 429, 429, 429]
        assert client.app.state.query_limit.stats() == {"tickets": 0, "executing": 0}


def _wait(future, timeout=1.5):
    """Return True if the future finishes within the timeout (the admission deadline is 0.8 s)."""
    try:
        future.result(timeout)
    except TimeoutError:
        return False
    return True


def test_healthz_answers_when_request_thread_pool_is_exhausted(tmp_path, monkeypatch):
    with make_client(tmp_path) as client:
        write(client, "busy", [{"id": 1, "vector": [1, 1]}])
        release, entered = block_searches(monkeypatch)

        def shrink_pool():
            anyio.to_thread.current_default_thread_limiter().total_tokens = 1

        client.portal.call(shrink_pool)
        with ThreadPoolExecutor(max_workers=2) as pool:
            query = pool.submit(client.post, "/v2/namespaces/busy/query", json=QUERY)
            try:
                assert entered.acquire(timeout=WAIT)
                health = pool.submit(client.get, "/healthz")
                response = health.result(WAIT)
                assert response.status_code == 200 and response.json()["status"] == "ok"
            finally:
                release.set()
            assert query.result(WAIT).status_code == 200


def test_healthz_reports_write_lock_and_caches(tmp_path):
    with make_client(tmp_path) as client:
        probe = client.app.state.health_probe
        now = [0.0]
        probe.clock = lambda: now[0]
        probe._checked = None
        assert client.get("/healthz").json() == {"status": "ok", "writable": True}
        holder = sqlite3.connect(tmp_path / "test.db")
        try:
            holder.execute("BEGIN IMMEDIATE")
            # Cached for one second: still reports the previous result.
            assert client.get("/healthz").json()["writable"] is True
            now[0] += 2
            assert client.get("/healthz").json() == {"status": "ok", "writable": False}
        finally:
            holder.rollback()
            holder.close()
        now[0] += 2
        assert client.get("/healthz").json()["writable"] is True


def test_pinned_namespace_burst_is_bounded_and_gets_429(tmp_path, monkeypatch):
    from reef import readers

    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "2")
    monkeypatch.setenv("REEF_MAX_QUEUED_QUERIES", "2")
    with make_client(tmp_path) as client:
        write(client, "pinned", [{"id": 1, "vector": [1, 1]}])
        assert client.patch(
            "/v1/namespaces/pinned/metadata", json={"pinning": {"replicas": 1}}
        ).is_success
        assert client.post("/v2/namespaces/pinned/query", json=QUERY).status_code == 200
        release = threading.Event()
        entered = threading.Semaphore(0)
        original = readers.search

        def blocked(*args, **kwargs):
            entered.release()
            assert release.wait(WAIT)
            return original(*args, **kwargs)

        monkeypatch.setattr(readers, "search", blocked)
        burst = 10
        with ThreadPoolExecutor(max_workers=burst) as pool:
            futures = [
                pool.submit(client.post, "/v2/namespaces/pinned/query", json=QUERY)
                for _ in range(burst)
            ]
            try:
                assert entered.acquire(timeout=WAIT)
                rejected = [f for f in futures if _wait(f, 0.1)]
                # Tickets are bounded: everything beyond executing + waiting is rejected at once.
                assert len(rejected) >= burst - 4
                assert all(f.result().status_code == 429 for f in rejected)
                write(client, "other", [{"id": 2, "vector": [2, 2]}])
                assert client.get("/healthz").status_code == 200
            finally:
                release.set()
            statuses = [f.result(WAIT).status_code for f in futures]
        assert statuses.count(200) >= 1 and set(statuses) <= {200, 429}
        assert client.app.state.query_limit.stats() == {"tickets": 0, "executing": 0}
