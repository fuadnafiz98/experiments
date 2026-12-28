"""Vector columns kept in memory, and vector searches that read no documents before the page.

The oracle of a cached answer is the same request in the same snapshot with the cache switched off.
"""

import copy
import itertools
import json
import random
import sqlite3
import threading
import time
import tracemalloc
from contextlib import closing

import numpy as np
import pytest
from conftest import API_KEY, open_store, settle, verified, write
from fastapi.testclient import TestClient

from reef import ann, api, bodies, index, ivf, readers, source, vector_cache
from reef.config import index_settings
from reef.deadline import QueryTimeout, query_deadline
from reef.index_meta import state_stamp
from reef.models import search
from reef.ranking import dense_distances
from reef.source import IndexedSource, ListSource
from reef.store import Plan, Store

ALL = frozenset({"vector-cache", "vector-stubs", "vector-membership"})
SCHEMA = {
    "id": "uint",
    "v": {"type": "[4]f32", "ann": True},
    "cat": "uint",
    "text": "string",
}
TWO_COLUMNS = SCHEMA | {"w": {"type": "[4]i8", "ann": True}}
NEAR = {"rank_by": ["v", "kNN", [1, 2, 3, 4]], "top_k": 5}


def create(path, metric="cosine_distance", schema=SCHEMA):
    store = Store(path)
    write(store, "ns", {"schema": schema, "distance_metric": metric, "create_namespace": True})
    return store


def rows(rng, keys, columns="v"):
    """Return documents of small integer vectors, many of them equal, in each of the `columns`."""
    return [
        {
            "id": key,
            "cat": rng.randrange(6),
            "text": rng.choice(["a", "b"]),
        }
        | {column: [rng.randint(-2, 2) for _ in range(4)] for column in columns}
        for key in keys
    ]


def answer(store, db, body, disabled=frozenset(), name="ns"):
    """Return (response or error, documents and bytes billed) of one query in a snapshot."""
    info = store.info(db, name)
    before, index_settings.disabled = index_settings.disabled, disabled
    try:
        found = IndexedSource(store, db, info)
        try:
            text = json.dumps(search(found, copy.deepcopy(body), info["schema"], info["metric"])[0])
        except ValueError as error:
            text = str(error)
        return text, found.examined, found.size
    finally:
        index_settings.disabled = before


def cached(store, column="v", name="ns"):
    """Return the stored vector_cache.Column, or None."""
    return vector_cache._of(store).get((name, column))


def read(store, body=NEAR):
    with store.transaction() as db:
        return answer(store, db, body)


@pytest.fixture
def statements(monkeypatch):
    """Collect the statements of all later read transactions."""
    seen = []
    connect = Store._connect

    def traced(self, write):
        db = connect(self, write)
        if not write:
            db.set_trace_callback(seen.append)
        return db

    monkeypatch.setattr(Store, "_connect", traced)
    return seen


@pytest.mark.parametrize("kind", ["f16", "f32", "i8"])
@pytest.mark.parametrize("metric", ["cosine_distance", "euclidean_squared"])
@pytest.mark.parametrize("dims", [3, 64, 129, 513])
def test_a_distance_does_not_depend_on_the_other_rows(kind, metric, dims):
    """Check distances bit for bit, because the planner cuts ties by distances computed in batches."""
    rng = np.random.default_rng([dims, len(kind), len(metric)])
    element = {"f16": np.float16, "f32": np.float32, "i8": np.int8}[kind]
    data = (rng.normal(size=(300, dims)) * (20 if kind == "i8" else 1)).astype(element)
    data[::17] = 0
    matrix, query = data.astype(np.float64), rng.normal(size=dims)
    whole = dense_distances(matrix, query, metric)
    for _ in range(10):
        cuts = [0, *sorted(rng.integers(0, 301, size=6).tolist()), 300]
        parts = [dense_distances(matrix[a:b], query, metric) for a, b in zip(cuts, cuts[1:])]
        assert np.concatenate(parts).tobytes() == whole.tobytes()


