import random
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import contextmanager

import pytest

import reef.store as store_module
from reef import index
from reef.store import Store


def row(number, **attributes):
    return {"id": number, "text": f"word{number}", **attributes}


def add(number, **attributes):
    return {
        "upsert_rows": [row(number, **attributes)],
        "schema": {"text": {"type": "string", "full_text_search": True}},
    }


def rows(store, name):
    with store.transaction() as db:
        return {document["id"]: document for document in store.documents(db, name)}


def verified(store, name):
    with store.transaction() as db:
        return index.verify(store, db, name) == []


def commits(store, monkeypatch):
    """Count the commits of write transactions."""
    ended = []

    class Counted(store_module._Connection):
        def __exit__(self, kind, value, traceback):
            inside = self.in_transaction and self.total_changes
            result = super().__exit__(kind, value, traceback)
            if kind is None and inside:
                ended.append(self)
            return result

    monkeypatch.setattr(store_module, "_Connection", Counted)
    return ended


def together(store, requests):
    """Send (name, body) requests that all wait while another write runs; return their answers."""
    answers = [None] * len(requests)

    def send(place, name, body):
        try:
            answers[place] = store.submit(name, body)
        except Exception as error:
            answers[place] = error

    threads = []
    with store.transaction(write=True):
        for place, request in enumerate(requests):
            threads.append(threading.Thread(target=send, args=(place, *request)))
            threads[-1].start()
            while waiting(store) <= place:
                time.sleep(0.001)
    for thread in threads:
        thread.join(30)
        assert not thread.is_alive()
    return answers


def waiting(store):
    with store.write_queue._lock:
        return len(store.write_queue._waiting)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "GROUP_SECONDS", 30)
    return Store(tmp_path / "reef.db")


def test_writes_that_wait_share_one_commit(store, monkeypatch):
    ended = commits(store, monkeypatch)
    answers = together(store, [(f"ns{i % 3}", add(i)) for i in range(9)])
    assert [answer["rows_upserted"] for answer in answers] == [1] * 9
    assert len(ended) == 1
    assert [set(rows(store, f"ns{i}")) for i in range(3)] == [{0, 3, 6}, {1, 4, 7}, {2, 5, 8}]
    assert all(verified(store, f"ns{i}") for i in range(3))


def test_a_group_ends_after_its_time(store, monkeypatch):
    monkeypatch.setattr(store_module, "GROUP_SECONDS", 0)
    ended = commits(store, monkeypatch)
    together(store, [("ns", add(i)) for i in range(4)])
    assert len(ended) == 4


def test_large_and_filter_writes_stay_alone(store, monkeypatch):
    store.submit("ns", add(1))
    ended = commits(store, monkeypatch)
    many = {"upsert_rows": [row(100 + i) for i in range(store_module.GROUP_DOCUMENTS + 1)]}
    by_filter = {"delete_by_filter": ["id", "Eq", 1]}
    together(store, [("ns", add(2)), ("ns", many), ("ns", add(3)), ("ns", by_filter), ("ns", add(4))])
    assert len(ended) == 5
    assert set(rows(store, "ns")) >= {2, 3, 4} and 1 not in rows(store, "ns")


def test_a_refused_write_takes_back_only_its_own_rows(store):
    bad = {"upsert_rows": [row(2), {"id": 3, "text": 5}]}
    missing = {"deletes": [1]}
    first, refused, absent, last = together(
        store, [("ns", add(1)), ("ns", bad), ("absent", missing), ("ns", add(4))]
    )
    assert first["rows_upserted"] == last["rows_upserted"] == 1
    assert isinstance(refused, ValueError) and isinstance(absent, store_module.Missing)
    assert set(rows(store, "ns")) == {1, 4}
    assert verified(store, "ns")


def test_conditions_see_the_writes_before_them_in_the_group(store):
    def newer(version):
        body = {"upsert_rows": [row(1, version=version)]}
        return "ns", body | {"upsert_condition": ["version", "Lt", {"$ref_new": "version"}]}

    answers = together(store, [newer(5), newer(3), newer(7), newer(6)])
    assert [answer["rows_upserted"] for answer in answers] == [1, 0, 1, 0]
    assert rows(store, "ns")[1]["version"] == 7


def test_nothing_is_answered_before_the_commit_and_a_failed_one_is_answered_to_all(store, monkeypatch):
    store.submit("ns", add(1))

    class Failing(store_module._Connection):
        def __exit__(self, kind, value, traceback):
            if kind is None and self.total_changes:
                self.rollback()
                error = sqlite3.OperationalError("database or disk is full")
                error.sqlite_errorcode = sqlite3.SQLITE_FULL
                raise error
            return super().__exit__(kind, value, traceback)

    real = store_module._Connection
    monkeypatch.setattr(store_module, "_Connection", Failing)
    answers = together(store, [("ns", add(i)) for i in (2, 3, 4)])
    assert [type(answer) for answer in answers] == [sqlite3.OperationalError] * 3
    assert len(set(map(id, answers))) == 3
    assert all(store_module.is_full(answer) for answer in answers)
    monkeypatch.setattr(store_module, "_Connection", real)
    assert set(rows(store, "ns")) == {1}
    store.submit("ns", add(5))
    assert verified(store, "ns")


def test_a_transaction_that_sqlite_ended_fails_the_whole_group(store, monkeypatch):
    write = Store.write

    def breaking(self, db, name, body, **options):
        result = write(self, db, name, body, **options)
        if body["upsert_rows"][0]["id"] == 3:
            db.rollback()
            raise sqlite3.OperationalError("disk I/O error")
        return result

    monkeypatch.setattr(Store, "write", breaking)
    answers = together(store, [("ns", add(i)) for i in (1, 2, 3, 4)])
    assert [type(answer) for answer in answers[:3]] == [sqlite3.OperationalError] * 3
    assert answers[3]["rows_upserted"] == 1
    assert set(rows(store, "ns")) == {4}
    assert store.write_queue.writer is None


