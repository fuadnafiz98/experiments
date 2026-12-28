"""The cache warm hint, and the progress reported by namespace metadata and by a running copy."""

import json
import sqlite3
import threading
import time

import pytest
from conftest import API_KEY, open_store, write
from fastapi.testclient import TestClient

from reef import api, bodies, index, metrics, operations, vector_cache, warm
from reef.store import Store

WAIT = 10
HINT = "/v1/namespaces/{}/hint_cache_warm"
ACCEPTED = {"status": "ACCEPTED", "message": "cache warm hint accepted"}
DOCS = 60
BODY = {
    "distance_metric": "euclidean_squared",
    "schema": {"text": {"type": "string", "full_text_search": True}},
    "upsert_rows": [{"id": i, "vector": [i, 1], "text": f"word{i} reef", "n": i} for i in range(DOCS)],
}


def seeded(path, names=("ns",), body_format=bodies.BINARY_FORMAT):
    """Create a database with documents in every namespace, closed again."""
    store = open_store(path, body_format)
    for name in names:
        write(store, name, BODY)
    return path


def serve(path):
    return TestClient(api.create_app(path, API_KEY), headers={"Authorization": f"Bearer {API_KEY}"})


@pytest.fixture
def counted():
    """Return a function that counts the warm "runs" or "failures" during the test."""

    def total(what):
        return metrics.REGISTRY.counter(f"reef_warm_{what}_total")

    before = {what: total(what) for what in ("runs", "failures")}
    return lambda what: total(what) - before[what]


@pytest.fixture
def held(monkeypatch):
    """Make every warm run wait until `release` is set; `names` lists the runs, in their order."""

    class Held:
        names = []
        entered = threading.Semaphore(0)
        release = threading.Event()

    original = warm.Warmer._warm

    def wait_then_warm(self, name):
        Held.names.append(name)
        Held.entered.release()
        assert Held.release.wait(WAIT)
        original(self, name)

    monkeypatch.setattr(warm.Warmer, "_warm", wait_then_warm)
    yield Held
    Held.release.set()


def test_hint_answers_before_the_warm_run_ends(tmp_path, held):
    with serve(seeded(tmp_path / "a.db")) as client:
        response = client.get(HINT.format("ns"))
        assert (response.status_code, response.json()) == (202, ACCEPTED)
        assert held.entered.acquire(timeout=WAIT)
        assert not client.app.state.warmer.wait_idle(0)
        held.release.set()
        assert client.app.state.warmer.wait_idle(WAIT)


def test_a_hint_for_a_missing_namespace_is_404(tmp_path, counted):
    with serve(seeded(tmp_path / "a.db")) as client:
        assert client.get(HINT.format("none")).status_code == 404
        assert client.app.state.warmer.wait_idle(WAIT)
        assert counted("runs") == 0


def test_a_thousand_hints_cause_one_run(tmp_path, monkeypatch, counted):
    monkeypatch.setattr(warm, "REPEAT_SECONDS", 600.0)
    with serve(seeded(tmp_path / "a.db")) as client:
        for position in range(1000):
            assert client.get(HINT.format("ns")).status_code == 202
            if position == 10:
                assert client.app.state.warmer.wait_idle(WAIT)
        assert client.app.state.warmer.wait_idle(WAIT)
        shown = client.get("/metrics").text.splitlines()
    assert {"reef_warm_waiting 0", "# TYPE reef_warm_runs_total counter"} <= set(shown)
    assert counted("runs") == 1 and counted("failures") == 0


def test_a_later_hint_warms_again(tmp_path, monkeypatch, counted):
    monkeypatch.setattr(warm, "REPEAT_SECONDS", 0.0)
    warmer = warm.Warmer(Store(seeded(tmp_path / "a.db")))
    warmer.start()
    for _ in range(2):
        warmer.hint("ns")
        assert warmer.wait_idle(WAIT)
    warmer.stop(WAIT)
    assert counted("runs") == 2


