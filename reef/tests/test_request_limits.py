"""Request-path limits: global query cap, health probe, recall and startup."""

import sqlite3
import threading
import time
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
    """Make every v2 search block until the returned event is set, and count entries."""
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
                busy = [f.result() for f in _first_done(futures, 3)]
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


def _first_done(futures, count, timeout=WAIT):
    """Wait until ``count`` futures are done and return those that are."""
    deadline = time.monotonic() + timeout
    while sum(f.done() for f in futures) < count and time.monotonic() < deadline:
        time.sleep(0.02)
    return [f for f in futures if f.done()]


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


def test_query_workers_leave_room_for_writes_and_overflow(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "1")
    monkeypatch.setenv("REEF_MAX_QUEUED_QUERIES", "0")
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
                assert (
                    pool.submit(client.post, "/v2/namespaces/busy/query", json=QUERY)
                    .result(timeout=1)
                    .status_code
                    == 429
                )
                pool.submit(write, client, "writer", [{"id": 2, "vector": [2, 2]}]).result(timeout=1)
            finally:
                release.set()
            assert query.result(WAIT).status_code == 200
        assert client.app.state.query_limit.stats() == {"tickets": 0, "executing": 0}


def test_healthz_reports_write_lock_and_caches(tmp_path):
    with make_client(tmp_path) as client:
        probe = client.app.state.health_probe
        now = [0.0]
        probe.clock = lambda: now[0]
        probe._checked = None

        def writable():
            response = client.get("/healthz")
            assert response.status_code == 200 and response.json() == {"status": "ok"}
            return response.headers["x-reef-writable"]

        assert writable() == "true"
        holder = sqlite3.connect(tmp_path / "test.db")
        try:
            holder.execute("BEGIN IMMEDIATE")
            assert writable() == "true"
            now[0] += 2
            assert writable() == "false"
        finally:
            holder.rollback()
            holder.close()
        now[0] += 2
        assert writable() == "true"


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
                pool.submit(client.post, "/v2/namespaces/pinned/query", json=QUERY) for _ in range(burst)
            ]
            try:
                assert entered.acquire(timeout=WAIT)
                rejected = [f for f in futures if _wait(f, 0.1)]
                assert len(rejected) >= burst - 4
                assert all(f.result().status_code == 429 for f in rejected)
                write(client, "other", [{"id": 2, "vector": [2, 2]}])
                assert client.get("/healthz").status_code == 200
            finally:
                release.set()
            statuses = [f.result(WAIT).status_code for f in futures]
        assert statuses.count(200) >= 1 and set(statuses) <= {200, 429}
        assert client.app.state.query_limit.stats() == {"tickets": 0, "executing": 0}


def test_legacy_full_namespace_reads_share_the_global_query_cap(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "1")
    monkeypatch.setenv("REEF_MAX_QUEUED_QUERIES", "0")
    with make_client(tmp_path) as client:
        write(client, "big", [{"id": i, "vector": [i, 1]} for i in range(3)])
        head = client.head("/v1/namespaces/big")
        assert head.status_code == 200
        assert head.headers["x-turbopuffer-approx-num-vectors"] == "3"
        assert head.headers["x-turbopuffer-dimensions"] == "2"
        release, entered = block_searches(monkeypatch)
        with ThreadPoolExecutor(max_workers=1) as pool:
            query = pool.submit(client.post, "/v2/namespaces/big/query", json=QUERY)
            try:
                assert entered.acquire(timeout=WAIT)
                assert client.get("/v1/namespaces/big").status_code == 429
                assert client.head("/v1/namespaces/big").status_code == 429
                assert client.get("/v1/namespaces/big/hint_cache_warm").status_code == 202
                assert client.post("/v1/namespaces/big/query", json={"top_k": 1}).status_code == 429
            finally:
                release.set()
            assert query.result(WAIT).status_code == 200
        assert client.get("/v1/namespaces/big").json()["ids"] == [0, 1, 2]
        assert client.get("/v1/namespaces/big/hint_cache_warm").status_code == 202