def test_a_view_is_the_column_with_its_changes():
    rng = random.Random(3)
    for _ in range(300):
        names = [str(number) for number in range(30)]
        before = {key: np.float32([rng.random(), 1]) for key in names if rng.random() < 0.5}
        after = {key: np.float32([rng.random(), 2]) for key in names if rng.random() < 0.5}
        changed = {key: after.get(key) for key in names}
        for key in before.keys() & after.keys():
            if rng.random() < 0.5:
                after[key] = before[key]
                del changed[key]
        keys = sorted(before)
        matrix = np.array([before[key] for key in keys], dtype=np.float32).reshape(-1, 2)
        view = vector_cache.View(vector_cache.Column(b"", 1, keys, matrix), changed)
        wanted = np.array([after[key] for key in sorted(after)], dtype=np.float32).reshape(-1, 2)
        assert view.keys == sorted(after)
        distances = dense_distances(wanted.astype(np.float64), np.array([1.0, 2.0]), "cosine_distance")
        assert view.distances(np.array([1.0, 2.0]), "cosine_distance").tolist() == distances.tolist()
        stored = view.stored(7)
        assert stored.keys == sorted(after) and stored.matrix.tolist() == wanted.tolist()
        found = view.vectors([*names, "absent"])
        assert {key: vector.tolist() for key, vector in found.items()} == {
            key: vector.tolist() for key, vector in after.items()
        }


def random_query(rng):
    column = rng.choice("vw")
    body = {
        "rank_by": [column, rng.choice(["ANN", "kNN"]), [rng.randint(-2, 2) for _ in range(4)]],
        "top_k": rng.choice([1, 3, 10, 100]),
        "include_attributes": rng.choice([True, False, ["cat"], ["v"], ["w", "text"]]),
    }
    if rng.random() < 0.3:
        body["offset"] = rng.choice([1, 5, 200])
    if rng.random() < 0.6:
        body["filters"] = rng.choice(
            [
                ["cat", "Eq", rng.randrange(7)],
                ["cat", "In", [0, 1, 2, 3, 4]],
                ["cat", "NotEq", 1],
                ["Not", ["text", "Eq", "a"]],
                ["cat", "Gte", 0],
                ["And", [["cat", "Lt", 5], ["text", "Glob", "a*"]]],
                ["Or", [["cat", "Eq", 2], ["text", "Glob", "b*"]]],
            ]
        )
    if rng.random() < 0.15:
        body = {"queries": [body, body | {"top_k": 7}], "rerank_by": ["RRF"], "limit": 5}
    elif rng.random() < 0.15:
        body["compute_attributes"] = {"d": ["v", "VectorDist", [1, 0, 0, 0]]}
    return body


def lose_vectors(store, db, keys):
    """Store documents without their vector `w`, which no request can do."""
    info = store.info(db, "ns")
    layout = info["schema"], info["metric"]
    changed = {row["id"]: row | {"w": None} for row in store.documents(db, "ns") if row["id"] in keys}
    store._persist(db, "ns", info, Plan(layout, *layout, changed, [], {}, True))


def change(rng, store):
    """Make one random write or maintenance step; return the store to go on with."""
    step = rng.choice(
        ["upsert"] * 4 + ["patch", "null", "null", "delete", "delete", "filter"] + ["rare"]
    )
    keys = rng.sample(range(80), rng.choice([1, 1, 3, 20]))
    if step == "upsert":
        write(store, "ns", {"upsert_rows": rows(rng, keys, "vw")})
    elif step == "patch":
        write(store, "ns", {"patch_rows": [{"id": key, "cat": rng.randrange(6)} for key in keys]})
    elif step == "null":
        with store.transaction(write=True) as db:
            lose_vectors(store, db, keys)
    elif step == "delete":
        write(store, "ns", {"deletes": keys})
    elif step == "filter":
        write(store, "ns", {"delete_by_filter": ["And", [["cat", "Eq", 3], ["id", "Lt", 40]]]})
    else:
        step = rng.choice(["rebuild", "upgrade", "reopen", "recreate", "branch"])
        if step == "reopen":
            return Store(store.path)
        with store.transaction(write=True) as db:
            if step == "rebuild":
                index.rebuild(store, db, "ns")
            elif step == "upgrade":
                index.upgrade(store, db, "ns")
            elif step == "recreate":
                db.execute("DELETE FROM namespaces WHERE name='ns'")
                body = {"schema": TWO_COLUMNS, "distance_metric": "cosine_distance"}
                store.write(db, "ns", body | {"upsert_rows": rows(rng, range(30), "vw")})
            else:
                db.execute("DELETE FROM namespaces WHERE name='copy'")
                store.write(db, "copy", {"branch_from_namespace": "ns"})
                store.write(db, "copy", {"upsert_rows": rows(rng, keys, "vw")})
    return store