def test_namespaces_are_warmed_in_the_order_of_their_hints(tmp_path, held):
    warmer = warm.Warmer(Store(seeded(tmp_path / "a.db", ("a", "b", "c"))))
    for name in ("c", "a", "c", "b", "a"):
        warmer.hint(name)
    held.release.set()
    warmer.start()
    assert warmer.wait_idle(WAIT)
    warmer.stop(WAIT)
    assert held.names == ["c", "a", "b"]


@pytest.mark.parametrize("body_format", bodies.FORMATS)
def test_a_run_loads_vectors_and_reads_index_pages_but_no_document(
    tmp_path, monkeypatch, counted, body_format
):
    """In format 2 the vectors are in the documents, so only the statement that loads them reads some."""
    store = Store(seeded(tmp_path / "a.db", body_format=body_format))
    statements = []
    transaction = store._connect

    def connect(write):
        db = transaction(write)
        db.set_trace_callback(statements.append)
        return db

    monkeypatch.setattr(store, "_connect", connect)
    assert vector_cache.used(store) == 0
    warmer = warm.Warmer(store)
    warmer.start()
    warmer.hint("ns")
    assert warmer.wait_idle(WAIT)
    warmer.stop(WAIT)
    assert counted("failures") == 0
    assert vector_cache.used(store) > 0
    for table in warm.TABLES:
        assert any(f"FROM {table} INDEXED BY" in statement for statement in statements)
    reading = [statement for statement in statements if "payloads" in statement]
    if body_format == bodies.JSON_FORMAT:
        assert reading == []
    else:
        assert reading and all(bodies.VECTOR in statement for statement in reading)
    with store.transaction() as db:
        for table in warm.TABLES:
            plan = db.execute("EXPLAIN QUERY PLAN " + warm.TOUCH.format(table=table), ("ns",)).fetchall()
            assert "USING PRIMARY KEY" in plan[0][3]


def test_a_namespace_without_an_index_is_left_alone(tmp_path, monkeypatch, counted):
    store = Store(seeded(tmp_path / "a.db"))
    with store.transaction(write=True) as db:
        index.drop(db, "ns")
    monkeypatch.setattr(warm, "IndexedSource", lambda *_: pytest.fail("nothing to warm"))
    warmer = warm.Warmer(store)
    warmer.start()
    warmer.hint("ns")
    assert warmer.wait_idle(WAIT)
    warmer.stop(WAIT)
    assert counted("failures") == 0


def test_failures_are_counted_and_the_next_namespace_is_warmed(tmp_path, monkeypatch, caplog, counted):
    path = seeded(tmp_path / "a.db", ("bad", "good", "gone"))
    original = warm.Warmer._warm
    done = []

    def fail_once(self, name):
        if name == "bad":
            raise sqlite3.OperationalError("disk I/O error")
        original(self, name)
        done.append(name)

    monkeypatch.setattr(warm.Warmer, "_warm", fail_once)
    store = Store(path)
    warmer = warm.Warmer(store)
    for name in ("bad", "gone", "good"):
        warmer.hint(name)
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='gone'")
    warmer.start()
    assert warmer.wait_idle(WAIT)
    warmer.stop(WAIT)
    assert done == ["good"]
    assert counted("failures") == 1
    assert "warming namespace bad failed" in caplog.text


def test_a_run_waits_for_waiting_queries_but_not_forever(tmp_path, monkeypatch):
    warmer = warm.Warmer(Store(seeded(tmp_path / "a.db")))
    monkeypatch.setattr(warm, "PATIENCE_SECONDS", 0.1)
    started = time.monotonic()
    warmer._make_way()
    assert time.monotonic() - started < 0.1
    with warmer.store.query_limit.ticket():
        started = time.monotonic()
        warmer._make_way()
        assert time.monotonic() - started >= 0.1


