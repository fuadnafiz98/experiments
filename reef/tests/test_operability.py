"""Operability: background startup work, metrics and access log, disk space, shutdown, container."""

import sqlite3
import threading

import pytest
from conftest import settle
from fastapi.testclient import TestClient

from reef import api, builder, index, worker
from reef.store import Store, WriteBusy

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


def test_a_stopped_backfill_goes_on_with_the_next_start(tmp_path, monkeypatch, caplog):
    """A stop takes effect between two steps of a build, and queries scan until it is complete."""
    path = tmp_path / "old.db"
    seed(path)
    advance, starts = builder._advance, []
    monkeypatch.setattr(builder, "FIRST_WORK_MS", 0)
    monkeypatch.setattr(builder, "MAX_WORK_MS", 0)
    app = api.create_app(path, KEY)
    startup = app.state.startup

    def advance_then_stop(db, info, build, until):
        starts.append(build.docs)
        if len(starts) == 3:
            startup._stop.set()
        return advance(db, info, build, until)

    monkeypatch.setattr(builder, "_advance", advance_then_stop)
    with caplog.at_level("INFO", logger="reef.index"), TestClient(app, headers=HEADERS) as client:
        assert startup.wait(WAIT)
        assert client.get("/v2/namespaces/ns/metadata").json()["index"]["status"] == "updating"
        scanned = client.post("/v2/namespaces/ns/query", json=TAG_QUERY).json()
        assert scanned["performance"]["exhaustive_search_count"] == DOCS
    assert starts == [0, 20, 40]
    assert any("ns is not complete" in record.getMessage() for record in caplog.records)
    with TestClient(app, headers=HEADERS) as client:
        assert startup.wait(WAIT)
        assert client.get("/v2/namespaces/ns/metadata").json()["index"] == {"status": "up-to-date"}
        indexed = client.post("/v2/namespaces/ns/query", json=TAG_QUERY).json()
        assert indexed["rows"] == scanned["rows"]
        text = client.get("/metrics").text
    assert starts[3] == 60 and starts[3:] == sorted(starts[3:])
    assert 'reef_worker_step_seconds_count{kind="build"}' in text


def test_a_build_waits_while_other_writers_keep_the_database(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    store = seed(path)
    advance, calls = builder._advance, []

    def busy_once(*args):
        calls.append(1)
        if len(calls) == 1:
            raise WriteBusy(1.0)
        return advance(*args)

    monkeypatch.setattr(builder, "_advance", busy_once)
    monkeypatch.setattr(index, "RETRY_SECONDS", 0)
    index.backfill(store, threading.Event())
    with store.transaction() as db:
        assert index.valid(db, store.info(db, "ns"))
    assert len(calls) > 1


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

    def slow_one(store, name, *args):
        seen.append(name)
        return backfill_one(store, name, *args)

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


def test_indexed_recall_deadline_counts_sync_and_background_timeouts(tmp_path, monkeypatch):
    from reef import deadline, metrics, recall

    monkeypatch.setattr(metrics, "REGISTRY", metrics.Registry())
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "1")
    now = [0.0]
    monkeypatch.setattr(deadline, "monotonic", lambda: now[0])
    original = recall._sidecar_sample

    def expire_during_sample(*args):
        vectors = original(*args)
        now[0] += 2
        return vectors

    monkeypatch.setattr(recall, "_sidecar_sample", expire_during_sample)
    with TestClient(api.create_app(tmp_path / "m.db", KEY), headers=HEADERS) as client:
        assert client.app.state.startup.wait(WAIT)
        response = client.post(
            "/v2/namespaces/ns",
            json={"upsert_rows": [{"id": 1, "vector": [1, 0]}], "distance_metric": "cosine_distance"},
        )
        assert response.status_code == 200, response.text
        route = "/v1/namespaces/ns/_debug/recall"
        assert client.post(route, json={"num": 1}).status_code == 503
        pending = client.post(route, json={"num": 1}, headers={"Prefer": "respond-async"})
        assert pending.status_code == 202
        operation = client.get(pending.headers["Location"]).json()
        assert operation["result"]["error"]["status_code"] == 503
        text = client.get("/metrics").text
        assert metric(text, "reef_queries_timed_out_total") == 2
        assert metric(text, "reef_queries_admitted_total") == 2
        assert metric(text, "reef_queries_executing") == 0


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


