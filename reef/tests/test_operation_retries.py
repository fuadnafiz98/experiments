"""Operations that storage errors held up finish in the running server, without a restart."""

import json
import sqlite3
import threading
import time

import pytest

from reef import maintenance, operations
from reef.store import Store

WAIT = 20


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(operations, "FIRST_RETRY_SECONDS", 0.01, raising=False)
    monkeypatch.setattr(operations, "MAX_RETRY_SECONDS", 0.01, raising=False)
    monkeypatch.setattr(maintenance, "RETRY_SECONDS", 0.01)
    store = Store(tmp_path / "ops.db")
    store.submit("src", {"upsert_rows": [{"id": 1}]})
    return store


def copy(store, name):
    return operations.enqueue(store, name, {"copy_from_namespace": "src"})


def failing(store, failures):
    """Return another store of the database whose first write transactions fail."""
    other, left = Store(store.path), [None] * failures
    transaction = other.transaction

    def fail(write=False, **options):
        if write and left:
            left.pop()
            raise sqlite3.OperationalError("disk I/O error")
        return transaction(write, **options)

    other.transaction = fail
    return other


def results(store):
    """Return the result of every operation by token, None while it is pending."""
    with store.transaction() as db:
        found = db.execute("SELECT token,result FROM operations").fetchall()
    return {token: json.loads(raw).get("result") for token, raw in found}


def finished(store):
    limit = time.monotonic() + WAIT
    while None in results(store).values() and time.monotonic() < limit:
        time.sleep(0.01)
    return results(store)


def test_the_running_server_finishes_an_operation_after_the_last_quick_retry(store):
    token = copy(store, "dst")
    operations.run(failing(store, 12), token, sleep=lambda _: None)
    assert finished(store)[token]["success"]["rows_affected"] == 1
    assert store.snapshot("dst")[1] == [{"id": 1}]


def test_an_operation_that_could_not_be_marked_failed_is_tried_again(store, monkeypatch):
    token, other, mark = copy(store, "dst"), Store(store.path), operations._mark_failed
    calls = []

    def boom(*args):
        raise RuntimeError("boom")

    def unmarked(*args):
        calls.append(args)
        failed = failing(store, 1) if len(calls) == 1 else other
        return mark(failed, *args[1:])

    monkeypatch.setattr(other, "write", boom)
    monkeypatch.setattr(operations, "_mark_failed", unmarked)
    operations.run(other, token, sleep=lambda _: None)
    assert finished(store)[token]["error"]["status_code"] == 500 and len(calls) == 2


@pytest.mark.parametrize("failures", [1, 9])
def test_a_storage_error_during_recovery_does_not_fail_the_operation(store, failures):
    tokens = [copy(store, name) for name in ("one", "two")]
    startup = maintenance.Startup(failing(store, failures))
    startup.start()
    try:
        found = finished(store)
    finally:
        startup.stop(WAIT)
    assert [found[token]["success"]["rows_affected"] for token in tokens] == [1, 1]


def test_recovery_goes_on_with_the_operations_after_one_that_storage_holds_up(store, monkeypatch):
    first, second, left = copy(store, "one"), copy(store, "two"), []
    monkeypatch.setattr(operations, "_retry_later", lambda store, token: left.append(token))
    operations.recover(failing(store, 1))
    assert results(store)[first] is None and "success" in results(store)[second]
    assert left == [first]


def test_retries_pause_longer_each_time_up_to_a_limit(store, monkeypatch):
    monkeypatch.undo()
    token, pauses, other = copy(store, "dst"), [], failing(store, 6)
    operations._unfinished[other] = {token}
    operations._retry(other, sleep=pauses.append)
    assert pauses == [8, 16, 32, 60, 60, 60, 60]
    assert "success" in results(store)[token] and other not in operations._unfinished


def test_one_thread_retries_all_operations_of_a_store(store, monkeypatch):
    held, threads = threading.Event(), []
    retry = operations._retry

    def observed(*args):
        threads.append(threading.current_thread())
        assert held.wait(WAIT)
        retry(*args)

    monkeypatch.setattr(operations, "_retry", observed)
    tokens = [copy(store, name) for name in ("one", "two", "three")]
    other = failing(store, 15)
    for token in tokens:
        operations.run(other, token, sleep=lambda _: None)
    held.set()
    assert all("success" in result for result in finished(store).values())
    assert len(threads) == 1 and threads[0].daemon