@pytest.mark.parametrize("seed", range(6))
def test_answers_with_and_without_the_cache_agree(tmp_path, monkeypatch, small, seed):
    """Check answers while old snapshots stay open and a namespace changes or is recreated."""
    rng = random.Random(seed)
    monkeypatch.setattr(ivf, "LOG_ROWS", rng.choice([4, 40, 100_000]))
    monkeypatch.setattr(vector_cache, "CHANGED_SHARE", rng.choice([0, 0.1, 1]))
    monkeypatch.setattr(vector_cache, "RELOAD_SHARE", rng.choice([0.1, 1, 10]))
    monkeypatch.setattr(vector_cache, "SCORE_ROWS", rng.choice([1, 7, 512]))
    monkeypatch.setattr(index.settings, "filter_budget", rng.choice([5, 40, 20_000]))
    monkeypatch.setattr(index.settings, "attribute_cap", rng.choice([0, 1024]))
    monkeypatch.setattr(ann, "MIN_FETCH_CHUNK", rng.choice([1, 3, 256]))
    monkeypatch.setattr(ann, "KEY_BATCH", rng.choice([2, 1000]))
    store = create(tmp_path / "x.db", schema=TWO_COLUMNS)
    write(store, "ns", {"upsert_rows": rows(rng, range(60), "vw")})
    write(store, "copy", {"branch_from_namespace": "ns"})
    snapshots, hits = [], 0
    for _ in range(120):
        store = change(rng, store)
        if rng.random() < 0.3:
            opened = store.transaction()
            snapshots.append((store, opened, opened.__enter__()))
        if len(snapshots) > 3:
            snapshots.pop(rng.randrange(4))[1].__exit__(None, None, None)
        latest = store.transaction()
        with latest as db:
            for owner, _, seen in rng.sample([*snapshots, (store, latest, db)], 1) + [(store, None, db)]:
                body, name = random_query(rng), rng.choice(["ns", "ns", "copy"])
                found = answer(owner, seen, body, name=name)
                hits += cached(owner, "w", name) is not None
                assert found == answer(owner, seen, body, {"vector-cache"}, name), body
                today = answer(owner, seen, body, ALL, name)
                assert found == today, body
    for _, opened, _ in snapshots:
        opened.__exit__(None, None, None)
    assert hits > 40
    assert verified(store, "ns") == verified(store, "copy") == []


def test_answers_agree_while_other_threads_write(tmp_path, monkeypatch):
    monkeypatch.setattr(ivf, "LOG_ROWS", 60)
    store = create(tmp_path / "x.db")
    write(store, "ns", {"upsert_rows": rows(random.Random(0), range(200))})
    stop, faults, compared = threading.Event(), [], []

    def writer(seed):
        rng = random.Random(seed)
        while not stop.is_set():
            keys = rng.sample(range(250), 3)
            body = {"deletes": keys} if rng.random() < 0.3 else {"upsert_rows": rows(rng, keys)}
            write(store, "ns", body)

    def reader(seed):
        rng = random.Random(seed)
        while not stop.is_set():
            body = {"rank_by": ["v", "kNN", [rng.randint(-2, 2) for _ in range(4)]], "top_k": 20}
            with store.transaction() as db:
                found = json.loads(answer(store, db, body)[0])["rows"]
                info = store.info(db, "ns")
                documents = ListSource(list(store.documents(db, "ns")))
                wanted = search(documents, body, info["schema"], info["metric"])[0]["rows"]
            compared.append(1)
            if found != wanted:
                faults.append((seed, body, found, wanted))
                stop.set()

    threads = [threading.Thread(target=writer, args=(seed,)) for seed in range(2)]
    threads += [threading.Thread(target=reader, args=(seed,)) for seed in range(10, 13)]
    for thread in threads:
        thread.start()
    time.sleep(3)
    stop.set()
    for thread in threads:
        thread.join()
    assert not faults and len(compared) > 20 and cached(store) is not None


def test_one_deleted_document_does_not_cost_the_column(tmp_path, statements):
    store = create(tmp_path / "x.db")
    rng = random.Random(1)
    write(store, "ns", {"upsert_rows": [row | {"v": [1, 2, 3, 4]} for row in rows(rng, range(10_000))]})
    first = json.loads(read(store)[0])["rows"]
    column = cached(store)
    assert [row["id"] for row in first] == [0, 1, 2, 3, 4] and len(column.keys) == 10_000
    write(store, "ns", {"deletes": [2]})
    statements.clear()
    assert [row["id"] for row in json.loads(read(store)[0])["rows"]] == [0, 1, 3, 4, 5]
    assert cached(store) is column
    write(store, "ns", {"upsert_rows": [{"id": 2, "v": [1, 2, 3, 4]}]})
    assert [row["id"] for row in json.loads(read(store)[0])["rows"]] == [0, 1, 2, 3, 4]
    assert cached(store) is column
    assert not [sql for sql in statements if "FROM vectors" in sql and "key IN" not in sql]