FULL_PAGES = 600


@pytest.fixture
def page_limited(monkeypatch):
    """Every Store connection may grow the database to FULL_PAGES pages (simulated full disk)."""
    connect = Store._connect

    def limited(self, write):
        db = connect(self, write)
        db.execute(f"PRAGMA max_page_count={FULL_PAGES}")
        return db

    monkeypatch.setattr(Store, "_connect", limited)


def fill(client):
    """Write batches round-robin into three namespaces until a write fails; return that response."""
    for batch in range(1000):
        rows = [{"id": batch * 50 + i, "s": "x" * 500} for i in range(50)]
        response = client.post(f"/v2/namespaces/fill{batch % 3}", json={"upsert_rows": rows})
        if response.status_code != 200:
            return response
    raise AssertionError("the page limit was never reached")


def pages(path):
    """(page_count, freelist_count) of a database."""
    with sqlite3.connect(path) as db:
        return tuple(db.execute(f"PRAGMA {p}").fetchone()[0] for p in ("page_count", "freelist_count"))


def test_full_database_returns_507_reports_unwritable_and_delete_frees_space(
    tmp_path, page_limited, caplog
):
    path = tmp_path / "full.db"
    with TestClient(api.create_app(path, KEY), headers=HEADERS) as client:
        with caplog.at_level("ERROR", logger="reef"):
            full = fill(client)
        assert full.status_code == 507 and "full" in full.json()["error"]
        assert any(
            str(path) in r.getMessage() and "bytes free" in r.getMessage() for r in caplog.records
        )
        health = client.get("/healthz")
        assert health.status_code == 200 and health.headers["x-reef-writable"] == "false"
        assert int(health.headers["x-reef-disk-free-bytes"]) > 0
        assert "reef_storage_full_total" in client.get("/metrics").text
        before = pages(path)[0]
        assert client.delete("/v2/namespaces/fill0").status_code == 200
        count, free = pages(path)
        assert free == 0 and count < before  # Incremental vacuum returned the deleted pages.
        assert (
            client.post("/v2/namespaces/fill1", json={"upsert_rows": [{"id": 10**6}]}).status_code == 200
        )
        assert client.get("/healthz").headers["x-reef-writable"] == "true"


@pytest.fixture
def small_volume(tmp_path):
    """An empty 24 MB file system on a loop device; skips where the tests may not mount one."""
    import os
    import subprocess

    image, volume = tmp_path / "volume.img", tmp_path / "volume"
    volume.mkdir()
    with open(image, "wb") as file:
        file.truncate(24 * 1024 * 1024)
    sudo = [] if os.geteuid() == 0 else ["sudo", "-n"]
    owner = f"root_owner={os.geteuid()}:{os.getegid()}"
    try:
        subprocess.run(["mkfs.ext4", "-q", "-m", "0", "-E", owner, image], check=True)
        subprocess.run([*sudo, "mount", "-o", "loop", image, volume], check=True)
    except (OSError, subprocess.CalledProcessError) as exc:
        pytest.skip(f"cannot mount a small volume: {exc}")
    yield volume
    # Lazily: the application keeps its lock file open until it is garbage collected.
    subprocess.run([*sudo, "umount", "-l", volume], check=True)


