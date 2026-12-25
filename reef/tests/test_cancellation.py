"""Queries stop when their client leaves or their deadline passes, inside a long SQLite statement too."""

import asyncio
import json
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from conftest import API_KEY

from reef import api, deadline
from reef.deadline import QueryCancelled, QueryTimeout
from reef.layout import Codec

WAIT = 5
ROWS = 3000
QUERY = "/v2/namespaces/ns/query"
# Matches nothing and no index can answer it, so the query reads every document.
SCAN = {"aggregate_by": {"n": ["Count"]}, "filters": ["text", "Glob", "*absent*"]}
FIRST = {"rank_by": ["id", "asc"], "top_k": 1}
# One statement that keeps SQLite busy for far more than two seconds and returns one row.
LONG_STATEMENT = """WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 200000000)
    SELECT count(*) FROM n"""


def seed(client, name="ns", rows=ROWS):
    """Write documents whose text only a scan can search."""
    body = {
        "upsert_rows": [{"id": i, "text": f"message {i}"} for i in range(rows)],
        "schema": {"text": {"type": "string", "filterable": False, "glob": True}},
    }
    assert client.post(f"/v2/namespaces/{name}", json=body).status_code == 200


def eventually(predicate, seconds=WAIT):
    """Seconds until `predicate()` held; fails when it never does."""
    started = time.monotonic()
    while not predicate():
        assert time.monotonic() - started < seconds, "condition was not reached"
        time.sleep(0.001)
    return time.monotonic() - started


class Leaver:
    """One request sent straight to the app, whose client disconnects when leave() is called."""

    def __init__(self, client, path, body, method="POST"):
        self._portal = client.portal
        self._left = asyncio.Event()
        self._told = threading.Event()
        self.sent = []
        content = b"" if body is None else json.dumps(body).encode()
        headers = {
            "authorization": f"Bearer {API_KEY}",
            "content-type": "application/json",
            "content-length": str(len(content)),
        }
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": b"",
            "root_path": "",
            "headers": [(name.encode(), value.encode()) for name, value in headers.items()],
            "client": ("test", 1),
            "server": ("test", 80),
        }
        messages = [{"type": "http.request", "body": content}]

        async def receive():
            if messages:
                return messages.pop(0)
            await self._left.wait()
            self._told.set()
            return {"type": "http.disconnect"}

        async def send(message):
            self.sent.append(message)

        self.done = self._portal.start_task_soon(client.app, scope, receive, send)

    def leave(self):
        """Close the client's connection; return once the app has seen it."""
        self._portal.call(self._left.set)
        assert self._told.wait(WAIT)
        self._portal.call(asyncio.sleep, 0)


@pytest.fixture
def documents_read(monkeypatch):
    """A list that grows by one per document read; each read takes a millisecond."""
    read = []
    original = Codec.open

    def slow(self, key, data):
        read.append(key)
        time.sleep(0.001)
        return original(self, key, data)

    monkeypatch.setattr(Codec, "open", slow)
    return read


@pytest.fixture
def long_statement(monkeypatch):
    """Make every query run LONG_STATEMENT; returns the event set when it starts."""
    started = threading.Event()

    def search(source, body, schema, metric):
        started.set()
        return {"rows": [list(source.db.execute(LONG_STATEMENT).fetchone())]}, {}

    monkeypatch.setattr(api, "run_search", search)
    return started


@pytest.fixture
def db():
    with closing(sqlite3.connect(":memory:")) as connection:
        yield connection


def slots_free(client):
    return client.app.state.query_limit.stats() == {"tickets": 0, "executing": 0}


@pytest.mark.parametrize("indexed", ["1", "0"])
def test_a_scan_stops_when_its_client_leaves(client, documents_read, monkeypatch, indexed):
    seed(client)
    monkeypatch.setenv("REEF_INDEX", indexed)
    documents_read.clear()
    request = Leaver(client, QUERY, SCAN)
    eventually(lambda: len(documents_read) > 20)
    request.leave()
    assert eventually(lambda: slots_free(client)) < 0.5
    stopped_at = len(documents_read)
    assert stopped_at < ROWS / 2
    request.done.result(WAIT)
    time.sleep(0.05)
    assert len(documents_read) == stopped_at


def test_a_legacy_export_stops_when_its_client_leaves(client, documents_read):
    seed(client)
    documents_read.clear()
    request = Leaver(client, "/v1/namespaces/ns", None, method="GET")
    eventually(lambda: len(documents_read) > 20)
    request.leave()
    eventually(lambda: slots_free(client))
    assert len(documents_read) < ROWS / 2
    request.done.result(WAIT)


