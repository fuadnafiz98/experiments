"""kill -9 in the middle of each kind of background index work, then a restart."""

import json
import random
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import verified, write

from reef import builder, index, ivf
from reef.index_meta import field_sets
from reef.maintenance import DONE, Startup
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store
from reef.worker import MAINTAIN, Worker

ROWS = 150
WAIT = 30
# Starts a server's background work and kills its own process at a certain step of it.
CHILD = """
import os
import signal
import sys

from reef import builder, index, ivf
from reef.maintenance import Startup
from reef.store import Store

path, work, point, number = sys.argv[1:]
builder.FIRST_WORK_MS = builder.MIN_WORK_MS = builder.MAX_WORK_MS = 0
builder.GROUP_ROWS = builder.CLEAR_ROWS = 10
index.settings.train_min, index.settings.migrate, ivf.MIN_DRAIN_ROWS = 32, 16, 1
places = {
    "build": (builder, "_step", lambda args: args[1]),
    "text options": (builder, "_step_sets", lambda args: args[1]),
    "drain": (ivf, "_migrate", lambda args: args[0]),
    # Nothing is written before the centroids are, and the drain begins once they are committed.
    "training": (ivf, "_kmeans" if point == "before-commit" else "_drain", None),
}
owner, name, database = places[work]
today, calls = getattr(owner, name), 0

def die():
    os.kill(os.getpid(), signal.SIGKILL)

def step(*args):
    global calls
    if name == "_drain":
        with args[0].transaction() as db:
            if db.execute("SELECT 1 FROM centroids").fetchone():
                die()
    result = today(*args)
    calls += 1
    if name != "_drain" and calls == int(number):
        if database and point == "after-commit":
            database(args).commit()
        die()
    return result

setattr(owner, name, step)
startup = Startup(Store(path))
startup.start()
startup.wait(20)
startup.worker.wait_idle(20)
print("missed the point")
"""
QUERIES = [
    {"rank_by": ["n", "desc"], "limit": 20, "filters": ["tag", "Eq", "a"]},
    {"aggregate_by": {"n": ["Count"]}, "filters": ["n", "Gte", 40]},
    {"aggregate_by": {"n": ["Count"]}, "group_by": ["tag"], "limit": 10},
    {"rank_by": ["body", "BM25", "reefs running"], "limit": 20},
    {"rank_by": ["body", "BM25", "Coral"], "limit": 20, "filters": ["tag", "Eq", "b"]},
    {"rank_by": ["id", "asc"], "limit": 100, "filters": ["body", "ContainsAllTokens", "reef"]},
    {"rank_by": ["v", "kNN", [0.1, 0.2, 0.3]], "limit": 10},
    {"rank_by": ["v", "ANN", [0.5, -0.2, 0.3]], "limit": 10, "filters": ["tag", "Eq", "c"]},
    {"rank_by": ["v", "ANN", [0.5, -0.2, 0.3]], "limit": 10},
]


def seed(path, work):
    """A database that still needs the work."""
    rng, store = random.Random(1), Store(path)
    words = "reef reefs Coral coral running run tide kelp".split()
    rows = [
        {
            "id": i,
            "n": i % 50,
            "tag": rng.choice("abc"),
            "body": " ".join(rng.choices(words, k=4)),
            "v": [rng.gauss(0, 1) for _ in range(3)],
        }
        for i in range(ROWS)
    ]
    body = {"type": "string", "full_text_search": True}
    schema = {"body": body, "v": {"type": "[3]f32", "ann": True}}
    write(
        store,
        "ns",
        {"schema": schema, "distance_metric": "euclidean_squared", "upsert_rows": rows},
    )
    if work == "build":
        with store.transaction(write=True) as db:
            index.drop(db, "ns")
    if work == "text options":
        store.worker = Worker(store, {builder.BUILD: None, MAINTAIN: None})
        write(store, "ns", {"schema": {"body": body | {"full_text_search": {"stemming": True}}}})
    return store


def answers(store):
    """Fail unless the index is consistent and every query answers like a scan of the documents."""
    assert verified(store, "ns") == []
    with store.transaction() as db:
        info, rows = store.info(db, "ns"), list(store.documents(db, "ns"))
        assert len(rows) == ROWS
        found = []
        for body in QUERIES:
            results = [
                search(source, json.loads(json.dumps(body)), info["schema"], info["metric"])[0]
                for source in (IndexedSource(store, db, info), ListSource(rows))
            ]
            assert results[0] == results[1], body
            found.append(results[0])
        return found


@pytest.mark.parametrize("point", ["before-commit", "after-commit"])
@pytest.mark.parametrize(
    ("work", "number"),
    [("build", 1), ("build", 6), ("drain", 1), ("drain", 4), ("training", 1)]
    + [("text options", 1), ("text options", 7)],
)
def test_a_killed_process_leaves_work_that_the_next_start_ends(
    tmp_path, monkeypatch, small, work, point, number
):
    monkeypatch.setenv("REEF_ANN_EXACT_BELOW", "0")
    monkeypatch.setenv("REEF_ANN_PROBES", "all")
    monkeypatch.setattr(builder, "GROUP_ROWS", 10)
    path = tmp_path / "x.db"
    with monkeypatch.context() as patch:
        patch.setattr(index.settings, "train_min", 10**6)
        seed(path, work)
    result = subprocess.run(
        [sys.executable, "-c", CHILD, str(path), work, point, str(number)],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=WAIT * 2,
        check=False,
    )
    assert result.returncode == -signal.SIGKILL, result.stdout + result.stderr
    store = Store(path)
    with store.transaction() as db:
        building = builder.read(db, "ns")
        waiting = builder.unfinished_sets(db, "ns")
        generations = {gen for (gen,) in db.execute("SELECT DISTINCT gen FROM ivf")}
        trained = db.execute("SELECT count(*) FROM centroids").fetchone()[0]
    # The process died where it should have.
    if work == "build":
        assert (building is not None and building.docs > 0) == (number > 1 or point == "after-commit")
    elif work == "text options":
        assert waiting
    elif work == "training":
        assert (trained, generations) == (int(point == "after-commit"), {0})
    else:
        assert trained == 1
        assert generations == ({0} if (number, point) == (1, "before-commit") else {0, 1})
    # Queries are right before anything is resumed, and after.
    before = answers(store)
    startup = Startup(store)
    startup.start()
    try:
        assert startup.wait(WAIT) and startup.worker.wait_idle(WAIT) and startup.state == DONE
    finally:
        startup.stop(WAIT)
    after = answers(store)
    if work != "text options":
        assert after == before
    with store.transaction() as db:
        info = store.info(db, "ns")
        assert index.current(db, info) and info["schema"]["body"] is not None
        assert not builder.unfinished_sets(db, "ns") and builder.read(db, "ns") is None
        assert len(field_sets(db, "ns")) == (work == "text options")
        assert {gen for (gen,) in db.execute("SELECT DISTINCT gen FROM ivf")} == {1}
        assert ivf.stored_count(db, "ns", "v") == ROWS
    # The same as with the index switched off.
    monkeypatch.setenv("REEF_INDEX", "0")
    with store.transaction() as db:
        info, rows = store.info(db, "ns"), list(store.documents(db, "ns"))
        for body, expected in zip(QUERIES, after, strict=True):
            scanned = search(
                ListSource(rows), json.loads(json.dumps(body)), info["schema"], info["metric"]
            )
            assert scanned[0] == expected, body