@pytest.mark.parametrize("body_format", bodies.FORMATS)
def test_only_vectors_that_changed_are_logged_and_placed_again(tmp_path, body_format):
    store = open_store(tmp_path / "x.db", body_format)
    kind = {"type": "[4]f16", "ann": True}
    first = [{"id": n, "a": [n, 1, 0, 0], "b": [0, n, 1, 0], "text": "x"} for n in range(40)]
    schema = {"a": kind, "b": kind}
    write(store, "ns", {"schema": schema, "distance_metric": "cosine_distance", "upsert_rows": first})

    def logged(changed, field="upsert_rows"):
        with store.transaction(write=True) as db:
            db.execute("DELETE FROM vector_changes")
        write(store, "ns", {field: changed})
        assert verified(store, "ns") == []
        with store.transaction() as db:
            return {tuple(row) for row in db.execute("SELECT col,key FROM vector_changes")}

    assert logged([row | {"text": "y"} for row in first[:5]]) == set()
    assert logged([row | {"b": [9, 9, 9, 9]} for row in first[:2]]) == {("b", "0"), ("b", "1")}
    assert logged([first[4] | {"a": [7, 7, 7, 7]}]) == {("a", "4")}


@pytest.mark.parametrize("body_format", bodies.FORMATS)
def test_many_changes_are_stored_with_the_column(tmp_path, body_format):
    store = open_store(tmp_path / "x.db", body_format)
    create(store.path)
    write(store, "ns", {"upsert_rows": rows(random.Random(1), range(1000))})
    read(store)
    before = cached(store)
    write(store, "ns", {"deletes": [*range(100)]})
    read(store)
    after = cached(store)
    assert after.revision > before.revision and len(after.keys) < len(before.keys)
    with store.transaction() as db:
        stored = db.execute(bodies.resolved(db, ivf.SCAN), ("ns", "v")).fetchall()
    assert [(key, vector.tobytes()) for key, vector in zip(after.keys, after.matrix)] == [
        tuple(row) for row in stored
    ]


def test_a_snapshot_older_than_the_column_reads_its_own_vectors(tmp_path):
    store = create(tmp_path / "x.db")
    write(store, "ns", {"upsert_rows": rows(random.Random(1), range(100))})
    with store.transaction() as old:
        wanted = answer(store, old, NEAR, ALL)
        write(store, "ns", {"deletes": [*range(50)]})
        read(store)
        column = cached(store)
        assert answer(store, old, NEAR) == wanted
        assert cached(store) is column


def test_a_cut_log_makes_an_older_column_useless(tmp_path, monkeypatch):
    monkeypatch.setattr(ivf, "LOG_ROWS", 20)
    monkeypatch.setattr(ivf, "MIN_DRAIN_ROWS", 3)
    monkeypatch.setattr(ivf, "DRAIN_ROWS", 3)
    monkeypatch.setattr(vector_cache, "RELOAD_SHARE", 10)
    store = create(tmp_path / "x.db")
    rng = random.Random(1)
    write(store, "ns", {"upsert_rows": [row | {"v": [1, 2, 3, 4]} for row in rows(rng, range(15))]})
    read(store)
    before = cached(store)
    write(store, "ns", {"deletes": [1]})
    for key in range(100, 130):
        write(store, "ns", {"upsert_rows": rows(rng, [key])})
    with store.transaction() as db:
        logged = db.execute("SELECT min(rev),count(*) FROM vector_changes WHERE col='v'").fetchone()
        floor = db.execute("SELECT rev FROM vector_change_floor WHERE col='v'").fetchone()[0]
        assert before.revision < floor < logged[0] and logged[1] <= 21
        assert answer(store, db, NEAR) == answer(store, db, NEAR, ALL)
    assert cached(store).revision > floor


