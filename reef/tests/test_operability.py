"""Operability: background startup work, metrics and access log, disk space, shutdown, container."""

import sqlite3
import threading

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


def metric(text, name):
    """Value of an unlabeled sample in Prometheus text, or None."""
    for line in text.splitlines():
        if line.startswith(name + " "):
            return float(line.split()[1])
    return None


def test_metrics_report_requests_queries_storage_and_startup(tmp_path, monkeypatch):
    from reef import metrics

    monkeypatch.setattr(metrics, "REGISTRY", metrics.Registry())
    with TestClient(api.create_app(tmp_path / "m.db", KEY), headers=HEADERS) as client:
        assert client.app.state.startup.wait(WAIT)
        client.post("/v2/namespaces/tenant-zeta", json={"upsert_rows": [{"id": 1, "tag": "a"}]})
        query = {"rank_by": ["id", "asc"], "top_k": 1}
        client.post("/v2/namespaces/tenant-zeta/query", json=query)
        response = client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain; version=0.0.4")
    text = response.text
    route = 'route="/v2/namespaces/{name}/query"'
    assert f'reef_http_requests_total{{method="POST",{route},status="2xx"}} 1' in text
    assert f'reef_http_request_duration_seconds_bucket{{{route},le="+Inf"}} 1' in text
    assert f"reef_http_request_duration_seconds_count{{{route}}} 1" in text
    assert metric(text, "reef_queries_admitted_total") == 1
    assert metric(text, "reef_queries_rejected_total") == 0
    assert metric(text, "reef_queries_executing") == 0
    assert metric(text, "reef_startup_running") == 0
    assert metric(text, "reef_database_bytes") > 0
    assert metric(text, "reef_disk_free_bytes") > 0
    for name in ("reef_wal_bytes", "reef_freelist_bytes", "reef_queries_waiting"):
        assert metric(text, name) is not None
    assert "tenant-zeta" not in text  # Labels hold route templates only.


def test_metrics_count_rejected_queries(tmp_path, monkeypatch):
    from reef import metrics
    from reef.admission import QueryLimit

    monkeypatch.setattr(metrics, "REGISTRY", metrics.Registry())
    monkeypatch.setattr(QueryLimit, "from_env", classmethod(lambda cls: cls(1, 0)))
    with TestClient(api.create_app(tmp_path / "m.db", KEY), headers=HEADERS) as client:
        client.post("/v2/namespaces/ns", json={"upsert_rows": [{"id": 1}]})
        limit = client.app.state.query_limit
        with limit.ticket():  # The only place is taken, so the next query is rejected at once.
            busy = client.post("/v2/namespaces/ns/query", json={"rank_by": ["id", "asc"]})
        assert busy.status_code == 429
        assert metric(client.get("/metrics").text, "reef_queries_rejected_total") == 1


def test_metrics_require_admin_metrics_or_global_read(tmp_path, monkeypatch):
    grants = tmp_path / "grants.json"
    grants.write_text(
        '[{"key": "scoped-reader", "prefix": "team-", "permissions": ["read"]},'
        ' {"key": "global-reader", "prefix": "", "permissions": ["read"]},'
        ' {"key": "scraper", "prefix": "", "permissions": ["metrics"]},'
        ' {"key": "writer", "prefix": "", "permissions": ["write"]}]'
    )
    monkeypatch.setenv("REEF_ACCESS_FILE", str(grants))
    with TestClient(api.create_app(tmp_path / "m.db", KEY)) as client:
        codes = {
            key: client.get("/metrics", headers={"Authorization": f"Bearer {key}"}).status_code
            for key in (KEY, "scraper", "global-reader", "scoped-reader", "writer", "wrong")
        }
        scraper = {"Authorization": "Bearer scraper"}
        assert client.get("/v2/namespaces/x/metadata", headers=scraper).status_code == 403
    assert codes == {
        KEY: 200,
        "scraper": 200,
        "global-reader": 200,
        "scoped-reader": 403,
        "writer": 403,
        "wrong": 401,
    }


def test_access_log_has_route_status_duration_and_size_but_no_secrets(tmp_path, caplog):
    secret_value = "very-secret-document-text"
    with TestClient(api.create_app(tmp_path / "a.db", KEY), headers=HEADERS) as client:
        with caplog.at_level("INFO", logger="reef.access"):
            client.post("/v2/namespaces/logs", json={"upsert_rows": [{"id": 1, "s": secret_value}]})
            client.get("/v1/namespaces?prefix=private-prefix")
            client.get("/no/such/path/with-user-data")
    lines = [r.getMessage() for r in caplog.records if r.name == "reef.access"]
    assert len(lines) == 3
    method, path, status, duration, size = lines[0].split()
    assert (method, path, status) == ("POST", "/v2/namespaces/logs", "200")
    assert duration.endswith("ms") and float(duration[:-2]) >= 0 and int(size) > 0
    assert lines[1].startswith("GET /v1/namespaces 200 ")
    assert lines[2].startswith("GET <unmatched> 404 ")
    joined = "\n".join(lines)
    for leaked in (secret_value, "private-prefix", "with-user-data", KEY):
        assert leaked not in joined


async def _asgi_request(app, messages):
    """Drive an ASGI HTTP request whose receive returns `messages`, then waits forever."""
    import asyncio

    scope = {"type": "http", "method": "POST", "path": "/x", "headers": [(b"content-length", b"2")]}
    queue = list(messages)

    async def receive():
        if queue:
            return queue.pop(0)
        await asyncio.Event().wait()

    async def send(message):
        pass

    await app(scope, receive, send)


def test_access_log_records_a_client_disconnect(caplog):
    import asyncio

    from reef.metrics import AccessMiddleware

    async def slow_app(scope, receive, send):
        await receive()  # The body; then the client goes away while the app works.
        await asyncio.sleep(0.05)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    body = {"type": "http.request", "body": b"{}", "more_body": False}
    with caplog.at_level("INFO", logger="reef.access"):
        asyncio.run(_asgi_request(AccessMiddleware(slow_app), [body, {"type": "http.disconnect"}]))
    [line] = [r.getMessage() for r in caplog.records if r.name == "reef.access"]
    assert line.split()[2] == "disconnected" and line.endswith(" -")
