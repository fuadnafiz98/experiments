"""Deleting a namespace in short steps: what readers, writers, the worker and a restart see of it."""

import sqlite3
import threading
import time

import pytest
from conftest import verified, write

from reef import builder, index, maintenance, operations, sparse_index
from reef.store import Missing, StillDropped, Store
from reef.worker import DROP

SCHEMA = {
    "text": {"type": "string", "full_text_search": True},
    "tag": {"type": "string", "glob": True},
    "flag": "bool",
}
WORDS = {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}}
CHILDREN = [*builder.DROPPED_FIRST, "index_meta", *builder.PRIMARY_KEYS, "docs", "sparse_sets"]


def rows(count, mark="old"):
    return [
        {
            "id": f"{mark}-{i}",
            "vector": [float(i % 7), 1.0],
            "text": f"{mark} words number {i}",
            "tag": f"{mark}{i % 3}",
            "flag": i % 2 == 0,
        }
        for i in range(count)
    ]


def fill(store, name, count, mark="old"):
    body = {"upsert_rows": rows(count, mark), "schema": SCHEMA}
    return store.submit(name, body | {"distance_metric": "cosine_distance"})


def left(store, name):
    """The tables that have rows of a name."""
    with store.transaction() as db:
        found = {
            table
            for table in CHILDREN
            if db.execute(f"SELECT 1 FROM {table} WHERE name=? LIMIT 1", (name,)).fetchone()
        }
        return found | ({"dropped"} if builder.is_dropped(db, name) else set())


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "test.db")


@pytest.fixture
def slow(monkeypatch):
    """Let every step remove one group of rows, and the first one end at once."""
    monkeypatch.setattr("reef.store.FIRST_DROP_SECONDS", 0)
    monkeypatch.setattr(builder, "CLEAR_ROWS", 10)
    monkeypatch.setattr(builder, "DROPPED_DOCUMENTS", 5)
    for name in ("FIRST_WORK_MS", "MIN_WORK_MS", "MAX_WORK_MS"):
        monkeypatch.setattr(builder, name, 0.0001)
    monkeypatch.setattr(index.settings, "drain_pause", 0)


@pytest.fixture
def waiting(store):
    """A store whose worker only collects its jobs."""

    class Collector:
        _jobs = {DROP: None}

        def __init__(self):
            self.jobs = []

        def submit(self, kind, name="", delay=0.0):
            self.jobs.append((kind, name))

    store.worker = Collector()
    return store


def test_a_small_namespace_is_gone_within_the_call(waiting):
    fill(waiting, "ns", 20)
    assert waiting.drop("ns") is True
    assert left(waiting, "ns") == set()
    assert (DROP, "ns") not in waiting.worker.jobs
    assert waiting.drop("ns") is False
    with waiting.transaction() as db:
        assert db.execute("SELECT count(*) FROM payloads").fetchone()[0] == 0
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []


def test_a_large_namespace_is_missing_at_once_and_removed_step_by_step(waiting, slow):
    fill(waiting, "ns", 100)
    fill(waiting, "other", 30)
    assert waiting.drop("ns")
    assert {"docs", "dropped"} <= left(waiting, "ns")
    assert (DROP, "ns") in waiting.worker.jobs
    with waiting.transaction() as db:
        with pytest.raises(Missing):
            waiting.info(db, "ns")
        assert [name for (name,) in db.execute("SELECT name FROM namespaces")] == ["other"]
    assert waiting.drop("ns") is False
    steps = 0
    while builder.finish_drop(waiting, "ns", make_way=lambda: True) is not True:
        steps += 1
    assert steps > 20
    assert left(waiting, "ns") == set()
    waiting.worker = None
    assert verified(waiting, "other") == []


def test_a_new_namespace_of_the_name_has_no_old_rows(waiting, slow):
    fill(waiting, "ns", 100)
    waiting.drop("ns")
    fill(waiting, "ns", 3, mark="new")
    with waiting.transaction() as db:
        assert {row["id"] for row in waiting.documents(db, "ns")} == {"new-0", "new-1", "new-2"}
    assert builder.finish_drop(waiting, "ns") is True
    waiting.worker = None
    assert verified(waiting, "ns") == []


def test_a_write_that_cannot_wait_for_the_removal_is_told_to_try_again(waiting, slow):
    fill(waiting, "ns", 100)
    waiting.drop("ns")
    waiting.write_queue.wait = 0
    with pytest.raises(StillDropped) as error:
        fill(waiting, "ns", 1, mark="new")
    assert error.value.sqlite_errorcode == sqlite3.SQLITE_BUSY
    assert error.value.headers["x-should-retry"] == "true"
    with pytest.raises(Missing):
        waiting.submit("ns", {"deletes": ["old-1"]})
    with pytest.raises(Missing):
        waiting.submit("ns", {"create_namespace": False, "upsert_rows": [{"id": 1}]})


def test_no_statement_creates_a_namespace_over_old_rows(waiting, slow):
    fill(waiting, "ns", 100)
    waiting.drop("ns")
    with pytest.raises(StillDropped):
        write(waiting, "ns", {"upsert_rows": [{"id": 1}]})
    with pytest.raises(sqlite3.IntegrityError), waiting.transaction(write=True) as db:
        waiting._save_namespace(db, "ns", {}, None, False)