def test_a_request_abandoned_before_it_gets_a_slot_does_no_work(client, monkeypatch):
    seed(client, rows=1)
    release = threading.Event()
    entered = []
    original = api.run_search

    def blocked(source, body, schema, metric):
        entered.append(body["top_k"])
        assert release.wait(WAIT)
        return original(source, body, schema, metric)

    monkeypatch.setattr(api, "run_search", blocked)
    monkeypatch.setattr(client.app.state.query_limit, "executing", 1)
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(client.post, QUERY, json=FIRST)
        try:
            eventually(lambda: entered == [1])
            waiting = Leaver(client, QUERY, FIRST | {"top_k": 2})
            eventually(lambda: client.app.state.query_limit.stats()["tickets"] == 2)
            waiting.leave()
        finally:
            release.set()
        assert running.result(WAIT).status_code == 200
    waiting.done.result(WAIT)
    assert entered == [1]
    assert slots_free(client)


def test_a_write_finishes_when_its_client_leaves(client, monkeypatch):
    seed(client, rows=1)
    entered, release = threading.Event(), threading.Event()
    original = Codec.seal

    def blocked(self, key, data):
        entered.set()
        assert release.wait(WAIT)
        return original(self, key, data)

    monkeypatch.setattr(Codec, "seal", blocked)
    rows = [{"id": i, "text": "late"} for i in range(1, 100)]
    request = Leaver(client, "/v2/namespaces/ns", {"upsert_rows": rows})
    assert entered.wait(WAIT)
    request.leave()
    release.set()
    request.done.result(WAIT)
    counted = client.post(QUERY, json={"aggregate_by": {"n": ["Count"]}})
    assert counted.json()["aggregations"] == {"n": 100}


def test_a_long_statement_stops_when_its_client_leaves(client, long_statement):
    seed(client, rows=1)
    request = Leaver(client, QUERY, FIRST)
    assert long_statement.wait(WAIT)
    time.sleep(0.05)
    assert not slots_free(client)
    request.leave()
    assert eventually(lambda: slots_free(client)) < 0.5
    request.done.result(WAIT)
    assert request.sent[0]["status"] == 499


@pytest.mark.parametrize("path", [QUERY, "/v1/namespaces/ns/_debug/recall"])
def test_a_long_statement_ends_at_the_deadline(client, long_statement, monkeypatch, path):
    seed(client, rows=1)
    monkeypatch.setattr(
        api.recall, "evaluate", lambda store, db, *args: db.execute(LONG_STATEMENT).fetchone()
    )
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0.2")
    started = time.monotonic()
    response = client.post(path, json=FIRST if path == QUERY else {})
    assert time.monotonic() - started < 1
    assert response.status_code == 503, response.text
    assert "REEF_QUERY_TIMEOUT_SECONDS" in response.json()["error"]
    assert response.headers["x-should-retry"] == "false"


def test_an_error_of_sqlite_is_not_reported_as_a_timeout(client, monkeypatch):
    seed(client, rows=1)
    monkeypatch.setattr(api, "run_search", lambda source, *args: source.db.execute("SELECT * FROM gone"))
    response = client.post(QUERY, json=FIRST)
    assert response.status_code == 503
    assert response.json()["error"] == "Storage unavailable"
    assert "x-should-retry" not in response.headers


def vtable_error():
    """What SQLite may raise for an interrupt while it sets up json_each."""
    error = sqlite3.OperationalError("vtable constructor failed: json_each")
    error.sqlite_errorcode = sqlite3.SQLITE_ERROR
    return error


@pytest.mark.parametrize("late", [True, False])
def test_any_error_of_a_statement_after_the_deadline_is_a_timeout(client, monkeypatch, late):
    seed(client, rows=1)

    def search(*args):
        if late:
            time.sleep(0.1)
        raise vtable_error()

    monkeypatch.setattr(api, "run_search", search)
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0.05" if late else "30")
    response = client.post(QUERY, json=FIRST)
    assert response.status_code == 503
    if late:
        assert "REEF_QUERY_TIMEOUT_SECONDS" in response.json()["error"]
        assert response.headers["x-should-retry"] == "false"
    else:
        assert response.json()["error"] == "Storage unavailable"
        assert "x-should-retry" not in response.headers


