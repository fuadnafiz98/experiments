"""Background work that is held up: by a write lock, a stop, a long build, or another change."""

import json
import random
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from types import SimpleNamespace

import pytest
from conftest import verified, write
from fastapi.testclient import TestClient

from reef import api, builder, index, maintenance, metrics, sampler
from reef import store as store_module
from reef.index_meta import LEAVING, field_sets
from reef.maintenance import DONE, RUNNING, Startup
from reef.store import Store
from reef.worker import AGAIN, MAINTAIN, TURN_SECONDS, Worker

KEY = "test-key"
HEADERS = {"Authorization": f"Bearer {KEY}"}
WAIT = 30
LEFT = "reef_index_backfill_namespaces_left"


def seed(path, names, docs=30):
    """A database with namespaces that have no index."""
    store = Store(path)
    for name in names:
        rows = [{"id": i, "tag": f"t{i % 3}", "body": f"reef {i}"} for i in range(docs)]
        text = {"body": {"type": "string", "full_text_search": True}}
        write(store, name, {"schema": text, "upsert_rows": rows})
        with store.transaction(write=True) as db:
            index.drop(db, name)
    return store


def until(condition):
    limit = time.monotonic() + WAIT
    while not condition():
        assert time.monotonic() < limit
        time.sleep(0.01)


def metric(client, name):
    [line] = [line for line in client.get("/metrics").text.splitlines() if line.startswith(f"{name} ")]
    return float(line.split()[1])


