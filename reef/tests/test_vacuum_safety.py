"""Offline maintenance must preserve committed data and unrelated files."""

import sqlite3
import threading
from contextlib import closing, contextmanager
from types import SimpleNamespace

import pytest
from conftest import settle, verified, write

from reef import maintenance, worker
from reef import store as store_module
from reef.store import Store


def test_vacuum_preserves_sibling_and_original_on_swap_failure(tmp_path, monkeypatch):
    path = tmp_path / "reef.db"
    sibling = tmp_path / "reef.db.vacuum"
    sibling.write_bytes(b"unrelated file")
    store = Store(path)
    store.submit("docs", {"upsert_rows": [{"id": 42}]})
    path.chmod(0o600)
    original = path.stat().st_ino

    def fail_swap(source, destination):
        assert destination == path
        assert source.parent.parent == tmp_path
        assert source.parent.stat().st_mode & 0o077 == 0
        raise OSError("simulated failure")

    with monkeypatch.context() as patch:
        patch.setattr(maintenance.os, "replace", fail_swap)
        with pytest.raises(OSError, match="simulated failure"):
            maintenance.vacuum(path)
    assert path.stat().st_ino == original
    assert store.snapshot("docs")[1] == [{"id": 42}]
    assert not list(tmp_path.glob(".reef-vacuum-*"))
    maintenance.vacuum(path)
    assert path.stat().st_ino != original
    assert path.stat().st_mode & 0o777 == 0o600
    assert sibling.read_bytes() == b"unrelated file"
    assert store.snapshot("docs")[1] == [{"id": 42}]
    assert not list(tmp_path.glob(".reef-vacuum-*"))


def test_vacuum_excludes_server_in_same_process(tmp_path):
    path = tmp_path / "reef.db"
    server = Store(path, exclusive=True)
    with pytest.raises(maintenance.VacuumRefused, match="stop the server"):
        maintenance.vacuum(path)
    server.submit("docs", {"upsert_rows": [{"id": 1}]})


def test_vacuum_refuses_busy_wal_and_preserves_both_snapshots(tmp_path):
    path = tmp_path / "reef.db"
    store = Store(path)
    store.submit("docs", {"upsert_rows": [{"id": 1}]})
    with closing(sqlite3.connect(path)) as reader:
        reader.execute("BEGIN")
        assert reader.execute("SELECT count(*) FROM docs").fetchone() == (1,)
        store.submit("docs", {"upsert_rows": [{"id": 2}]})
        with pytest.raises(maintenance.VacuumRefused, match="active database"):
            maintenance.vacuum(path)
        assert reader.execute("SELECT count(*) FROM docs").fetchone() == (1,)
        assert len(store.snapshot("docs")[1]) == 2
    maintenance.vacuum(path)
    assert len(store.snapshot("docs")[1]) == 2


WAIT = 30
ROWS = 3000


