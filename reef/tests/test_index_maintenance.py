"""Index maintenance under concurrent writers: training publication, drains, WAL and backups."""

import copy
import os
import sqlite3
import threading

import pytest

from reef import index
from reef import store as store_module
from reef.store import Store


@pytest.fixture
def small(monkeypatch):
    monkeypatch.setattr(index.settings, "train_min", 32)
    monkeypatch.setattr(index.settings, "migrate", 16)
    return index.settings


def write(store, name, body):
    with store.transaction(write=True) as db:
        return store.write(db, name, copy.deepcopy(body))


def verified(store, name):
    with store.transaction() as db:
        return index.verify(store, db, name)


def generations(store, name):
    """Map of IVF generation to row count for one namespace."""
    with store.transaction() as db:
        return dict(
            db.execute("SELECT gen,count(*) FROM ivf WHERE name=? GROUP BY gen", (name,)).fetchall()
        )


def vectors(start, stop):
    return [{"id": i, "vector": [float(i % 7), float(i % 11) + 1.0]} for i in range(start, stop)]


def test_training_publishes_while_another_writer_changes_the_row_count(tmp_path, monkeypatch, small):
    """Every k-means run overlaps an insert by a second writer, yet centroids are published."""
    path = tmp_path / "reef.sqlite"
    store, other = Store(path), Store(path)
    kmeans = index._kmeans
    runs = []

    def kmeans_with_concurrent_insert(data, k, metric):
        runs.append(len(data))
        new_id = 1000 + len(runs)
        write(other, "main", {"upsert_rows": [{"id": new_id, "vector": [1.0, 2.0]}]})
        return kmeans(data, k, metric)

    monkeypatch.setattr(index, "_kmeans", kmeans_with_concurrent_insert)
    write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 40)})
    with store.transaction() as db:
        trained = db.execute("SELECT trained FROM centroids WHERE name='main'").fetchall()
    assert [row[0] for row in trained] == [40]
    assert runs == [40]
    assert generations(store, "main").get(0, 0) == 0
    assert verified(store, "main") == []


def test_generation_zero_drain_yields_the_write_lock_between_chunks(tmp_path, monkeypatch, small):
    """Another connection can take the write lock at every pause between drain chunks."""
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    free_at_pause = []

    def probe_write_lock(held):
        probe = sqlite3.connect(path, timeout=0)
        try:
            probe.execute("BEGIN IMMEDIATE")
            probe.rollback()
            free_at_pause.append(True)
        except sqlite3.OperationalError:
            free_at_pause.append(False)
        finally:
            probe.close()

    monkeypatch.setattr(index, "_pause_between_chunks", probe_write_lock)
    write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 100)})
    # 100 generation-zero rows in chunks of 16: at least six pauses, each with the lock free.
    assert len(free_at_pause) >= 6
    assert all(free_at_pause)
    assert generations(store, "main").get(0, 0) == 0
    assert verified(store, "main") == []


def test_interrupted_generation_zero_drain_resumes_on_the_next_write(tmp_path, monkeypatch, small):
    store = Store(tmp_path / "reef.sqlite")
    migrate = index._migrate
    calls = []

    def fail_second_chunk(*args):
        calls.append(args)
        if len(calls) == 2:
            raise sqlite3.OperationalError("database is locked")
        return migrate(*args)

    with monkeypatch.context() as patch:
        patch.setattr(index, "_migrate", fail_second_chunk)
        write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 100)})
    backlog = generations(store, "main").get(0, 0)
    assert backlog > small.migrate
    write(store, "main", {"upsert_rows": vectors(100, 101)})
    assert generations(store, "main").get(0, 0) == 0
    assert verified(store, "main") == []


def test_startup_backfill_resumes_an_interrupted_drain(tmp_path, monkeypatch, small):
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    migrate = index._migrate
    calls = []

    def fail_second_chunk(*args):
        calls.append(args)
        if len(calls) == 2:
            raise sqlite3.OperationalError("database is locked")
        return migrate(*args)

    with monkeypatch.context() as patch:
        patch.setattr(index, "_migrate", fail_second_chunk)
        write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 100)})
    assert generations(store, "main").get(0, 0) > 0
    restarted = Store(path)
    index.backfill(restarted)
    assert generations(restarted, "main").get(0, 0) == 0
    assert verified(restarted, "main") == []


def peak_wal_size_under_overlapping_readers(path, writes):
    """Write while three reader threads keep overlapping snapshots open; return the peak WAL size."""
    store = Store(path)
    stop = threading.Event()

    def read_repeatedly(offset):
        stop.wait(offset)
        while not stop.is_set():
            with store.transaction() as db:
                db.execute("SELECT count(*) FROM docs").fetchone()
                stop.wait(0.02)

    readers = [threading.Thread(target=read_repeatedly, args=(i * 0.007,)) for i in range(3)]
    for reader in readers:
        reader.start()
    peak = 0
    try:
        for batch in range(writes):
            rows = [{"id": batch * 20 + i, "text": "x" * 500} for i in range(20)]
            write(store, "main", {"upsert_rows": rows})
            peak = max(peak, os.path.getsize(f"{path}-wal"))
    finally:
        stop.set()
        for reader in readers:
            reader.join()
    return peak


def test_wal_stays_bounded_under_overlapping_readers(tmp_path, monkeypatch):
    limit = 256 * 1024
    monkeypatch.setattr(store_module, "WAL_CHECKPOINT_RETRY_SECONDS", 0.01)
    monkeypatch.setenv("REEF_WAL_CHECKPOINT_BYTES", "0")
    unbounded = peak_wal_size_under_overlapping_readers(tmp_path / "off.sqlite", 200)
    monkeypatch.setenv("REEF_WAL_CHECKPOINT_BYTES", str(limit))
    bounded = peak_wal_size_under_overlapping_readers(tmp_path / "on.sqlite", 200)
    assert unbounded > 8 * limit
    assert bounded < 4 * limit
