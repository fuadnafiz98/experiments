"""What the removal of a deleted namespace costs the disk: pages, syncs under the write lock, checkpoints."""

import random
from contextlib import closing

import pytest
from conftest import verified

from reef import builder, index
from reef.store import Store
from reef.worker import DROP

OFF, NORMAL, FULL = 0, 1, 2
SCHEMA = {"text": {"type": "string", "full_text_search": True}, "tags": "[]string"}


def rare_words(count, seed=3):
    """Documents of words that are spread over all of them, so that no order of removal suits both trees."""
    rng = random.Random(seed)
    return [
        {
            "id": f"{number:05d}",
            "text": " ".join(f"word{rng.randrange(1500)}" for _ in range(40)),
            "tags": [f"tag{rng.randrange(300)}" for _ in range(3)],
        }
        for number in range(count)
    ]


def fill(store, name, documents):
    for at in range(0, len(documents), 500):
        store.submit(name, {"upsert_rows": documents[at : at + 500], "schema": SCHEMA})


def rows_left(store, name):
    with store.transaction() as db:
        return {
            table: count
            for table in (*builder.PRIMARY_KEYS, "docs")
            if (count := db.execute(f"SELECT count(*) FROM {table} WHERE name=?", (name,)).fetchone()[0])
        }


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr("reef.store.FIRST_DROP_SECONDS", 0)
    monkeypatch.setattr(index.settings, "drain_pause", 0)
    return Store(tmp_path / "test.db")


@pytest.fixture
def commits(store, monkeypatch):
    """(kind, synchronous, wal_autocheckpoint) of every write transaction."""
    seen, real = [], store._write_lock

    def write_lock(db):
        settings = [
            db.execute(f"PRAGMA {name}").fetchone()[0] for name in ("synchronous", "wal_autocheckpoint")
        ]
        seen.append((db.writer[1], *settings))
        return real(db)

    monkeypatch.setattr(store, "_write_lock", write_lock)
    return seen


def pages_written(store, monkeypatch, name):
    """Pages that the removal of a namespace writes to the log; an open reader keeps all of them there."""
    store.final_checkpoint()
    monkeypatch.setattr(store, "wal_limit", 0)
    log = store.path.with_name(store.path.name + "-wal")
    with closing(store._connect(False)) as reader:
        reader.execute("BEGIN")
        reader.execute("SELECT 1 FROM docs").fetchone()
        store.drop(name)
        size = log.stat().st_size
        page = reader.execute("PRAGMA page_size").fetchone()[0]
    return size // (page + 24)


def test_a_removal_writes_fewer_pages_than_it_removes_words(store, monkeypatch):
    monkeypatch.setattr(builder, "WINDOW_ROWS", 8000)
    for name in ("FIRST_WORK_MS", "MIN_WORK_MS", "MAX_WORK_MS"):
        monkeypatch.setattr(builder, name, 0.0001)
    monkeypatch.setattr(builder, "CLEAR_ROWS", 1000)
    fill(store, "ns", rare_words(2000))
    words = rows_left(store, "ns")["postings"]
    assert words > 70_000
    pages = pages_written(store, monkeypatch, "ns")
    assert rows_left(store, "ns") == {}
    assert pages < words / 3


@pytest.mark.parametrize("window", [1, 7, 400, 10**6])
def test_a_removal_in_windows_leaves_nothing_and_touches_no_other_namespace(store, monkeypatch, window):
    monkeypatch.setattr(builder, "WINDOW_ROWS", window)
    monkeypatch.setattr(builder, "CLEAR_ROWS", 50)
    odd = [
        {"id": f"odd-{n}", "text": "same same", "tags": ["a\0b", "é\ud7ff", "", "same"]}
        for n in range(150)
    ]
    fill(store, "ns", [*rare_words(60), *odd])
    fill(store, "other", [*rare_words(60, seed=4), *odd])
    before = rows_left(store, "other")
    store.drop("ns")
    assert rows_left(store, "ns") == {}
    assert rows_left(store, "other") == before
    assert verified(store, "other") == []