def test_a_writer_that_gives_up_leaves_the_group_to_the_others(store):
    store.write_queue.wait = 0.05
    release, entered = threading.Event(), threading.Event()

    def hold():
        with store.transaction(write=True):
            entered.set()
            release.wait(30)

    holder = threading.Thread(target=hold)
    holder.start()
    entered.wait(30)
    with pytest.raises(store_module.WriteBusy):
        store.submit("ns", add(1))
    release.set()
    holder.join(30)
    assert store.submit("ns", add(2))["rows_upserted"] == 1
    assert set(rows(store, "ns")) == {2}


@pytest.mark.parametrize("seed", range(4))
def test_random_groups_equal_the_same_writes_one_by_one(tmp_path, monkeypatch, seed):
    rng = random.Random(seed)
    monkeypatch.setenv("REEF_FILTER_WRITES", "locked")
    monkeypatch.setattr(store_module, "GROUP_SECONDS", rng.choice((0.002, 0.01, 30)))
    store, order, lock = Store(tmp_path / "a.db"), [], threading.Lock()
    real = Store.write

    def recorded(self, db, name, body, **options):
        if self is store:
            order.append((name, body))
        return real(self, db, name, body, **options)

    monkeypatch.setattr(Store, "write", recorded)
    answers = {}

    def client(number):
        mine = random.Random(f"{seed}-{number}")
        for step in range(25):
            name, key = f"ns{mine.randrange(3)}", mine.randrange(12)
            body = mine.choice(
                (
                    add(key, step=step),
                    add(key, step=step),
                    {"deletes": [key]},
                    {"patch_rows": [{"id": key, "step": step}]},
                    {"upsert_rows": [{"id": key, "text": 7}]},
                    {"delete_by_filter": ["step", "Lt", step // 2]},
                    {"upsert_rows": [row(100 + i, step=step) for i in range(15)]},
                )
            )
            try:
                answer = dict(store.submit(name, body), performance=None)
            except Exception as error:
                answer = str(error)
            with lock:
                answers[id(body)] = body, answer

    threads = [threading.Thread(target=client, args=(number,)) for number in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
        assert not thread.is_alive()
    alone = Store(tmp_path / "b.db")
    for name, body in order:
        try:
            answer = dict(alone.submit(name, body), performance=None)
        except Exception as error:
            answer = str(error)
        assert answers[id(body)][1] == answer
    for name in ("ns0", "ns1", "ns2"):
        assert rows(store, name) == rows(alone, name)
        assert verified(store, name)


CRASH = """
import os, signal, sys, threading, time
import reef.store as store_module
from reef.store import Store

store_module.GROUP_SECONDS = 30
path, place, last = sys.argv[1], sys.argv[2], int(sys.argv[3])

class Dying(store_module._Connection):
    def execute(self, sql, *args):
        done = super().execute(sql, *args)
        if place == "savepoint" and sql.startswith("RELEASE"):
            Dying.left -= 1
            if not Dying.left:
                os.kill(os.getpid(), signal.SIGKILL)
        return done

    def __exit__(self, kind, value, traceback):
        changed = self.total_changes
        ended = super().__exit__(kind, value, traceback)
        if place == "commit" and changed:
            os.kill(os.getpid(), signal.SIGKILL)
        return ended

Dying.left = last
store = Store(path)
store.submit("ns", {"upsert_rows": [{"id": 0}]})
def send(i):
    store.submit("ns", {"upsert_rows": [{"id": i}]})
    print("acknowledged", i, flush=True)
with store.transaction(write=True) as db:
    for i in range(1, 5):
        threading.Thread(target=send, args=(i,)).start()
        while len(store.write_queue._waiting) < i:
            time.sleep(0.001)
    store_module._Connection = Dying
"""


@pytest.mark.parametrize(
    ("place", "last", "kept"),
    [
        ("savepoint", 1, {0}),
        ("savepoint", 3, {0}),
        ("savepoint", 4, {0}),
        ("commit", 0, {0, 1, 2, 3, 4}),
    ],
)
def test_a_kill_keeps_the_whole_group_or_nothing_of_it(tmp_path, place, last, kept):
    path = tmp_path / "reef.db"
    command = [sys.executable, "-c", CRASH, str(path), place, str(last)]
    ended = subprocess.run(command, capture_output=True, text=True, timeout=60, check=False)
    assert ended.returncode == -signal.SIGKILL, ended.stderr
    assert "acknowledged" not in ended.stdout
    store = Store(path)
    assert set(rows(store, "ns")) == kept
    assert verified(store, "ns")


def test_an_interrupted_waiter_ends_the_group_that_it_got(store, monkeypatch):
    real = store_module.Ticket.wait
    calls = []

    def interrupted(self, seconds):
        got = real(self, seconds)
        calls.append(self)
        if len(calls) == 2:
            raise KeyboardInterrupt
        return got

    monkeypatch.setattr(store_module.Ticket, "wait", interrupted)
    caught = []

    @contextmanager
    def catching():
        try:
            yield
        except KeyboardInterrupt:
            caught.append(True)

    submit = store.submit

    def guarded(name, body):
        with catching():
            return submit(name, body)

    monkeypatch.setattr(store, "submit", guarded)
    answers = together(store, [("ns", add(1)), ("ns", add(2)), ("ns", add(3))])
    assert caught == [True]
    assert [answer and answer["rows_upserted"] for answer in answers] == [1, None, 1]
    assert set(rows(store, "ns")) == {1, 3}
