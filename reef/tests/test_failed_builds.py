"""Index builds that fail, and the rebuild command on a namespace without documents."""

import threading
import time

import pytest
from conftest import verified, write

from reef import builder, index_cli, maintenance, worker
from reef.index_meta import enabled, valid
from reef.maintenance import Startup
from reef.store import Store

WAIT = 30
TEXT = {"body": {"type": "string", "full_text_search": True}}
STEMMED = {"body": {"type": "string", "full_text_search": {"stemming": True}}}
FILTERED = {"body": TEXT["body"] | {"filterable": True}}


class Clock:
    """A clock that stands still unless it is told to go on."""

    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def filled(path, docs=40):
    """Return a store with a namespace of indexed documents."""
    store = Store(path)
    write(
        store, "ns", {"schema": TEXT, "upsert_rows": [{"id": i, "body": "reefs"} for i in range(docs)]}
    )
    return store


def unfinished(store):
    with store.transaction() as db:
        return builder.unfinished_sets(db, "ns")


def usable(store):
    with store.transaction() as db:
        return enabled() and valid(db, store.info(db, "ns"))


def failing(times, job=lambda name, stop: None):
    """Return a job that raises an error the first `times` times, and the list of its runs."""
    runs = []

    def run(name, stop):
        runs.append(name)
        if len(runs) <= times:
            raise OSError("a planted fault")
        return job(name, stop)

    return run, runs


def run_due(one):
    """Run every job that is due on this thread."""
    never = threading.Event()
    while any(due <= one._clock() for due in one._waiting.values()):
        one._run_job(one._next(never), never)


@pytest.mark.parametrize("changed", [STEMMED, FILTERED])
def test_a_build_that_failed_once_is_completed_without_another_write(tmp_path, monkeypatch, changed):
    store = filled(tmp_path / "x.db")
    monkeypatch.setattr(worker, "RETRY_SECONDS", 0.01)
    run, runs = failing(1, lambda *args: builder.run_sets(store, *args))
    monkeypatch.setattr(maintenance.Startup, "_build", lambda self, *args: run(*args))
    startup = Startup(store)
    startup.start()
    try:
        assert startup.wait(WAIT)
        write(store, "ns", {"schema": changed})
        assert startup.worker.wait_idle(WAIT)
        assert not unfinished(store) and len(runs) >= 2
        assert verified(store, "ns") == [] and usable(store)
    finally:
        startup.stop(WAIT)


def test_a_failed_step_goes_on_from_the_last_commit(tmp_path, monkeypatch):
    for name, value in {"GROUP_ROWS": 4, "FIRST_WORK_MS": 0, "MIN_WORK_MS": 0, "MAX_WORK_MS": 0}.items():
        monkeypatch.setattr(builder, name, value)
    store, clock, steps, step = filled(tmp_path / "x.db"), Clock(), [], builder._step_sets

    def third_fails(*args):
        steps.append(args)
        if len(steps) == 3:
            raise OSError("a planted fault")
        return step(*args)

    monkeypatch.setattr(builder, "_step_sets", third_fails)
    jobs = {builder.BUILD: lambda *args: builder.run_sets(store, *args), worker.MAINTAIN: None}
    one = store.worker = worker.Worker(store, jobs, clock=clock)
    write(store, "ns", {"schema": STEMMED})
    run_due(one)
    assert len(steps) == 3 and unfinished(store)
    clock.now += worker.RETRY_SECONDS
    run_due(one)
    assert not unfinished(store) and verified(store, "ns") == []


def test_a_build_that_keeps_failing_backs_off_lets_others_run_and_gives_up(tmp_path, caplog):
    run, runs = failing(1000)
    clock, others = Clock(), []
    jobs = {builder.BUILD: run, worker.MAINTAIN: lambda name, stop: others.append(name)}
    one = worker.Worker(Store(tmp_path / "x.db"), jobs, clock=clock)
    one.submit(builder.BUILD, "ns")
    pauses = []
    while one._waiting:
        run_due(one)
        one.submit(builder.BUILD, "ns") if one._waiting else None
        one.submit(worker.MAINTAIN, "other")
        run_due(one)
        if one._waiting:
            pauses.append(min(one._waiting.values()) - clock.now)
            clock.now += pauses[-1]
    assert pauses == [1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 64.0]
    assert len(runs) == len(others) == 8
    assert caplog.text.count("background job build ns failed; will retry in") == 7
    assert caplog.text.count("background job build ns failed 8 times in a row; giving up") == 1
    one.submit(builder.BUILD, "ns")
    run_due(one)
    assert len(runs) == 9 and [*one._waiting] == [(builder.BUILD, "ns")]


def test_only_failures_in_a_row_count(tmp_path):
    fails = iter([True, True, False, True])
    clock = Clock()

    def run(name, stop):
        if next(fails):
            raise OSError("a planted fault")

    one = worker.Worker(Store(tmp_path / "x.db"), {builder.BUILD: run}, clock=clock)
    pauses = []
    one.submit(builder.BUILD, "ns")
    for _ in range(4):
        run_due(one)
        pauses.append(min(one._waiting.values(), default=clock.now) - clock.now)
        clock.now += pauses[-1]
        one.submit(builder.BUILD, "ns")
    assert pauses == [1.0, 2.0, 0.0, 1.0]


def test_a_failed_vector_drain_is_tried_again_but_a_failed_sample_is_not(tmp_path):
    for kind, waiting in ((worker.MAINTAIN, [(worker.MAINTAIN, "ns")]), (worker.SAMPLE, [])):
        run, _ = failing(1)
        one = worker.Worker(Store(tmp_path / "x.db"), {kind: run}, clock=Clock())
        one.submit(kind, "ns")
        run_due(one)
        assert [*one._waiting] == waiting


def test_a_retry_does_not_delay_a_stop(tmp_path):
    run, runs = failing(1000)
    one = worker.Worker(Store(tmp_path / "x.db"), {builder.BUILD: run})
    one.start()
    one.submit(builder.BUILD, "ns")
    limit = time.monotonic() + WAIT
    while not runs and time.monotonic() < limit:
        time.sleep(0.01)
    thread, started = one._thread, time.monotonic()
    one.stop(WAIT)
    assert runs and not thread.is_alive() and time.monotonic() - started < 0.9


@pytest.mark.parametrize("ended", [True, False])
@pytest.mark.parametrize("changed", [STEMMED, FILTERED])
@pytest.mark.parametrize("docs", [0, 40])
def test_a_rebuild_that_reports_success_leaves_an_index_that_is_used(
    tmp_path, capsys, docs, changed, ended
):
    """Check with sets that are complete and with sets that the rebuild finds unfinished."""
    path = tmp_path / "x.db"
    store = filled(path)
    if not ended:
        store.worker = worker.Worker(store, {builder.BUILD: None, worker.MAINTAIN: None})
    write(store, "ns", {"schema": changed})
    write(store, "ns", {"deletes": [i for i in range(40) if i >= docs]})
    store.worker = None
    assert unfinished(store) is not ended
    assert index_cli.main(["rebuild", "--db", str(path)]) == 0
    assert capsys.readouterr().out == "ns: rebuilt\n"
    assert usable(store) and verified(store, "ns") == []
    assert index_cli.main(["check", "--db", str(path)]) == 0
    with store.transaction() as db:
        identity = db.execute("SELECT identity FROM index_meta").fetchone()
    write(store, "ns", {"upsert_rows": [{"id": 100, "body": "reefs"}]})
    with store.transaction() as db:
        assert db.execute("SELECT identity FROM index_meta").fetchone() == identity
    assert usable(store) and verified(store, "ns") == []