def test_stop_interrupts_a_long_statement_and_the_thread_can_start_again(tmp_path, monkeypatch, counted):
    entered = threading.Event()

    def endless(source, table):
        entered.set()
        source.db.execute(
            "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n) SELECT count(*) FROM n"
        ).fetchone()

    with monkeypatch.context() as patch:
        patch.setattr(warm, "_touch", endless)
        patch.setattr(warm, "REPEAT_SECONDS", 0.0)
        warmer = warm.Warmer(Store(seeded(tmp_path / "a.db")))
        warmer.start()
        warmer.hint("ns")
        assert entered.wait(WAIT)
        started = time.monotonic()
        warmer.stop(WAIT)
        assert time.monotonic() - started < WAIT / 2 and warmer._thread is None
    warmer.start()
    warmer.hint("ns")
    assert warmer.wait_idle(WAIT)
    warmer.stop(WAIT)
    assert counted("runs") == 2 and counted("failures") == 0


def test_a_thread_that_outlives_stop_does_not_prevent_a_new_start(tmp_path, held, counted):
    warmer = warm.Warmer(Store(seeded(tmp_path / "a.db", ("first", "second"))))
    warmer.start()
    abandoned = warmer._thread
    warmer.hint("first")
    assert held.entered.acquire(timeout=WAIT)
    warmer.stop(0.01)
    warmer.start()
    warmer.hint("second")
    assert held.entered.acquire(timeout=WAIT)
    held.release.set()
    assert warmer.wait_idle(WAIT)
    abandoned.join(WAIT)
    assert not abandoned.is_alive()
    warmer.stop(WAIT)
    assert held.names == ["first", "second"] and counted("failures") == 0


def test_metadata_counts_the_rows_that_are_not_indexed(tmp_path):
    with serve(seeded(tmp_path / "a.db")) as client:
        assert client.app.state.startup.wait(WAIT)
        for version in ("v1", "v2"):
            meta = client.get(f"/{version}/namespaces/ns/metadata").json()
            assert meta["index"] == {"status": "up-to-date"}
        assert client.delete("/v1/namespaces/ns/index").status_code == 200
        for version in ("v1", "v2"):
            shown = client.get(f"/{version}/namespaces/ns/metadata").json()["index"]
            assert shown["status"] == "updating" and shown["unindexed_rows"] == DOCS
            assert shown["unindexed_bytes"] > 0


@pytest.mark.parametrize("indexed", [True, False])
def test_a_running_copy_reports_its_percentage(tmp_path, monkeypatch, indexed):
    monkeypatch.setattr(operations, "PROGRESS_INTERVAL", 50)
    if not indexed:
        monkeypatch.setenv("REEF_INDEX", "0")
    with serve(tmp_path / "a.db") as client:
        assert client.post("/v2/namespaces/src", json=BODY).status_code == 200
        shown = []
        insert = Store.insert

        def observed(db, name, *args):
            insert(db, name, *args)
            shown.append(poll())

        def poll():
            with sqlite3.connect(tmp_path / "a.db") as db:
                token, raw = db.execute("SELECT token,result FROM operations").fetchone()
            return json.loads(operations.unpack(None, token, raw))

        monkeypatch.setattr(Store, "insert", staticmethod(observed))
        response = client.post("/v2/namespaces/dst/async", json={"copy_from_namespace": "src"})
        assert response.status_code == 202
        finished = client.get(response.headers["location"]).json()
    percentages = [state["progress_percent"] for state in shown]
    assert len(shown) == DOCS and {state["status"] for state in shown} == {"running"}
    assert percentages == sorted(percentages)
    assert percentages[0] < 10 and 30 < percentages[DOCS // 2] < 60 and 80 < percentages[-1] <= 99
    assert finished["status"] == "finished" and finished["result"]["success"]["rows_affected"] == DOCS
    assert "progress_percent" not in finished and not operations._percent_done


def test_a_failed_copy_leaves_no_percentage(tmp_path):
    store = Store(seeded(tmp_path / "a.db"))
    token = operations.enqueue(store, "dst", {"copy_from_namespace": "none"})
    with store.transaction() as db:
        queued = db.execute("SELECT result FROM operations").fetchone()[0]
    assert "progress_percent" not in json.loads(operations.unpack(store, token, queued))
    operations.complete(store, token)
    with store.transaction() as db:
        raw = db.execute("SELECT result FROM operations").fetchone()[0]
    state = json.loads(operations.unpack(store, token, raw))
    assert state["result"]["error"]["status_code"] == 404
    assert "progress_percent" not in state and not operations._percent_done