def test_only_the_steps_after_the_answer_leave_the_sync_to_the_checkpoint(store, commits):
    fill(store, "ns", rare_words(300))
    commits.clear()
    store.drop("ns")
    kinds = {kind for kind, *_ in commits}
    assert kinds == {DROP} and len(commits) > 1
    assert commits[0][1] == FULL
    assert {synchronous for _, synchronous, _ in commits[1:]} == {NORMAL}


def test_other_writers_leave_the_checkpoint_to_the_removal(store, commits, monkeypatch):
    fill(store, "ns", rare_words(1000))
    fill(store, "other", rare_words(1))
    real, inside = builder._remove_dropped, []

    def writes_between(db, name, until):
        inside.append(store.copying_log)
        return real(db, name, until)

    monkeypatch.setattr(builder, "_remove_dropped", writes_between)
    monkeypatch.setattr(
        "reef.builder.time.sleep",
        lambda _: store.submit("other", {"upsert_rows": [{"id": "x", "text": "y"}]}),
    )
    monkeypatch.setattr("reef.store.shares_commit", lambda body: False)
    commits.clear()
    store.drop("ns")
    meanwhile = [limit for kind, _, limit in commits if kind != DROP]
    assert meanwhile and set(meanwhile) == {0}
    commits.clear()
    store.submit("other", {"upsert_rows": [{"id": "z"}]})
    assert commits[0][2] == 1000
    assert not store.copying_log


def test_a_removal_that_fails_gives_the_checkpoint_back(store, monkeypatch):
    fill(store, "ns", rare_words(300))

    def fail(db, name, until):
        raise RuntimeError("planted")

    store.worker = type("Collector", (), {"_jobs": {DROP: None}, "submit": lambda *_: None})()
    store.drop("ns")
    with monkeypatch.context() as planted:
        planted.setattr(builder, "_remove_dropped", fail)
        planted.setattr(builder, "WINDOW_ROWS", 10**6)
        with pytest.raises(RuntimeError, match="planted"):
            builder.finish_drop(store, "ns")
    assert not store.copying_log
    assert builder.finish_drop(store, "ns") is True


def test_a_name_used_again_between_two_steps_keeps_its_rows(store, monkeypatch):
    """The words of a window are read before the step that deletes them; the name may be new by then."""
    monkeypatch.setattr(builder, "WINDOW_ROWS", 500)
    fill(store, "ns", rare_words(200))
    store.worker = type("Collector", (), {"_jobs": {DROP: None}, "submit": lambda *_: None})()
    store.drop("ns")
    real, fresh = builder._Windows.read, rare_words(200)

    def read_then_lose_the_race(self):
        real(self)
        monkeypatch.setattr(builder._Windows, "read", real)
        fill(store, "ns", fresh)

    monkeypatch.setattr(builder._Windows, "read", read_then_lose_the_race)
    assert builder.finish_drop(store, "ns") is True
    store.worker = None
    with store.transaction() as db:
        assert len(list(store.documents(db, "ns"))) == len(fresh)
    assert verified(store, "ns") == []


@pytest.mark.parametrize(("others", "awaited"), [(False, False), (True, False), (True, True)])
def test_a_removal_rests_longer_while_others_write(store, monkeypatch, others, awaited):
    """It does not if somebody waits for the name."""
    monkeypatch.setattr(builder, "OTHER_WRITERS_SECONDS", 60 if others else 0)
    monkeypatch.setattr(index.settings, "drain_pause", 0.02)
    fill(store, "ns", rare_words(1000))
    rests, held, real = [], [], builder.next_size
    monkeypatch.setattr("reef.builder.time.sleep", rests.append)
    monkeypatch.setattr(builder, "next_size", lambda *a, **k: held.append(a[2]) or real(*a, **k))
    store.worker = type("Collector", (), {"_jobs": {DROP: None}, "submit": lambda *_: None})()
    store.drop("ns")
    if awaited:
        store.finish_drop("ns")
    else:
        builder.finish_drop(store, "ns")
    assert rows_left(store, "ns") == {}
    assert held and len(rests) == len(held)
    share = [rest / step for rest, step in zip(rests, held, strict=True)]
    if others and not awaited:
        assert all(
            rest >= min(builder.REST_SHARE * step, 0.5) for rest, step in zip(rests, held, strict=True)
        )
    else:
        assert max(share) <= 1 and max(rests) <= 0.02
