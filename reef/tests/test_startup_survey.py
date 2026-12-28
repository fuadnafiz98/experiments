import json
import sqlite3
import threading
from contextlib import closing

import pytest

from reef import builder, index, maintenance
from reef.config import index_settings
from reef.maintenance import DONE, Startup
from reef.store import Store
from reef.worker import BUILD, MAINTAIN

WAIT = 30


def filled(path, names):
    store = Store(path)
    for name in names:
        rows = [{"id": i, "text": f"word{i}", "vector": [1.0, i]} for i in range(3)]
        schema = {"text": {"type": "string", "full_text_search": True}}
        store.submit(name, {"upsert_rows": rows, "schema": schema, "distance_metric": "cosine_distance"})
    return store


def change(path, sql, *values):
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(sql, values)


def looked_at(monkeypatch):
    seen, one = [], index._backfill_one

    def noted(store, name, *args):
        seen.append(name)
        return one(store, name, *args)

    monkeypatch.setattr(index, "_backfill_one", noted)
    return seen


def write_turns(store, monkeypatch):
    turns, turn = [], store.write_queue.turn

    def counted(*args, **options):
        turns.append(args)
        return turn(*args, **options)

    monkeypatch.setattr(store.write_queue, "turn", counted)
    return turns


def verified(store, name):
    with store.transaction() as db:
        return index.valid(db, store.info(db, name)) and index.verify(store, db, name) == []


def test_namespaces_with_nothing_to_do_take_no_write_lock(tmp_path, monkeypatch):
    store = filled(tmp_path / "x.db", [f"n{i}" for i in range(20)])
    seen, turns = looked_at(monkeypatch), write_turns(store, monkeypatch)
    index.backfill(store)
    assert seen == [] and turns == []
    assert index.backfill_left(store) == 0


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE index_meta SET changes=1 WHERE name=?",
        "UPDATE index_meta SET signature='other' WHERE name=?",
        "UPDATE index_meta SET version=4 WHERE name=?",
        "UPDATE index_meta SET version=8 WHERE name=?",
        "UPDATE index_meta SET version=-1 WHERE name=?",
        "DELETE FROM index_meta WHERE name=?",
    ],
)
def test_one_invalid_namespace_among_many_is_repaired(tmp_path, monkeypatch, damage):
    path = tmp_path / "x.db"
    names = [f"n{i}" for i in range(20)]
    filled(path, names)
    change(path, damage, "n7")
    store = Store(path)
    seen, startup = looked_at(monkeypatch), Startup(store)
    startup.start()
    try:
        assert startup.wait(WAIT) and startup.worker.wait_idle(WAIT)
        assert startup.state == DONE
    finally:
        startup.stop(WAIT)
    assert seen == ["n7"]
    assert all(verified(store, name) for name in names)


def test_records_of_a_finished_build_and_of_void_sets_are_cleaned_up(tmp_path, monkeypatch):
    path = tmp_path / "x.db"
    store = filled(path, "abc")
    change(path, "INSERT INTO index_builds(name,kind,target) VALUES('a','rebuild',x'00')")
    change(
        path,
        """INSERT INTO field_sets(name,kind,stored,field,state,target)
        VALUES('b','filters','text','text','building',x'00')""",
    )
    seen = looked_at(monkeypatch)
    index.backfill(store)
    assert seen == ["a", "b"]
    with store.transaction() as db:
        assert db.execute("SELECT * FROM index_builds").fetchall() == []
        assert db.execute("SELECT * FROM field_sets").fetchall() == []
    assert all(verified(store, name) for name in "abc")


class Jobs:
    """A worker that only notes what it is asked to do."""

    def __init__(self):
        self._jobs, self.asked = {BUILD: None}, set()

    def submit(self, kind, name="", delay=0.0):
        self.asked.add((kind, name))