def unused_pages(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("PRAGMA freelist_count").fetchone()[0]


def fill(store, name="docs"):
    write(store, name, {"upsert_rows": [{"id": i, "text": "y" * 1000} for i in range(ROWS)]})


def test_the_file_shrinks_after_a_large_filter_delete(client):
    store = client.app.state.startup.store
    fill(store)
    settle(client)
    store.final_checkpoint()
    before = store.path.stat().st_size
    body = {"delete_by_filter": ["id", "Gte", ROWS // 10]}
    assert client.post("/v2/namespaces/docs", json=body).json()["rows_deleted"] == ROWS * 9 // 10
    settle(client)
    assert unused_pages(store.path) == 0
    assert store.path.stat().st_size < before / 2
    assert verified(store, "docs") == []
    assert len(store.snapshot("docs")[1]) == ROWS // 10


def test_few_unused_pages_are_kept_for_the_next_writes(tmp_path, monkeypatch):
    store = Store(tmp_path / "reef.db")
    fill(store)
    write(store, "docs", {"delete_by_filter": ["id", "Lt", ROWS // 2]})

    def worth_it():
        with store.transaction() as db:
            return store_module.worth_reclaiming(db)

    free = unused_pages(store.path)
    assert free > store_module.RECLAIM_MIN_PAGES and worth_it()
    monkeypatch.setattr(store_module, "RECLAIM_MIN_PAGES", free + 1)
    assert not worth_it()


def test_a_reclaim_that_meets_a_busy_lock_is_queued_again(tmp_path, monkeypatch, caplog):
    monkeypatch.setattr(maintenance, "RECLAIM_LOCK_TIMEOUT_SECONDS", 0.01)
    monkeypatch.setattr(worker, "RETRY_SECONDS", 0.05)
    caplog.set_level("INFO", logger="reef.worker")
    store = Store(tmp_path / "reef.db")
    fill(store)
    write(store, "docs", {"delete_by_filter": ["id", "Lt", ROWS // 2]})
    startup = maintenance.Startup(store)
    # The commits of the start must not queue the job already.
    monkeypatch.setattr(store_module, "worth_reclaiming", lambda db: False)
    startup.start()
    try:
        assert startup.wait(WAIT) and startup.worker.wait_idle(WAIT)
        free = unused_pages(store.path)
        assert free > 0
        with closing(sqlite3.connect(store.path)) as other:
            other.execute("BEGIN IMMEDIATE")
            startup.worker.submit(worker.RECLAIM)
            assert not startup.worker.wait_idle(0.5)
            assert unused_pages(store.path) == free
        assert startup.worker.wait_idle(WAIT)
        assert unused_pages(store.path) == 0
        assert "found the database busy" in caplog.text
    finally:
        startup.stop(WAIT)


def test_a_reclaim_waits_for_its_turn_among_the_writers_and_stops_when_asked(tmp_path):
    store = Store(tmp_path / "reef.db")
    fill(store)
    write(store, "docs", {"delete_by_filter": ["id", "Lt", ROWS // 2]})
    free, stop, turn = unused_pages(store.path), threading.Event(), store.write_queue.turn
    freed = []

    def reclaim():
        freed.append(maintenance.reclaim_steps(store.path, 10, turn, stop))

    with turn():
        thread = threading.Thread(target=reclaim)
        thread.start()
        thread.join(0.2)
        assert thread.is_alive() and unused_pages(store.path) == free
        stop.set()
    thread.join(WAIT)
    assert freed == [10] and unused_pages(store.path) == free - 10


def test_a_reclaim_advances_where_every_step_is_slow(tmp_path, monkeypatch):
    monkeypatch.setattr(worker, "STEP_SECONDS", 0.0)
    store = Store(tmp_path / "reef.db")
    fill(store)
    write(store, "docs", {"delete_by_filter": ["id", "Lt", ROWS]})
    free, steps = unused_pages(store.path), []

    @contextmanager
    def turn():
        steps.append(1)
        yield

    assert maintenance.reclaim_steps(store.path, 256, turn) == free
    assert unused_pages(store.path) == 0
    assert len(steps) <= 3 + free // maintenance.MIN_RECLAIM_PAGES


def test_a_reclaim_counts_its_own_pages_while_another_writer_frees_more(tmp_path):
    store = Store(tmp_path / "reef.db")
    fill(store)
    write(store, "docs", {"delete_by_filter": ["id", "Lt", ROWS // 10]})
    free, stop = unused_pages(store.path), threading.Event()

    @contextmanager
    def turn():
        yield
        write(store, "docs", {"delete_by_filter": ["id", "Lt", ROWS]})
        stop.set()

    assert maintenance.reclaim_steps(store.path, 10, turn, stop) == 10
    assert unused_pages(store.path) > free


def test_the_reclaim_check_runs_after_the_commit_and_cannot_fail_the_write(
    tmp_path, monkeypatch, caplog
):
    store, jobs, check = Store(tmp_path / "reef.db"), [], store_module.worth_reclaiming
    store.worker = SimpleNamespace(submit=lambda *job: jobs.append(job))
    in_transaction = []

    def broken(db):
        in_transaction.append(db.in_transaction)
        db.close()
        return check(db)

    monkeypatch.setattr(store_module, "worth_reclaiming", broken)
    write(store, "docs", {"upsert_rows": [{"id": 1}]})
    assert in_transaction == [False] and jobs == []
    assert store.snapshot("docs")[1] == [{"id": 1}]
    assert "could not count the unused pages" in caplog.text


def test_a_database_without_auto_vacuum_is_left_alone(tmp_path):
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE legacy(x)")
        db.commit()
    store = Store(path)
    startup = maintenance.Startup(store)
    startup.start()
    try:
        fill(store)
        write(store, "docs", {"delete_by_filter": ["id", "Lt", ROWS // 2]})
        assert startup.wait(WAIT) and startup.worker.wait_idle(0.5)
        free = unused_pages(path)
        assert free > store_module.RECLAIM_MIN_PAGES
        startup.worker.submit(worker.RECLAIM)
        assert startup.worker.wait_idle(WAIT)
        assert unused_pages(path) == free
    finally:
        startup.stop(WAIT)