def test_a_cut_stops_when_the_namespace_was_recreated(tmp_path, monkeypatch):
    """Check a recreated namespace, whose revisions start again below the floor with a complete log."""
    monkeypatch.setattr(ivf, "LOG_ROWS", 10)
    monkeypatch.setattr(ivf, "MIN_DRAIN_ROWS", 1)
    monkeypatch.setattr(ivf, "DRAIN_ROWS", 1)
    monkeypatch.setattr(ivf, "maintain", lambda *args: None)
    monkeypatch.setattr(index, "maintain", lambda *args: None)
    store = create(tmp_path / "x.db")
    write(store, "ns", {"upsert_rows": rows(random.Random(1), range(30))})
    write(store, "ns", {"upsert_rows": rows(random.Random(2), range(30))})
    recreated = []

    def recreate(held):
        if not recreated:
            recreated.append(1)
            with store.transaction(write=True) as db:
                db.execute("DELETE FROM namespaces WHERE name='ns'")
                body = {"schema": SCHEMA, "distance_metric": "cosine_distance"}
                store.write(db, "ns", body | {"upsert_rows": [{"id": 1, "v": [1, 1, 1, 1]}]})

    monkeypatch.setattr(ivf, "_pause_between_chunks", recreate)
    ivf._cut_log(store, "ns", "v", None)
    with store.transaction() as db:
        assert recreated and db.execute("SELECT count(*) FROM vector_changes").fetchone()[0] == 1


def test_the_worker_cuts_the_log(client, monkeypatch):
    monkeypatch.setattr(ivf, "LOG_ROWS", 20)
    for start in range(0, 60, 10):
        body = {"schema": SCHEMA, "distance_metric": "cosine_distance"}
        body["upsert_rows"] = [{"id": key, "v": [1, 2, 3, key]} for key in range(start, start + 10)]
        assert client.post("/v2/namespaces/ns", json=body).is_success
        settle(client)
    with client.app.state.startup.store.transaction() as db:
        assert db.execute("SELECT count(*) FROM vector_changes").fetchone()[0] <= 20


def test_the_log_is_read_and_cut_by_its_key(tmp_path):
    store = create(tmp_path / "x.db")
    with store.transaction() as db:
        for condition, params in (
            ("rev>? AND rev<=?", (1, 2)),
            ("(rev,key)<(?,?)", (1, "a")),
            ("rev<=?", (1,)),
        ):
            sql = (
                f"EXPLAIN QUERY PLAN SELECT 1 FROM vector_changes WHERE name=? AND col=? AND {condition}"
            )
            (plan,) = [row[3] for row in db.execute(sql, ("ns", "v", *params))]
            assert "SEARCH" in plan and "rev" in plan


def test_opening_the_database_ends_the_trust_in_the_log(tmp_path):
    """Check that a new start drops the rows of the log that lead from older columns.

    A build that knows no log may have written in between.
    """
    path = tmp_path / "x.db"
    store = create(path)
    write(store, "ns", {"upsert_rows": rows(random.Random(1), range(100))})
    read(store)
    before = cached(store)
    write(store, "ns", {"upsert_rows": [{"id": 5, "v": [1, 2, 3, 4]}]})
    other = Store(path)
    assert read(store) == read(other)
    assert json.loads(read(store)[0])["rows"][0]["id"] == 5
    assert cached(store) is not before
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM vector_changes").fetchone()[0] == 0


def test_a_write_transaction_neither_fills_nor_uses_the_cache(tmp_path):
    """Check a write that is rolled back before another reaches the same revision."""
    store = create(tmp_path / "x.db")
    write(store, "ns", {"upsert_rows": rows(random.Random(1), range(20))})

    class Undo(Exception):
        pass

    with pytest.raises(Undo), store.transaction(write=True) as db:
        store.write(db, "ns", {"upsert_rows": [{"id": 1, "v": [1, 2, 3, 4]}]})
        assert json.loads(answer(store, db, NEAR)[0])["rows"][0]["id"] == 1
        raise Undo
    assert cached(store) is None
    write(store, "ns", {"upsert_rows": [{"id": 2, "v": [1, 2, 3, 4]}]})
    assert json.loads(read(store)[0])["rows"][0]["id"] == 2


def test_an_interrupted_read_stores_nothing_and_blocks_nobody(tmp_path, monkeypatch):
    monkeypatch.setattr(ann, "SCAN_BATCH_ROWS", 10)
    store = create(tmp_path / "x.db")
    write(store, "ns", {"upsert_rows": rows(random.Random(1), range(100))})
    add = vector_cache._Loading.add

    def expire(self, keys, matrix):
        add(self, keys, matrix)
        raise QueryTimeout

    with monkeypatch.context() as patch, pytest.raises(QueryTimeout):
        patch.setattr(vector_cache._Loading, "add", expire)
        read(store)
    assert cached(store) is None
    read(store)
    assert cached(store) is not None