@pytest.mark.parametrize("operation", ["copy_from_namespace", "branch_from_namespace"])
def test_a_copy_over_a_deleted_name_waits_for_the_removal(waiting, slow, operation):
    fill(waiting, "ns", 100)
    fill(waiting, "source", 7, mark="new")
    waiting.drop("ns")
    waiting.submit("ns", {operation: "source"})
    with waiting.transaction() as db:
        assert len(list(waiting.documents(db, "ns"))) == 7


def test_an_asynchronous_copy_over_a_deleted_name_waits_for_the_removal(waiting, slow):
    fill(waiting, "ns", 100)
    fill(waiting, "source", 7, mark="new")
    waiting.drop("ns")
    token = operations.enqueue(waiting, "ns", {"copy_from_namespace": "source"})
    operations.complete(waiting, token)
    with waiting.transaction() as db:
        raw = db.execute("SELECT result FROM operations WHERE token=?", (token,)).fetchone()[0]
        assert b"namespace cloned" in raw
        assert len(list(waiting.documents(db, "ns"))) == 7


def test_a_branch_keeps_the_documents_of_its_deleted_parent(store, slow):
    fill(store, "parent", 60)
    store.submit("child", {"branch_from_namespace": "parent"})
    assert store.drop("parent")
    assert left(store, "parent") == set()
    with store.transaction() as db:
        assert len(list(store.documents(db, "child"))) == 60
    assert verified(store, "child") == []
    assert store.drop("child")
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM payloads").fetchone()[0] == 0


def test_operations_of_the_namespace_are_forgotten(store):
    fill(store, "ns", 3)
    fill(store, "source", 3)
    token = operations.enqueue(store, "ns", {"copy_from_namespace": "source"})
    store.drop("ns")
    with store.transaction() as db:
        for table in ("operations", "pending"):
            assert not db.execute(f"SELECT 1 FROM {table} WHERE token=?", (token,)).fetchone()


def test_sparse_entries_are_removed_in_steps_too(waiting, slow, monkeypatch):
    monkeypatch.setattr(sparse_index, "CLEAR_ROWS", 5)
    sparse = [{"id": i, "words": {str(i % 5): 1.0}} for i in range(40)]
    waiting.worker, collector = None, waiting.worker
    waiting.submit("ns", {"upsert_rows": sparse, "schema": {"words": WORDS}})
    waiting.worker = collector
    with waiting.transaction() as db:
        assert db.execute("SELECT count(*) FROM sparse_documents").fetchone()[0] == 40
    waiting.drop("ns")
    with waiting.transaction() as db:
        assert db.execute("SELECT count(*) FROM sparse_documents").fetchone()[0] > 0
    assert builder.finish_drop(waiting, "ns") is True
    with waiting.transaction() as db:
        for table in sparse_index.TABLES:
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_the_next_start_goes_on_with_the_removal(waiting, slow):
    fill(waiting, "ns", 100)
    waiting.drop("ns")
    waiting.worker = None
    startup = maintenance.Startup(waiting)
    startup.start()
    try:
        assert startup.wait(30)
        assert startup.worker.wait_idle(30)
    finally:
        startup.stop(10)
    assert left(waiting, "ns") == set()


def test_documents_of_a_deleted_namespace_are_not_measured(waiting, slow):
    fill(waiting, "ns", 100)
    fill(waiting, "other", 3)
    with waiting.transaction(write=True) as db:
        db.execute("UPDATE docs SET logical=NULL")
    waiting.drop("ns")
    assert builder.measure_documents(waiting) is True
    with waiting.transaction() as db:
        unmeasured = "SELECT count(*) FROM docs WHERE name='other' AND logical IS NULL"
        assert db.execute(unmeasured).fetchone()[0] == 0


def test_other_writes_take_turns_with_the_removal(store, monkeypatch):
    monkeypatch.setattr("reef.store.FIRST_DROP_SECONDS", 0)
    fill(store, "ns", 1500)
    fill(store, "other", 1)
    done, waits = threading.Event(), []

    def write_meanwhile():
        while not done.is_set():
            answer = store.submit("other", {"patch_rows": [{"id": "old-0", "tag": "t"}]})
            waits.append(answer["performance"]["lock_wait_ms"])
            time.sleep(0.002)

    writer = threading.Thread(target=write_meanwhile)
    writer.start()
    try:
        store.drop("ns")
    finally:
        done.set()
        writer.join()
    assert len(waits) >= 3
    kinds = {turn.kind for turn in store.write_queue._long}
    assert kinds <= {"write", DROP}


def test_the_queue_names_the_writer_and_the_longest_turn(store):
    queue = store.write_queue
    assert queue.writer is None and queue.longest() is None
    with queue.turn("slow", "copy"):
        assert queue.writer[:2] == ("slow", "copy")
        time.sleep(0.02)
        assert queue.longest().name == "slow"
    with queue.turn("quick"):
        pass
    assert queue.writer is None
    assert queue.longest()[2:] == ("slow", "copy")
    assert queue.longest().held >= 0.02