def test_a_full_volume_recovers_once_a_little_room_lets_a_delete_through(small_volume):
    """A delete appends to the write-ahead log before it frees anything, so it needs some room too."""
    path, ballast = small_volume / "full.db", small_volume / "ballast"
    ballast.write_bytes(bytes(8 * 1024 * 1024))
    with TestClient(api.create_app(path, KEY), headers=HEADERS) as client:
        full = fill(client)
        assert full.status_code == 507 and full.headers["x-should-retry"] == "false"
        kept = client.get("/v2/namespaces/fill1/metadata").json()["approx_row_count"]
        assert client.delete("/v2/namespaces/fill0").status_code == 507
        assert client.post("/v2/namespaces/fill1", json={"deletes": [50]}).status_code == 507
        # So the message must not advise what is refused here: deletes, or a vacuum.
        advice = full.json()["error"]
        assert "enlarge the volume" in advice and "vacuum" not in advice
        assert "deleting documents or namespaces needs free space too" in advice
        assert client.get("/healthz").headers["x-reef-writable"] == "false"
        ballast.unlink()
        assert client.delete("/v2/namespaces/fill0").status_code == 200
        settle(client)
        rows = {"upsert_rows": [{"id": 10**6 + i, "s": "x" * 500} for i in range(1000)]}
        assert client.post("/v2/namespaces/fill1", json=rows).status_code == 200
        assert client.get("/healthz").headers["x-reef-writable"] == "true"
        assert pages(path)[1] == 0
    with TestClient(api.create_app(path, KEY), headers=HEADERS) as client:
        assert client.app.state.startup.wait(WAIT)
        meta = client.get("/v2/namespaces/fill1/metadata").json()
        assert meta["approx_row_count"] == kept + 1000
        assert client.post("/v2/namespaces/fill2", json=rows).status_code == 200


def test_metrics_show_the_background_jobs(client):
    settle(client)
    client.app.state.startup.worker.submit("reclaim")
    settle(client)
    worker.next_size("reclaim", 1, 0.01, most=1)
    text = client.get("/metrics").text
    assert "\nreef_worker_jobs_waiting 0\n" in text
    assert "\nreef_worker_jobs_running 0\n" in text
    assert "# HELP reef_worker_step_seconds Time one step" in text


def test_dropping_an_index_returns_its_pages(tmp_path):
    path = tmp_path / "idx.db"
    with TestClient(api.create_app(path, KEY), headers=HEADERS) as client:
        rows = [{"id": i, "tag": f"value-{i}" * 20} for i in range(2000)]
        client.post("/v2/namespaces/ns", json={"upsert_rows": rows})
        before = pages(path)[0]
        assert client.delete("/v1/namespaces/ns/index").status_code == 200
        settle(client)  # The worker may have been quicker than the request's own reclaim.
        assert pages(path)[1] == 0 and pages(path)[0] < before


def test_new_databases_use_incremental_auto_vacuum_and_old_ones_keep_theirs(tmp_path):
    Store(tmp_path / "new.db")
    old = tmp_path / "old.db"
    with sqlite3.connect(old) as db:
        db.execute("CREATE TABLE legacy(x)")
    Store(old)
    modes = {}
    for name in ("new.db", "old.db"):
        with sqlite3.connect(tmp_path / name) as db:
            modes[name] = db.execute("PRAGMA auto_vacuum").fetchone()[0]
    assert modes == {"new.db": 2, "old.db": 0}


def hold_lock(path):
    """A subprocess holding `<path>.lock` like a running server; stop it with .kill()."""
    import subprocess
    import sys

    code = (
        "import fcntl, sys, time\n"
        "handle = open(sys.argv[1] + '.lock', 'a+')\n"
        "fcntl.flock(handle, fcntl.LOCK_EX)\n"
        "print('locked', flush=True)\n"
        "time.sleep(60)\n"
    )
    process = subprocess.Popen(
        [sys.executable, "-c", code, str(path)], stdout=subprocess.PIPE, text=True
    )
    assert process.stdout.readline().strip() == "locked"
    return process


def test_vacuum_refuses_while_the_server_lock_is_held_then_compacts(tmp_path, capsys):
    from reef import maintenance

    path = tmp_path / "vac.db"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE legacy(x)")  # An older database without auto_vacuum.
    store = Store(path)
    store.submit("big", {"upsert_rows": [{"id": i, "s": "x" * 1000} for i in range(2000)]})
    store.submit("kept", {"upsert_rows": [{"id": i} for i in range(7)]})
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='big'")
    del store
    server = hold_lock(path)
    try:
        assert maintenance.main(["vacuum", "--db", str(path)]) == 1
        assert "stop the server" in capsys.readouterr().err
    finally:
        server.kill()
        server.wait()
    size = path.stat().st_size
    assert maintenance.main(["vacuum", "--db", str(path)]) == 0
    assert path.stat().st_size < size / 4
    assert maintenance.main(["stats", "--db", str(path)]) == 0
    out = capsys.readouterr().out
    assert "auto_vacuum: incremental" in out and "kept: 7 documents" in out
    assert "freelist_bytes: 0" in out
    assert len(Store(path).snapshot("kept")[1]) == 7