def test_only_one_query_collects_a_column(tmp_path):
    store = create(tmp_path / "x.db")
    write(store, "ns", {"upsert_rows": rows(random.Random(1), range(100))})
    with store.transaction() as db:
        source = IndexedSource(store, db, store.info(db, "ns"))
        with (
            vector_cache.loading(source, "v", 4) as first,
            vector_cache.loading(source, "v", 4) as other,
        ):
            assert first is not None and other is None
        assert cached(store) is None
        assert vector_cache.load(source, "v", 4) and cached(store) is not None
        assert vector_cache.load(source, "v", 4)


def test_memory_is_bounded(tmp_path, monkeypatch):
    store = create(tmp_path / "x.db", schema=TWO_COLUMNS)
    write(store, "ns", {"upsert_rows": rows(random.Random(1), range(100), "vw")})
    near = {name: NEAR | {"rank_by": [name, "kNN", [1, 2, 3, 4]]} for name in "vw"}
    one = 100 * (4 * 4 + vector_cache.KEY_BYTES)
    monkeypatch.setenv("REEF_VECTOR_CACHE_BYTES", str(one + 10))
    monkeypatch.setattr(vector_cache, "IN_USE_SECONDS", 0.0)
    for name in "vwv":
        read(store, near[name])
        assert cached(store, name) is not None and vector_cache.used(store) <= one
    assert cached(store, "w") is None
    write(store, "ns", {"upsert_rows": rows(random.Random(2), range(200, 400), "vw")})
    read(store)
    assert vector_cache.used(store) <= one + 10
    monkeypatch.setenv("REEF_VECTOR_CACHE_BYTES", "0")
    other = Store(store.path)
    read(other)
    assert vector_cache.used(other) == 0
    monkeypatch.setenv("REEF_VECTOR_CACHE_BYTES", "much")
    assert "REEF_VECTOR_CACHE_BYTES" in read(store)[0]


def test_an_older_build_can_write_the_file(tmp_path):
    """Check a build that does not know the new tables and leaves no entries in the log."""
    path = tmp_path / "x.db"
    store = create(path)
    write(store, "ns", {"upsert_rows": rows(random.Random(1), range(50))})
    read(store)
    with store.transaction(write=True) as db:
        for table in ivf.LOG_TABLES:
            db.execute(f"DROP TABLE {table}")
    log, ivf._log = ivf._log, lambda *args: None
    long, ivf._log_is_long = ivf._log_is_long, lambda *args: False
    tables, ivf.LOG_TABLES = ivf.LOG_TABLES, ()
    try:
        write(store, "ns", {"upsert_rows": [{"id": 7, "v": [1, 2, 3, 4]}]})
    finally:
        ivf._log, ivf._log_is_long, ivf.LOG_TABLES = log, long, tables
    upgraded = Store(path)
    found = read(upgraded)
    assert json.loads(found[0])["rows"][0]["id"] == 7
    with upgraded.transaction() as db:
        assert found == answer(upgraded, db, NEAR, ALL)
        assert (
            db.execute("SELECT rev FROM vector_change_floor WHERE col='v'").fetchone()[0]
            == (state_stamp(db, "ns")[2])
        )


@pytest.mark.parametrize("metric", ["cosine_distance", "euclidean_squared"])
@pytest.mark.parametrize("probes", [None, "1", "all"])
def test_ties_are_settled_without_documents(tmp_path, monkeypatch, small, statements, metric, probes):
    if probes:
        monkeypatch.setenv("REEF_ANN_PROBES", probes)
    monkeypatch.setattr(index.settings, "attribute_cap", 0)
    store = create(tmp_path / "x.db", metric, TWO_COLUMNS)
    rng = random.Random(4)
    tied = [row | {"v": [1, 1, 1, 1], "cat": row["id"] % 2} for row in rows(rng, range(3000), "vw")]
    write(store, "ns", {"upsert_rows": tied})
    for filters in (None, ["cat", "Eq", 1], ["cat", "Lt", 2], ["cat", "Eq", 9]):
        body = {"rank_by": ["v", "ANN", [1, 2, 3, 4]], "top_k": 10, "offset": 5}
        body |= {"filters": filters} if filters else {}
        statements.clear()
        found = read(store, body)
        assert not [sql for sql in statements if "body FROM docs" in sql and "AND key=" not in sql]
        assert len([sql for sql in statements if "SELECT body" in sql]) <= 15
        with store.transaction() as db:
            assert found == answer(store, db, body, ALL)
            for part in ({"include_attributes": True}, {"include_attributes": ["w"]}):
                assert answer(store, db, body | part) == answer(store, db, body | part, ALL)