RECALL = "/v1/namespaces/r/_debug/recall"
ASYNC = {"Prefer": "respond-async"}


def operation_count(path):
    """Count stored async operations in the database."""
    with sqlite3.connect(path) as db:
        return db.execute("SELECT count(*) FROM operations").fetchone()[0]


def test_recall_rejects_unknown_and_oversized_requests_before_storing(tmp_path, monkeypatch):
    with make_client(tmp_path) as client:
        write(client, "r", [{"id": i, "vector": [i, 1]} for i in range(4)])
        bad = [
            {"num": 1, "junk": "x" * 1000},
            {"num": 100, "top_k": 3000},
            {"num": 1, "top_k": 10_001},
            {"num": 1, "top_k": "10"},
        ]
        for body in bad:
            for headers in ({}, ASYNC):
                response = client.post(RECALL, json=body, headers=headers)
                assert response.status_code == 400, (body, headers)
                assert response.json()["status"] == "error"
        assert operation_count(tmp_path / "test.db") == 0
        ok = client.post(RECALL, json={"num": 2, "top_k": 2})
        assert ok.status_code == 200 and ok.json()["avg_recall"] == 1.0
        monkeypatch.setenv("REEF_RECALL_MAX_ROWS", "3")
        assert client.post(RECALL, json={"num": 2, "top_k": 2}).status_code == 400