SERVER = """
import sys, time, pathlib
import uvicorn
from reef import store

marker = pathlib.Path(sys.argv[2])
write = store.Store.write

def slow_write(self, db, name, body, **kwargs):
    if name == "slow":
        marker.touch()  # The write holds the SQLite write lock now; the test sends SIGTERM.
        time.sleep(0.2)
    return write(self, db, name, body, **kwargs)

store.Store.write = slow_write
uvicorn.run("reef.api:create_app", factory=True, host="127.0.0.1", port=int(sys.argv[1]))
"""


def free_port():
    """A currently unused loopback TCP port."""
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def wait_for(condition, timeout=WAIT):
    """Poll `condition` every 50 ms until it is true; fail after `timeout` seconds."""
    import time

    deadline = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < deadline, "condition not met in time"
        time.sleep(0.05)


def test_sigterm_finishes_in_flight_writes_and_checkpoints_the_wal(tmp_path):
    import os
    import signal
    import subprocess
    import sys
    from concurrent.futures import ThreadPoolExecutor

    import httpx

    path, marker, port = tmp_path / "server.db", tmp_path / "writing", free_port()
    env = {**os.environ, "REEF_DB": str(path), "REEF_API_KEY": KEY}
    server = subprocess.Popen(
        [sys.executable, "-c", SERVER, str(port), str(marker)],
        env=env,
        cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"

    def ready():
        try:
            return httpx.get(f"{base}/healthz", timeout=1).status_code == 200
        except httpx.HTTPError:
            return False

    try:
        wait_for(ready)
        with httpx.Client(base_url=base, headers=HEADERS, timeout=WAIT) as client:
            rows = [{"id": i, "s": "x" * 100} for i in range(500)]
            assert client.post("/v2/namespaces/fast", json={"upsert_rows": rows}).status_code == 200
            with ThreadPoolExecutor(1) as pool:
                pending = pool.submit(client.post, "/v2/namespaces/slow", json={"upsert_rows": rows})
                wait_for(marker.exists)
                server.send_signal(signal.SIGTERM)
                assert pending.result().status_code == 200
        output, _ = server.communicate(timeout=WAIT)
    finally:
        server.kill()
    # uvicorn (0.29+) re-raises the captured SIGTERM after a complete graceful shutdown, so the
    # process ends by that signal; supervisors (Docker, systemd) treat this as a clean stop.
    assert server.returncode in (0, -signal.SIGTERM), output
    assert "Application shutdown complete" in output and "final WAL checkpoint" in output
    wal = tmp_path / "server.db-wal"
    assert not wal.exists() or wal.stat().st_size <= 64 * 1024
    restarted = Store(path)
    assert {n: len(restarted.snapshot(n)[1]) for n in ("fast", "slow")} == {"fast": 500, "slow": 500}


def test_malformed_reclaim_pages_fails_at_startup(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_RECLAIM_PAGES", "lots")
    with pytest.raises(ValueError, match="REEF_RECLAIM_PAGES"):
        api.create_app(tmp_path / "x.db", KEY)


def test_container_files_match_the_server():
    """The image runs as a non-root user that owns only /data, and compose passes new settings."""
    import pathlib

    root = pathlib.Path(__file__).resolve().parent.parent
    dockerfile = (root / "Dockerfile").read_text()
    assert "COPY --chown" not in dockerfile and "chown 10001:10001 /data" in dockerfile
    assert "USER 10001:10001" in dockerfile and "--no-access-log" in dockerfile
    compose = (root / "compose.yaml").read_text()
    assert "REEF_RECLAIM_PAGES:" in compose and "stop_grace_period" in compose
    # Off by default in the server; in the container one query shape could exceed mem_limit without it.
    assert 'REEF_QUERY_MEMORY_BYTES: "${REEF_QUERY_MEMORY_BYTES:-33554432}"' in compose