def test_ties_take_little_memory(tmp_path):
    """Check that 4,000 tied rows are not held as documents, which would take over 30 MB."""
    schema = {"id": "uint", "v": {"type": "[256]f32", "ann": True}}
    store = create(tmp_path / "x.db", schema=schema)
    write(store, "ns", {"upsert_rows": [{"id": key, "v": [0.5] * 256} for key in range(4000)]})
    body = {"rank_by": ["v", "kNN", [1.0] * 256], "top_k": 100}
    read(store, body)

    def peak(disabled):
        with store.transaction() as db:
            tracemalloc.start()
            answer(store, db, body, disabled)
            try:
                return tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()

    assert peak(frozenset()) < 8_000_000 < 30_000_000 < peak(ALL)


def test_a_filtered_walk_goes_on_where_a_scan_took_over(tmp_path, monkeypatch, statements):
    monkeypatch.setattr(index.settings, "attribute_cap", 0)
    monkeypatch.setattr(index.settings, "filter_budget", 50)
    monkeypatch.setattr(ann, "MIN_FETCH_CHUNK", 8)
    store = create(tmp_path / "x.db")
    write(store, "ns", {"upsert_rows": rows(random.Random(5), range(500))})
    body = NEAR | {"filters": ["And", [["cat", "Eq", 2], ["text", "Eq", "a"]]], "top_k": 30}
    statements.clear()
    found = read(store, body)
    assert not [sql for sql in statements if "SELECT key,body" in sql]
    with store.transaction() as db:
        assert found == answer(store, db, body, ALL)
        assert found[1] == 500


def test_a_filtered_probing_search_answers_the_same_above_the_budget(tmp_path, monkeypatch, small):
    """Check that only the billing becomes that of a scan; the rows stay those of the probed clusters."""
    monkeypatch.setenv("REEF_ANN_PROBES", "1")
    monkeypatch.setattr(index.settings, "attribute_cap", 0)
    monkeypatch.setattr(ann, "MIN_FETCH_CHUNK", 8)
    store = create(tmp_path / "x.db")
    write(store, "ns", {"upsert_rows": rows(random.Random(5), range(500))})
    ivf.run_maintenance(store, "ns")
    approximate = 0
    for query in itertools.product([-1, 1], repeat=4):
        body = {"rank_by": ["v", "ANN", [*query]], "top_k": 10, "filters": ["cat", "Eq", 2]}
        monkeypatch.setattr(index.settings, "filter_budget", 20_000)
        probed, examined, _ = read(store, body)
        monkeypatch.setattr(index.settings, "filter_budget", 5)
        assert examined < 500 and read(store, body)[:2] == (probed, 500)
        exact = read(store, body | {"rank_by": ["v", "kNN", [*query]]})[0]
        approximate += json.loads(exact)["rows"] != json.loads(probed)["rows"]
    assert approximate


def test_a_filtered_walk_stops_at_the_deadline(tmp_path, monkeypatch):
    monkeypatch.setattr(index.settings, "attribute_cap", 0)
    store = create(tmp_path / "x.db")
    write(store, "ns", {"upsert_rows": rows(random.Random(5), range(500))})
    tests = []

    def slow(self, keys):
        tests.append(len(keys))
        time.sleep(0.2)
        return set()

    monkeypatch.setattr(ann._Members, "passing", slow)
    with store.transaction() as db, pytest.raises(QueryTimeout), query_deadline(0.15):
        info = store.info(db, "ns")
        body = NEAR | {"filters": ["cat", "Eq", 2]}
        ann.select(IndexedSource(store, db, info), body, info["schema"], info["metric"])
    assert len(tests) == 1


def test_the_planner_says_why_it_declines(client):
    data = {"schema": SCHEMA | {"tags": "[]uint"}, "distance_metric": "cosine_distance"}
    data["upsert_rows"] = [{"id": key, "v": [1, 2, 3, key], "tags": [key]} for key in range(9)]
    assert client.post("/v2/namespaces/ns", json=data).is_success
    huge = {"rank_by": ["v", "kNN", [1e101, 0, 0, 0]], "top_k": 2}
    unsafe = NEAR | {"filters": ["tags", "Lt", [20, None]]}
    for body, reason in ((huge, ann.HUGE_QUERY), (unsafe, ann.UNSAFE_FILTER)):
        plan = client.post("/v2/namespaces/ns/explain_query", json=body).json()["plan_text"]
        assert plan.startswith("scan ") and reason in plan
        assert client.post("/v2/namespaces/ns/query", json=body).headers["x-reef-plan"] == "scan"