def test_startup_goes_on_when_the_write_lock_is_free_again(tmp_path, monkeypatch):
    """The first transaction of the backfill finds another process writing for longer than it waits."""
    path = tmp_path / "x.db"
    seed(path, "abc")
    monkeypatch.setattr(index, "RETRY_SECONDS", 0.02)
    app = api.create_app(path, KEY)
    monkeypatch.setattr(store_module, "BUSY_TIMEOUT_SECONDS", 0.02)
    with closing(sqlite3.connect(path, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        attempts, one = [], index._backfill_one
        monkeypatch.setattr(index, "_backfill_one", lambda *args: attempts.append(args[1]) or one(*args))
        with TestClient(app, headers=HEADERS) as client:
            until(lambda: len(attempts) > 2)
            assert client.get("/healthz").headers["x-reef-startup"] == RUNNING
            assert metric(client, LEFT) == 3 and metric(client, "reef_startup_running") == 1
            for name in "abc":
                status = client.get(f"/v2/namespaces/{name}/metadata").json()["index"]
                assert status["status"] == "updating" and status["unindexed_bytes"] > 0
            other.execute("ROLLBACK")
            assert app.state.startup.wait(WAIT)
            assert client.get("/healthz").headers["x-reef-startup"] == DONE
            assert metric(client, LEFT) == 0 and metric(client, "reef_startup_running") == 0
            for name in "abc":
                assert client.get(f"/v2/namespaces/{name}/metadata").json()["index"] == {
                    "status": "up-to-date"
                }


def test_a_namespace_that_fails_does_not_hold_up_the_others(tmp_path, monkeypatch, caplog):
    store = seed(tmp_path / "x.db", "abc")
    pauses, one, broken = [], index._backfill_one, [True]

    def fail(store, name, *args):
        if name == "b" and broken:
            raise ValueError("a planted fault")
        return one(store, name, *args)

    class Stop(threading.Event):
        def wait(self, timeout=None):
            pauses.append(timeout)
            if len(pauses) == 8:
                broken.clear()
            assert [index.backfill_left(store), startup.state] == [1, RUNNING]
            return self.is_set()

    startup = Startup(store)
    monkeypatch.setattr(index, "_backfill_one", fail)
    index.backfill(store, Stop())
    assert pauses == [1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 60.0, 60.0]
    assert index.backfill_left(store) == 0
    assert all(verified(store, name) == [] for name in "abc")


def test_startup_that_failed_as_a_whole_is_tried_again(tmp_path, monkeypatch):
    startup = Startup(seed(tmp_path / "x.db", "a"))
    recover, calls = maintenance.operations.recover, []

    def fail_once(*args):
        calls.append(args)
        if len(calls) == 1:
            raise ValueError("a planted fault")
        return recover(*args)

    monkeypatch.setattr(maintenance.operations, "recover", fail_once)
    monkeypatch.setattr(maintenance, "RETRY_SECONDS", 0.01)
    startup.start()
    try:
        assert startup.wait(WAIT) and startup.state == DONE and len(calls) == 2
    finally:
        startup.stop(WAIT)


def test_a_worker_starts_again_after_a_job_outlived_its_stop(tmp_path):
    entered, release, runs = threading.Event(), threading.Event(), []

    def job(name, stop):
        runs.append((name, stop))
        entered.set()
        if len(runs) == 1:
            release.wait(WAIT)

    store = Store(tmp_path / "x.db")
    one = Worker(store, {"job": job})
    one.start()
    one.submit("job", "a")
    assert entered.wait(WAIT)
    one.stop(0)
    assert store.worker is None
    one.start()
    try:
        one.submit("job", "b")
        until(lambda: len(runs) == 2)
        assert runs[0][1].is_set() and not runs[1][1].is_set()
        assert dict((name, value) for name, _, value in one.gauges())["reef_worker_jobs_running"] >= 1
        # The abandoned thread ends with its job, which the new one does again.
        release.set()
        until(lambda: [name for name, _ in runs] == ["a", "b", "a"])
        assert one.wait_idle(WAIT)
        until(lambda: sum(t.name == "reef-worker" for t in threading.enumerate()) == 1)
        assert store.worker is one
    finally:
        one.stop(WAIT)


def test_startup_starts_again_after_its_backfill_outlived_the_stop(tmp_path, monkeypatch):
    startup = Startup(seed(tmp_path / "x.db", "ab"))
    entered, release, one = threading.Event(), threading.Event(), index._backfill_one

    def held(*args):
        if not release.is_set():
            entered.set()
            release.wait(WAIT)
        return one(*args)

    monkeypatch.setattr(index, "_backfill_one", held)
    startup.start()
    assert entered.wait(WAIT)
    startup.stop(0)
    assert startup.state == RUNNING
    startup.start()
    try:
        release.set()
        assert startup.wait(WAIT) and startup.state == DONE
        assert startup.worker.wait_idle(WAIT)
        assert all(verified(startup.store, name) == [] for name in "ab")
    finally:
        startup.stop(WAIT)


def background_threads():
    return {t for t in threading.enumerate() if t.name in ("reef-worker", "reef-startup")}


def start_twice_at_once(one):
    """Call start() on two threads at the same moment; return the threads it left running."""
    before, together = background_threads(), threading.Barrier(2)

    def start(_):
        together.wait(WAIT)
        one.start()

    with ThreadPoolExecutor(2) as pool:
        list(pool.map(start, range(2)))
    return background_threads() - before


def slowly(make):
    """`make` with a pause that lets another thread run between a check and what follows it."""

    def made(*args, **kwargs):
        time.sleep(0.1)
        return make(*args, **kwargs)

    return made


def test_a_worker_started_twice_at_once_has_one_thread(tmp_path, monkeypatch):
    monkeypatch.setattr(sampler, "Sampler", slowly(sampler.Sampler))
    store = Store(tmp_path / "x.db")
    one = Worker(store, {})
    threads = start_twice_at_once(one)
    one.stop(WAIT)
    assert len(threads) == 1 and not any(thread.is_alive() for thread in threads)
    assert store.worker is None


def test_a_startup_started_twice_at_once_has_one_thread(tmp_path, monkeypatch):
    startup = Startup(seed(tmp_path / "x.db", "a"))
    started, thread = [], threading.Thread

    def count(*args, **kwargs):
        started.append(kwargs["name"])
        return thread(*args, **kwargs)

    slow = SimpleNamespace(Event=slowly(threading.Event), Thread=count)
    monkeypatch.setattr(maintenance, "threading", slow)
    threads = start_twice_at_once(startup)
    assert startup.wait(WAIT)
    startup.stop(WAIT)
    assert started == ["reef-startup"]
    assert not any(thread.is_alive() for thread in threads)


class Clock:
    """A clock that stands still unless it is told to go on."""

    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


@pytest.mark.parametrize("due", [True, False])
def test_a_build_makes_way_for_maintenance_that_is_due(tmp_path, monkeypatch, due):
    """By a clock that advances 0.1 s in every step, maintenance waits for one turn, not the build."""
    monkeypatch.setattr(builder, "GROUP_ROWS", 4)
    monkeypatch.setattr(builder, "FIRST_WORK_MS", 0)
    monkeypatch.setattr(builder, "MIN_WORK_MS", 0)
    monkeypatch.setattr(builder, "MAX_WORK_MS", 0)
    monkeypatch.setattr(index.settings, "drain_pause", 0)
    store, clock, order = Store(tmp_path / "x.db"), Clock(), []
    step = builder._step_sets

    def step_of_a_tenth(*args):
        clock.now += 0.1
        order.append("step")
        return step(*args)

    def maintain(name, stop):
        order.append(name)

    def build(name, stop):
        order.append("build")
        return builder.run_sets(store, name, stop, one.make_way)

    monkeypatch.setattr(builder, "_step_sets", step_of_a_tenth)
    one = Worker(store, {MAINTAIN: maintain, builder.BUILD: build}, clock=clock)
    store.worker = one  # Its jobs run below, on this thread.
    rows = [{"id": i, "body": f"reef {i}"} for i in range(80)]
    text = {"type": "string", "full_text_search": True}
    write(store, "ns", {"schema": {"body": text}, "upsert_rows": rows})
    one._waiting.clear()
    write(store, "ns", {"schema": {"body": text | {"full_text_search": {"stemming": True}}}})
    assert [*one._waiting] == [(builder.BUILD, "ns")]
    one.submit(MAINTAIN, "other", 0.0 if due else 1000.0)
    one._waiting = dict(sorted(one._waiting.items()))  # The build is first.
    never = threading.Event()
    while any(at <= clock.now for at in one._waiting.values()):
        one._run_job(one._next(never), never)
    assert order.count("step") > 15
    if due:
        # Three steps last longer than a turn. Then the build goes on to its end in one job.
        assert TURN_SECONDS == 0.25
        assert order[:6] == ["build", "step", "step", "step", "other", "build"]
        assert order.count("build") == 2
    else:
        assert order.count("build") == 1 and "other" not in order
    assert verified(store, "ns") == []


def test_reclaiming_makes_way_too(tmp_path, monkeypatch):
    monkeypatch.setattr(maintenance, "FIRST_RECLAIM_PAGES", 50)
    path = tmp_path / "x.db"
    store = Store(path)
    write(store, "ns", {"upsert_rows": [{"id": i, "text": "x" * 3000} for i in range(400)]})
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces")
        db.execute("DELETE FROM payloads")
    startup, answers = Startup(store), iter([True])
    startup.worker.make_way = lambda: next(answers, False)
    never = threading.Event()
    assert startup._reclaim("", never) is AGAIN
    with closing(sqlite3.connect(path)) as db:
        assert db.execute("PRAGMA freelist_count").fetchone()[0] > 0
        assert startup._reclaim("", never) is None
        assert db.execute("PRAGMA freelist_count").fetchone()[0] == 0


def test_abandoned_entries_do_not_pile_up_while_the_options_keep_changing(tmp_path, monkeypatch):
    monkeypatch.setattr(builder, "GROUP_ROWS", 4)
    monkeypatch.setattr(builder, "CLEAR_ROWS", 50)
    store, rng = Store(tmp_path / "x.db"), random.Random(1)
    store.worker = Worker(store, {builder.BUILD: None, MAINTAIN: None})
    rows = [{"id": i, "body": " ".join(rng.choices("abcdefgh", k=6))} for i in range(80)]
    text = {"body": {"type": "string", "full_text_search": True}}
    write(store, "ns", {"schema": text, "upsert_rows": rows})
    leaving = []
    for number in range(20):
        options = {"k1": 1.0 + number, "stemming": bool(number % 2)}
        write(store, "ns", {"schema": {"body": {"type": "string", "full_text_search": options}}})
        # Fewer steps than a build takes.
        for _ in range(8):
            with store.transaction(write=True) as db:
                assert not builder._step_sets(store, db, "ns", 0.0)
        with store.transaction() as db:
            leaving.append(sum(one.state == LEAVING for one in field_sets(db, "ns")))
    assert max(leaving) <= 2, leaving
    with store.transaction(write=True) as db:
        while not builder._step_sets(store, db, "ns", 0.0):
            pass
        assert field_sets(db, "ns") == [] or all(one.state != LEAVING for one in field_sets(db, "ns"))
    assert verified(store, "ns") == []


def test_labelled_counters_have_no_sample_without_their_label():
    registry = metrics.Registry()
    registry.inc("reef_ann_recall_samples_total", result="measured")
    registry.inc("reef_http_requests_total", method="GET", route="/x", status="2xx")
    samples = [line for line in registry.render([]).splitlines() if not line.startswith("#")]
    names = [line.split()[0] for line in samples]
    assert not {*metrics.LABELS} & {*names} and len(names) == len({*names})
    assert 'reef_ann_recall_samples_total{result="measured"} 1' in samples
    assert 'reef_ann_recall_samples_total{result="stale"} 0' in samples
    assert 'reef_query_plans_total{path="scan"} 0' in samples
    assert "reef_index_rebuilds_total 0" in samples


def test_metadata_counts_what_a_build_has_done_as_indexed(tmp_path, monkeypatch):
    store = seed(tmp_path / "x.db", "a", docs=60)
    monkeypatch.setattr(builder, "GROUP_ROWS", 4)
    for limit in ("FIRST_WORK_MS", "MIN_WORK_MS", "MAX_WORK_MS"):
        monkeypatch.setattr(builder, limit, 0)
    seen = []

    class Stop(threading.Event):
        def is_set(self):
            with store.transaction() as db:
                seen.append(index.status(db, store.info(db, "a"), 60, 6000).get("unindexed_rows"))
            return False

    index.backfill(store, Stop())
    counts = [rows for rows in seen if rows is not None]
    assert counts == sorted(counts, reverse=True) and len({*counts}) > 5, json.dumps(seen)