def test_unfinished_sets_and_vector_maintenance_are_queued(tmp_path, monkeypatch):
    path = tmp_path / "x.db"
    store = filled(path, "abcd")
    monkeypatch.setattr(index_settings, "train_min", 4)
    monkeypatch.setattr(builder, "GROUP_ROWS", 1)
    store.worker = Jobs()
    store.submit("a", {"upsert_rows": [{"id": 9, "vector": [1.0, 2.0]}]})
    store.update_schema("b", {"text": {"type": "string", "full_text_search": {"case_sensitive": True}}})
    change(path, "INSERT INTO centroids VALUES('c','vector',1,1,4,?)", bytes(8))
    store.worker.asked.clear()
    seen = looked_at(monkeypatch)
    index.backfill(store)
    assert seen == []
    assert store.worker.asked == {(MAINTAIN, "a"), (BUILD, "b"), (MAINTAIN, "c")}


def test_a_namespace_that_cannot_be_judged_is_looked_at_alone(tmp_path, monkeypatch):
    path = tmp_path / "x.db"
    store = filled(path, "abc")
    with store.transaction() as db:
        schema = db.execute("SELECT schema_json FROM namespaces WHERE name='b'").fetchone()[0]
    change(path, "UPDATE namespaces SET schema_json='{' WHERE name='b'")
    change(path, "UPDATE index_meta SET changes=1 WHERE name='c'")
    seen = looked_at(monkeypatch)

    class Stop(threading.Event):
        def wait(self, timeout=None):
            assert index.backfill_left(store) == 1
            change(path, "UPDATE namespaces SET schema_json=? WHERE name='b'", schema)
            return self.is_set()

    index.backfill(store, Stop())
    assert seen == ["b", "c", "b"]
    assert all(verified(store, name) for name in "abc")
    assert json.loads(schema)["text"]


def test_a_stop_leaves_the_rest_for_the_next_start(tmp_path):
    store, stop = filled(tmp_path / "x.db", "abc"), threading.Event()
    stop.set()
    index.backfill(store, stop)
    assert index.backfill_left(store) == 3


def test_an_encrypted_namespace_is_passed_over(tmp_path, monkeypatch):
    path = tmp_path / "x.db"
    store = filled(path, "ab")
    change(path, "INSERT INTO layouts VALUES('a',1,'key',x'00')")
    change(path, "DELETE FROM index_meta WHERE name='a'")
    seen = looked_at(monkeypatch)
    index.backfill(store)
    assert seen == [] and index.backfill_left(store) == 0


def busy(*args):
    error = sqlite3.OperationalError("database is locked")
    error.sqlite_errorcode = sqlite3.SQLITE_BUSY
    raise error


def test_reclaiming_tries_again_when_the_database_is_busy(tmp_path, monkeypatch, caplog):
    answers, pauses = [busy, busy, lambda *args: 7], []
    monkeypatch.setattr(maintenance, "reclaim_steps", lambda *args: answers.pop(0)(*args))
    monkeypatch.setattr(maintenance.time, "sleep", pauses.append)
    with caplog.at_level("INFO"):
        assert maintenance.reclaim(tmp_path / "x.db", 5) == 7
    assert pauses == [1.0, 2.0]
    assert "Traceback" not in caplog.text


def test_reclaiming_gives_up_without_a_traceback(tmp_path, monkeypatch, caplog):
    pauses = []
    monkeypatch.setattr(maintenance, "reclaim_steps", busy)
    monkeypatch.setattr(maintenance.time, "sleep", pauses.append)
    assert maintenance.reclaim(tmp_path / "x.db", 5) == 0
    assert len(pauses) == maintenance.RECLAIM_ATTEMPTS - 1
    assert "gave up" in caplog.text and "Traceback" not in caplog.text


def test_only_one_call_waits_to_reclaim(tmp_path, monkeypatch):
    inner, pauses = [], []

    def another(pause):
        pauses.append(pause)
        if len(pauses) == 1:
            inner.append(maintenance.reclaim(tmp_path / "x.db", 5))

    monkeypatch.setattr(maintenance, "reclaim_steps", busy)
    monkeypatch.setattr(maintenance.time, "sleep", another)
    assert maintenance.reclaim(tmp_path / "x.db", 5) == 0
    assert inner == [0] and len(pauses) == maintenance.RECLAIM_ATTEMPTS - 1