def test_a_query_stops_at_its_memory_limit(client, monkeypatch):
    data = {"schema": SCHEMA, "distance_metric": "cosine_distance"}
    data["upsert_rows"] = [{"id": key, "v": [1, 2, 3, key], "text": "x" * 1000} for key in range(50)]
    assert client.post("/v2/namespaces/ns", json=data).is_success
    scan = {"rank_by": ["id", "asc"], "limit": 1, "filters": ["text", "Glob", "x*"]}
    near = NEAR | {"include_attributes": True}

    def ask(body):
        return client.post("/v2/namespaces/ns/query", json=body)

    whole = ask(scan).json()["rows"]
    monkeypatch.setenv("REEF_QUERY_MEMORY_BYTES", "20000")
    refused = ask(scan)
    assert refused.status_code == 503 and refused.headers["x-should-retry"] == "false"
    assert "Query exceeded the REEF_QUERY_MEMORY_BYTES limit" in refused.json()["error"]
    assert ask(near).status_code == 200
    monkeypatch.setenv("REEF_QUERY_MEMORY_BYTES", "0")
    assert ask(scan).json()["rows"] == whole
    monkeypatch.setenv("REEF_QUERY_MEMORY_BYTES", "2000")
    assert ask(near).status_code == 503


def timeouts(client):
    """Return the number of timed out queries in /metrics."""
    lines = client.get("/metrics").text.splitlines()
    return [line for line in lines if line.startswith("reef_queries_timed_out_total")]


@pytest.mark.parametrize("status", ["0", "1"])
def test_the_answer_at_the_memory_limit_never_blames_the_wait(tmp_path, monkeypatch, status):
    monkeypatch.setenv("REEF_MAX_CONCURRENT_QUERIES", "1")
    monkeypatch.setenv("REEF_REFERENCE_STATUS", status)
    run_search = api.run_search

    def late(*args):
        readers.waited.set(1000)
        return run_search(*args)

    monkeypatch.setattr(api, "run_search", late)
    headers = {"Authorization": f"Bearer {API_KEY}"}
    with TestClient(api.create_app(tmp_path / "x.db", API_KEY), headers=headers) as client:
        data = {"upsert_rows": [{"id": key, "text": "x" * 1000} for key in range(50)]}
        assert client.post("/v2/namespaces/ns", json=data).is_success
        monkeypatch.setenv("REEF_QUERY_MEMORY_BYTES", "20000")
        body = {"rank_by": ["id", "asc"], "limit": 1, "filters": ["text", "Glob", "x*"]}
        before = timeouts(client)
        refused = client.post("/v2/namespaces/ns/query", json=body)
        assert refused.status_code == 503
        assert refused.headers["x-should-retry"] == "false"
        assert "Query exceeded the REEF_QUERY_MEMORY_BYTES limit" in refused.json()["error"]
        assert timeouts(client) == before


def test_a_queued_recall_reports_the_memory_limit(client, monkeypatch):
    data = {"schema": SCHEMA, "distance_metric": "cosine_distance"}
    data["upsert_rows"] = [{"id": key, "v": [1, 2, 3, key], "text": "x" * 1000} for key in range(50)]
    assert client.post("/v2/namespaces/ns", json=data).is_success
    monkeypatch.setenv("REEF_QUERY_MEMORY_BYTES", "100")
    url, body = "/v1/namespaces/ns/_debug/recall", {"num": 1, "rank_by": ["v", "ANN", [1, 2, 3, 4]]}
    pending = client.post(url, json=body, headers={"Prefer": "respond-async"})
    deadline = time.monotonic() + 5
    while (state := client.get(pending.headers["location"]).json())["status"] != "finished":
        assert time.monotonic() < deadline
        time.sleep(0.01)
    failure = state["result"]["error"]
    assert failure["status_code"] == 503
    assert "REEF_QUERY_MEMORY_BYTES" in failure["detail"]["error"]


def test_the_memory_limit_covers_every_way_to_read_documents(tmp_path, monkeypatch):
    store = create(tmp_path / "x.db")
    write(store, "ns", {"upsert_rows": rows(random.Random(1), range(50))})
    monkeypatch.setenv("REEF_QUERY_MEMORY_BYTES", "100")
    with closing(store._connect(False)) as db:
        db.row_factory = sqlite3.Row
        info = store.info(db, "ns")
        keys = [str(key) for key in range(50)]
        for reading in (
            lambda found: found.fetch(keys),
            lambda found: found.all(),
            lambda found: found._scan_partial({}),
            lambda found: found._read_scanned(keys, {}),
            lambda found: found._read_missing("cat", keys),
        ):
            with pytest.raises(source.QueryTooLarge):
                reading(IndexedSource(store, db, info))