def test_any_error_after_an_interrupt_is_a_timeout_whatever_the_clock_says(db, monkeypatch):
    monkeypatch.setattr(deadline, "monotonic", lambda: 0.0)  # Never reaches the deadline.
    with (
        pytest.raises(QueryTimeout),
        deadline.query_deadline(0.02),
        deadline.interruptible(),
        deadline.watch(db),
    ):
        try:
            db.execute(LONG_STATEMENT).fetchone()
        except sqlite3.OperationalError:
            raise vtable_error() from None
    assert not deadline._watchdog._interrupted


def test_requests_sharing_a_pinned_load_survive_the_client_that_started_it(
    client, documents_read, monkeypatch
):
    monkeypatch.setenv("REEF_INDEX", "0")  # With an index there is no load to share.
    seed(client, rows=300)
    pin = client.patch("/v1/namespaces/ns/metadata", json={"pinning": {"replicas": 1}})
    assert pin.status_code == 200
    documents_read.clear()
    loading = Leaver(client, QUERY, SCAN)
    eventually(lambda: len(documents_read) > 5)
    with ThreadPoolExecutor(max_workers=1) as pool:
        sharing = pool.submit(client.post, QUERY, json=SCAN)
        eventually(lambda: client.app.state.query_limit.stats()["executing"] == 2)
        time.sleep(0.05)
        loading.leave()
        response = sharing.result(WAIT)
    assert response.status_code == 200, response.text
    assert response.json()["aggregations"] == {"n": 0}
    loading.done.result(WAIT)


def test_an_interrupted_query_ends_its_read_transaction(tmp_path):
    """Its open cursors would keep the snapshot, and with it the write-ahead log, alive."""
    path = tmp_path / "test.db"
    with closing(sqlite3.connect(path)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("CREATE TABLE t(x)")
        writer.executemany("INSERT INTO t VALUES(?)", [(i,) for i in range(1000)])
        writer.commit()

        def query(db):
            cursor = db.execute("SELECT x FROM t")
            next(cursor)
            db.execute(LONG_STATEMENT).fetchone()

        with (
            pytest.raises(QueryTimeout) as stopped,
            deadline.query_deadline(0.05),
            deadline.interruptible(),
            closing(sqlite3.connect(path)) as db,
            db,
        ):
            db.execute("BEGIN")
            with deadline.watch(db):
                query(db)
        assert stopped.value is not None  # The exception, and so its traceback, is still alive.
        writer.execute("INSERT INTO t VALUES(0)")
        writer.commit()
        writer.execute("PRAGMA busy_timeout=0")
        assert writer.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0


def test_a_statement_that_starts_after_the_deadline_is_interrupted_too(db):
    """sqlite3_interrupt() has no effect between statements, so one interrupt is not enough."""
    started = time.monotonic()
    with (
        pytest.raises(QueryTimeout),
        deadline.query_deadline(0.02),
        deadline.interruptible(),
        deadline.watch(db),
    ):
        time.sleep(0.1)
        db.execute(LONG_STATEMENT).fetchone()
    assert time.monotonic() - started < 1


def test_an_interrupted_statement_is_a_timeout_whatever_the_clock_says_later(db, monkeypatch):
    monkeypatch.setattr(deadline, "monotonic", lambda: 0.0)  # Never reaches the deadline.
    with (
        pytest.raises(QueryTimeout),
        deadline.query_deadline(0.02),
        deadline.interruptible(),
        deadline.watch(db),
    ):
        db.execute(LONG_STATEMENT).fetchone()


def test_without_a_deadline_a_query_still_stops_for_its_client(db, monkeypatch):
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "0")
    event = threading.Event()
    token = deadline.client_event.set(event)
    try:
        assert not deadline.active()  # Writes run like this.
        with deadline.until_client_leaves(), deadline.query_deadline():
            assert deadline.active()
            threading.Timer(0.05, deadline.client_left, [event]).start()
            with pytest.raises(QueryCancelled), deadline.interruptible(), deadline.watch(db):
                db.execute(LONG_STATEMENT).fetchone()
            with pytest.raises(QueryCancelled):
                list(deadline.checked(range(3)))
            event.clear()
    finally:
        deadline.client_event.reset(token)


def test_an_interrupt_never_reaches_the_next_query(db):
    count = 100_000
    statement = LONG_STATEMENT.replace("200000000", str(count))
    outcomes = set()
    for step in range(60):
        try:
            with (
                deadline.query_deadline(0.0005 * step),
                deadline.interruptible(),
                deadline.watch(db),
            ):
                assert db.execute(statement).fetchone() == (count,)
            outcomes.add("answered")
        except QueryTimeout:
            outcomes.add("stopped")
        assert db.execute("SELECT count(*) FROM (VALUES (1), (2))").fetchone() == (2,)
    assert "stopped" in outcomes