def test_recall_result_size_is_bounded_for_sync_and_async(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_RECALL_MAX_RESULT_BYTES", "300")
    with make_client(tmp_path) as client:
        write(client, "r", [{"id": i, "vector": [i, 1]} for i in range(4)])
        body = {"num": 4, "top_k": 4, "include_ground_truth": True}
        assert client.post(RECALL, json=body).status_code == 400
        pending = client.post(RECALL, json=body, headers=ASYNC)
        assert pending.status_code == 202
        result = client.get(pending.headers["location"]).json()["result"]
        assert result["error"]["status_code"] == 400
        assert "exceeds 300 bytes" in result["error"]["detail"]["error"]


def test_pending_recalls_per_namespace_are_capped(tmp_path, monkeypatch):
    from reef import operations
    from reef.store import Store

    monkeypatch.setenv("REEF_MAX_PENDING_RECALLS", "1")
    store = Store(tmp_path / "x.db")
    store.submit(
        "r", {"upsert_rows": [{"id": 1, "vector": [1, 0]}], "distance_metric": "cosine_distance"}
    )
    operations.schedule_recall(store, "r", {"num": 1})
    with pytest.raises(QueryBusy):
        operations.schedule_recall(store, "r", {"num": 1})
    with pytest.raises(ValueError):
        operations.schedule_recall(store, "r", {"num": 1, "unknown": True})


def test_failing_pending_operation_does_not_stop_startup(tmp_path, monkeypatch, caplog):
    """An operation that a full disk holds up stays pending, and finishes once there is space."""
    from reef import operations
    from reef.store import Store

    path = tmp_path / "test.db"
    store = Store(path)
    store.submit(
        "src", {"upsert_rows": [{"id": 1, "vector": [1, 0]}], "distance_metric": "cosine_distance"}
    )
    copy = operations.enqueue(store, "dst", {"copy_from_namespace": "src"})
    recall_token = operations.schedule_recall(store, "src", {"num": 1})

    def full_disk(self, db, name, body):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(operations, "FIRST_RETRY_SECONDS", 0.05)
    monkeypatch.setattr(operations, "MAX_RETRY_SECONDS", 0.05)
    working = Store.write
    monkeypatch.setattr(Store, "write", full_disk)
    with caplog.at_level("ERROR", logger="reef"):
        app = api.create_app(path, KEY)
        app.state.startup.start()
        assert app.state.startup.wait(30)
    assert any(copy in record.getMessage() for record in caplog.records)
    with TestClient(app, headers=HEADERS) as client:
        assert client.get("/healthz").status_code == 200
        held_up = client.get(f"/v1/namespaces/dst/operations/{copy}").json()
        assert held_up["status"] == "running"
        done = client.get(f"/v1/namespaces/src/operations/{recall_token}").json()
        assert done["result"]["success"]["avg_recall"] == 1.0
        monkeypatch.setattr(Store, "write", working)
        deadline = time.monotonic() + 30
        while held_up["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.05)
            held_up = client.get(f"/v1/namespaces/dst/operations/{copy}").json()
        assert held_up["status"] == "finished"
        assert "success" in held_up["result"]
        assert client.get("/v2/namespaces/dst/metadata").json()["approx_row_count"] == 1
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM pending").fetchone()[0] == 0


def test_query_route_rejects_amplified_gzip_bodies_before_parsing(tmp_path, monkeypatch):
    import gzip

    parsed = []
    original = api.json.loads

    def counting_loads(data, *args, **kwargs):
        parsed.append(len(data))
        return original(data, *args, **kwargs)

    with make_client(tmp_path) as client:
        write(client, "g", [{"id": 1, "vector": [1, 1]}])
        monkeypatch.setattr(api.json, "loads", counting_loads)
        gz = {"Content-Encoding": "gzip"}
        nested = b'{"filters":[' + b"[]," * 200_000 + b"[]]}"
        response = client.post("/v2/namespaces/g/query", content=gzip.compress(nested), headers=gz)
        assert response.status_code == 400 and "arrays and objects" in response.json()["error"]
        huge = b'{"top_k":1,"rank_by":["id","asc"],"pad":"' + b"a" * (5 * 1024**2) + b'"}'
        response = client.post("/v2/namespaces/g/query", content=gzip.compress(huge), headers=gz)
        assert response.status_code == 400 and "exceeds" in response.json()["error"]
        response = client.post(RECALL.replace("/r/", "/g/"), content=gzip.compress(nested), headers=gz)
        assert response.status_code == 400
        assert not [size for size in parsed if size > 100_000], "amplified body reached json.loads"
        monkeypatch.setenv("REEF_MAX_QUERY_BODY_BYTES", "64")
        assert client.post("/v2/namespaces/g/query", json=QUERY | {"x": "y" * 100}).status_code == 400
        monkeypatch.delenv("REEF_MAX_QUERY_BODY_BYTES")
        assert client.post("/v2/namespaces/g/query", json=QUERY).status_code == 200
        assert api.body_limits(api.V2) == (api.DEFAULT_MAX_WRITE_BODY, None)
        many = b'{"upsert_rows":[' + b'{"id":1},' * 150_000 + b'{"id":2}]}'
        assert (
            len(api.parse_body(many, "identity", api.DEFAULT_MAX_WRITE_BODY)["upsert_rows"]) == 150_001
        )


def test_legacy_sdk_recall_uses_get_with_query_parameters(tmp_path):
    with make_client(tmp_path) as client:
        write(client, "r", [{"id": i, "vector": [i, 1]} for i in range(4)])
        response = client.get(RECALL, params={"num": 2, "top_k": 2})
        assert response.status_code == 200, response.text
        assert response.json()["avg_recall"] == 1.0
        assert client.get(RECALL, params={"num": "two"}).status_code == 400
        assert client.get(RECALL, params={"num": 1000}).status_code == 400
        assert client.get(RECALL).status_code == 200


def test_storage_errors_are_logged_with_route_and_namespace(tmp_path, monkeypatch, caplog):
    from reef.store import Store

    def locked(self, name, body):
        raise sqlite3.OperationalError("database is locked")

    with make_client(tmp_path) as client:
        monkeypatch.setattr(Store, "submit", locked)
        with caplog.at_level("ERROR", logger="reef"):
            response = client.post("/v2/namespaces/locktest", json={"upsert_rows": [{"id": 1}]})
        assert response.status_code == 503
    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "POST /v2/namespaces/{name}" in m and "namespace=locktest" in m and "database is locked" in m
        for m in messages
    ), messages
    assert not any(KEY in m or "upsert_rows" in m for m in messages)
