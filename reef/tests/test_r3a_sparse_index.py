"""A sparse vector query answered from its postings returns exactly what the scan returns."""

import copy
import json
import random
import sqlite3
from contextlib import closing

import pytest
from conftest import settle, verified, write

from reef import builder, index, models, sparse_index
from reef.config import index_settings
from reef.source import IndexedSource, ListSource, PlannedSource
from reef.store import Store

SPARSE = {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}}
SCHEMA = {
    "id": "uint",
    "s": SPARSE,
    "other": SPARSE,
    "cat": "string",
    "n": "int",
    "text": {"type": "string", "full_text_search": True, "filterable": True},
}
NAMES = [*"abcdefgh", "a b", "é", "\0", "a\0b", 'say "x"', "\U0001f41a", ""]
WEIGHTS = [0.1, 1, 1.0, -2, 0.5, 3.25, 0, -0.0, 65504, 6e-8, 1e-9]
QUERY_WEIGHTS = [1, 0.1, 0.2, -1, 0.3, 1e-300, 1e16, -1e16, 0, 7]
FILTERS = [
    None,
    ["cat", "Eq", "x"],
    ["Not", ["cat", "Eq", "x"]],
    ["n", "Gte", 3],
    ["cat", "Glob", "*y*"],
    ["And", [["n", "Lt", 8], ["cat", "IGlob", "?"]]],
    ["Or", [["cat", "Eq", "z"], ["n", "Eq", None]]],
    ["text", "ContainsAnyToken", "red"],
    ["n", "Gt", 1000],
]


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "s.db")


def vector(rng):
    return {name: rng.choice(WEIGHTS) for name in rng.sample(NAMES, rng.randint(0, 6))}


def document(rng, key):
    row = {"id": key, "cat": rng.choice("xyz"), "n": rng.choice([None, *range(10)])}
    row["text"] = rng.choice(["red reef", "blue", "red red kelp"])
    for name in ("s", "other"):
        if rng.random() < 0.9:
            row[name] = rng.choice([vector(rng), vector(rng), {"a": 1}, None])
    return row


def filled(store, rng, count=120, name="ns", schema=SCHEMA):
    rows = [document(rng, key) for key in rng.sample(range(1000), count)]
    if schema["id"] == "string":
        rows = [row | {"id": f"k{row['id']}"} for row in rows]
    write(store, name, {"schema": schema, "upsert_rows": rows})
    return [row["id"] for row in rows]


def request(rng):
    body = {
        "rank_by": [
            rng.choice(["s", "s", "other"]),
            "SparseKNN",
            {
                name: rng.choice(QUERY_WEIGHTS)
                for name in rng.sample([*NAMES, "absent", "none"], rng.randint(0, 8))
            },
        ],
        "limit": rng.choice([1, 3, 10, 500]),
    }
    if rng.random() < 0.4:
        body["offset"] = rng.choice([1, 5, 200])
    if rng.random() < 0.2:
        body["limit"] = {"total": rng.choice([2, 9]), "per": {"attributes": ["cat"], "limit": 2}}
    if (chosen := rng.choice(FILTERS)) is not None:
        body["filters"] = chosen
    if rng.random() < 0.5:
        body["include_attributes"] = rng.choice([True, ["s"], ["cat", "n"]])
    return body


def answers(store, name, body, indexed=True):
    """The answer through the index or from every document, and the paths of the first."""
    with store.transaction() as db:
        info = store.info(db, name)
        if indexed:
            source = IndexedSource(store, db, info)
        else:
            source = ListSource([row for row, _ in store.scan(db, name)])
        try:
            found = models.search(source, copy.deepcopy(body), info["schema"], info["metric"])[0]
            found = json.dumps(found)
        except ValueError as error:
            found = str(error)
        return found, [record.path for record in source.plans] if indexed else None


def paths(store, body, name="ns"):
    return answers(store, name, body)[1]


def assert_like_the_scan(store, rng, name="ns", count=60):
    """Compare random queries with the scan; return how many of them the postings answered."""
    ranked = 0
    for _ in range(count):
        body = request(rng)
        found, taken = answers(store, name, body)
        assert found == answers(store, name, body, indexed=False)[0], body
        ranked += taken == ["sparse-index"]
    return ranked


def problems(store, name="ns"):
    with store.transaction() as db:
        return sparse_index.verify(store, db, name)


def assert_sound(store, name="ns"):
    assert verified(store, name) == []
    assert problems(store, name) == []


BEST = {"rank_by": ["s", "SparseKNN", {"a": 1.0, "b": 0.5}], "limit": 5}


@pytest.mark.parametrize("seed", range(8))
def test_random_writes_and_queries_match_the_scan(store, monkeypatch, seed):
    rng = random.Random(seed)
    monkeypatch.setattr(sparse_index, "WALKED", rng.choice([1, 4, 1000]))
    monkeypatch.setattr(sparse_index, "BLOCK", rng.choice([1, 7, 50, 4096]))
    schema = SCHEMA | {"id": rng.choice(["uint", "string"])}
    keys = filled(store, rng, schema=schema)
    ranked = assert_like_the_scan(store, rng)
    for _ in range(6):
        some = rng.sample(keys, 12)
        kind = rng.choice(
            ["upsert_rows", "patch_rows", "deletes", "patch_by_filter", "delete_by_filter"]
        )
        if kind == "upsert_rows":
            body = {kind: [document(rng, key) for key in some]}
        elif kind == "patch_rows":
            changes = [{"s": vector(rng)}, {"n": 4}, {"s": None}, {"other": {"z": 1}}]
            body = {kind: [{"id": key} | rng.choice(changes) for key in some]}
        elif kind == "deletes":
            body = {kind: some}
        elif kind == "patch_by_filter":
            body = {kind: {"filters": ["cat", "Eq", "x"], "patch": {"s": vector(rng), "cat": "y"}}}
        else:
            body = {kind: ["n", "Eq", rng.randrange(10)]}
        write(store, "ns", body)
        assert_sound(store)
        ranked += assert_like_the_scan(store, rng, count=25)
    assert ranked > 60


@pytest.mark.parametrize("cap", [1, 30, 20_000])
def test_a_filter_only_documents_can_test(store, monkeypatch, cap):
    monkeypatch.setattr(index_settings, "filter_budget", cap)
    rng = random.Random(cap)
    filled(store, rng)
    body = BEST | {"filters": ["cat", "Glob", "*z*"]}
    found, taken = answers(store, "ns", body)
    assert found == answers(store, "ns", body, indexed=False)[0]
    assert taken == (["scan"] if cap == 1 else ["sparse-index"])
    assert_like_the_scan(store, rng)


@pytest.mark.parametrize("ids", ["uint", "string"])
def test_equal_scores_are_ordered_by_id(store, ids):
    typed = int if ids == "uint" else str
    rows = [{"id": typed(key), "s": {"a": 1, "b": key % 2}} for key in range(120)]
    write(store, "ns", {"schema": {"id": ids, "s": SPARSE}, "upsert_rows": rows})
    for offset in (0, 7, 55, 119):
        for query in ({"a": 1}, {"a": 1, "b": 1}, {"b": -1}):
            body = {"rank_by": ["s", "SparseKNN", query], "limit": 9, "offset": offset}
            found, taken = answers(store, "ns", body)
            assert found == answers(store, "ns", body, indexed=False)[0]
            assert taken == ["sparse-index"]


def test_scores_have_the_rounding_of_the_scan(store):
    rng = random.Random(3)
    names = [f"d{i}" for i in range(60)]
    rows = [{"id": i, "s": {name: rng.gauss(0, 1) for name in names}} for i in range(150)]
    write(store, "ns", {"schema": {"id": "uint", "s": SPARSE}, "upsert_rows": rows})
    for _ in range(20):
        query = {name: rng.gauss(0, 1) * 10 ** rng.randint(-9, 9) for name in rng.sample(names, 40)}
        body = {"rank_by": ["s", "SparseKNN", query], "limit": 1000}
        found, taken = answers(store, "ns", body)
        assert found == answers(store, "ns", body, indexed=False)[0]
        assert taken == ["sparse-index"]


def test_an_empty_query_and_absent_dimensions_find_nothing(store):
    filled(store, random.Random(1))
    for query in ({}, {"absent": 1}, {"a": 0}):
        body = {"rank_by": ["s", "SparseKNN", query], "limit": 5}
        assert answers(store, "ns", body) == ('{"rows": []}', ["sparse-index"])


@pytest.mark.parametrize("filters", [None, ["n", "Lt", 60], ["n", "Gte", 60]])
def test_a_score_beyond_the_float_range_is_refused_as_by_the_scan(store, filters):
    rows = [{"id": i, "n": i, "s": {"a": 65504 if i == 60 else 1}} for i in range(120)]
    write(store, "ns", {"schema": {"id": "uint", "s": SPARSE}, "upsert_rows": rows})
    body = {"rank_by": ["s", "SparseKNN", {"a": 1e307}], "limit": 5}
    body |= {"filters": filters} if filters else {}
    found, _ = answers(store, "ns", body)
    assert found == answers(store, "ns", body, indexed=False)[0]
    assert (found == "expected finite number") is (filters != ["n", "Lt", 60])


def test_an_invalid_query_is_refused_before_documents_are_read(store):
    filled(store, random.Random(1))
    for ranking, message in (
        (["s", "SparseKNN", {"a": "x"}], "expected finite number"),
        (["s", "SparseKNN", [1]], "SparseKNN query must be an object"),
        (["n", "SparseKNN", {"a": 1}], "n must have sparse_knn enabled"),
    ):
        assert answers(store, "ns", {"rank_by": ranking, "limit": 5}) == (message, [])
        assert answers(store, "ns", {"rank_by": ranking, "limit": 5}, False)[0] == message


def test_a_lone_surrogate_in_a_query_finds_nothing(store):
    filled(store, random.Random(1))
    body = {"rank_by": ["s", "SparseKNN", {"\ud800": 1, "a": 1}], "limit": 500}
    found, taken = answers(store, "ns", body)
    assert found == answers(store, "ns", body, indexed=False)[0]
    assert taken == ["sparse-index"]


def test_the_switch_and_the_plan(store, monkeypatch):
    filled(store, random.Random(1))
    assert paths(store, BEST) == ["sparse-index"]
    assert paths(store, BEST | {"filters": ["n", "Eq", 3]}) == ["candidates"]
    formula = BEST | {"rank_by": ["Sum", [BEST["rank_by"]]]}
    assert paths(store, formula) == ["formula-index"]
    with store.transaction() as db:
        info = store.info(db, "ns")
        source = PlannedSource(store, db, info)
        models.search(source, BEST, info["schema"], info["metric"])
        assert [record.path for record in source.plans] == ["sparse-index"]
    monkeypatch.setattr(index_settings, "disabled", {"sparse-index"})
    assert paths(store, BEST) == paths(store, formula) == ["scan"]


def test_it_bills_what_the_scan_bills(store, monkeypatch):
    filled(store, random.Random(1))

    def billed():
        with store.transaction() as db:
            info = store.info(db, "ns")
            source = IndexedSource(store, db, info)
            models.search(source, BEST, info["schema"], info["metric"])
            return source.examined, source.size

    expected = billed()
    monkeypatch.setattr(index_settings, "disabled", {"sparse-index"})
    assert billed() == expected


def test_a_copy_and_a_branch_have_their_own_postings(store):
    rng = random.Random(5)
    keys = filled(store, rng)
    write(store, "copy", {"copy_from_namespace": "ns"})
    write(store, "branch", {"branch_from_namespace": "ns"})
    write(store, "ns", {"deletes": keys[:40]})
    write(store, "branch", {"upsert_rows": [document(rng, key) for key in keys[50:70]]})
    for name in ("ns", "copy", "branch"):
        assert paths(store, BEST, name) == ["sparse-index"]
        assert_sound(store, name)
        assert_like_the_scan(store, rng, name)
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='ns'")
    for name in ("copy", "branch"):
        assert_sound(store, name)
        assert_like_the_scan(store, rng, name)


def test_a_deleted_namespace_leaves_no_rows(store):
    filled(store, random.Random(1))
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='ns'")
        for table in sparse_index.TABLES:
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0


def test_an_empty_namespace_is_indexed_from_its_first_document(store):
    write(store, "ns", {"schema": SCHEMA, "create_namespace": True})
    assert paths(store, BEST) == ["sparse-index"]
    write(store, "ns", {"upsert_rows": [{"id": i, "n": i} for i in range(100)]})
    write(store, "ns", {"patch_rows": [{"id": 5, "s": {"a": 1}}]})
    assert paths(store, BEST) == ["sparse-index"]
    assert_sound(store)
    assert_like_the_scan(store, random.Random(1))


def forget(store, name="ns"):
    """Leave a database as a release without the sparse index wrote it."""
    with closing(sqlite3.connect(store.path)) as db:
        for table in reversed(sparse_index.TABLES):
            db.execute(f"DROP TABLE {table}")
        db.execute("DROP TRIGGER sparse_dropped")
        db.commit()


def test_an_existing_database_gets_the_index_in_the_background(store, tmp_path):
    from fastapi.testclient import TestClient

    from reef.api import create_app

    rng = random.Random(9)
    filled(store, rng, 300)
    forget(store)
    old = Store(store.path)
    assert_like_the_scan(old, rng, count=20)
    assert paths(old, BEST) == ["scan"]
    app = create_app(store.path, "k")
    with TestClient(app, headers={"Authorization": "Bearer k"}) as client:
        assert app.state.startup.wait(30)
        settle(client)
        answer = client.post("/v2/namespaces/ns/query", json=BEST)
        assert answer.headers["x-reef-plan"] == "sparse-index"
    assert_sound(old)
    assert_like_the_scan(old, rng)


def partly_built(store, monkeypatch):
    """Run steps of a build until some documents, but not all, are indexed; return the cursor."""
    monkeypatch.setattr(builder, "GROUP_ROWS", 10)
    while True:
        with store.transaction(write=True) as db:
            builder.step_sparse(store, db, "ns", 0)
            db.build_work.clear()
            one = sparse_index.sets(db, "ns")["s"]
        if one.cursor is not None:
            assert one.state == sparse_index.BUILDING
            return one.cursor


@pytest.mark.parametrize("seed", range(4))
def test_writes_during_a_build(store, monkeypatch, seed):
    rng = random.Random(seed)
    keys = filled(store, rng, 200)
    forget(store)
    store = Store(store.path)
    partly_built(store, monkeypatch)
    monkeypatch.setattr(store, "worker", IdleWorker())
    for _ in range(5):
        some = rng.sample(keys, 15)
        write(
            store, "ns", {"upsert_rows": [document(rng, key) for key in some[:8]], "deletes": some[8:]}
        )
        assert problems(store) == []
        assert paths(store, BEST) == ["scan"]
        with store.transaction(write=True) as db:
            builder.step_sparse(store, db, "ns", 0)
    assert builder.run_sets(store, "ns")
    assert paths(store, BEST) == ["sparse-index"]
    assert_sound(store)
    assert_like_the_scan(store, rng)


class IdleWorker:
    """A worker that notes its jobs and runs none."""

    def __init__(self):
        self._jobs = {builder.BUILD: None}
        self.asked = []

    def submit(self, kind, name=None, delay=0):
        self.asked.append((kind, name))


def foreign_write(store):
    """Change a document as a release that does not know the sparse index does."""
    with closing(sqlite3.connect(store.path)) as db:
        db.execute(
            "DELETE FROM docs WHERE name='ns' AND key=(SELECT min(key) FROM docs WHERE name='ns')"
        )
        db.execute("UPDATE index_meta SET changes=0,docs=docs-1 WHERE name='ns'")
        db.commit()


def test_a_write_by_an_older_release_makes_the_index_untrusted(store):
    rng = random.Random(4)
    keys = filled(store, rng)
    foreign_write(store)
    assert paths(store, BEST) == ["scan"]
    assert_like_the_scan(store, rng, count=20)
    write(store, "ns", {"upsert_rows": [document(rng, keys[0])]})
    assert paths(store, BEST) == ["sparse-index"]
    assert problems(store) == []
    assert_like_the_scan(store, rng)


def test_a_rebuild_by_command_builds_it_again(store):
    rng = random.Random(4)
    filled(store, rng)
    assert builder.run(store, "ns", anew=True)
    assert paths(store, BEST) == ["sparse-index"]
    assert_sound(store)


def test_a_rebuild_inside_a_transaction_leaves_no_old_postings(store):
    rng = random.Random(4)
    keys = filled(store, rng)
    with store.transaction(write=True) as db:
        index.rebuild(store, db, "ns")
    assert paths(store, BEST) == ["scan"]
    write(store, "ns", {"deletes": keys[:1]})
    assert paths(store, BEST) == ["sparse-index"]
    assert_sound(store)


def index_status(store, name="ns"):
    with store.transaction() as db:
        return index.status(db, store.info(db, name), 200, 2000)


def test_the_status_tells_how_far_the_build_is(store, monkeypatch):
    filled(store, random.Random(4), 200)
    assert index_status(store) == {"status": "up-to-date"}
    forget(store)
    store = Store(store.path)
    assert index_status(store) == {"status": "updating", "unindexed_bytes": 2000, "unindexed_rows": 200}
    partly_built(store, monkeypatch)
    assert index_status(store)["status"] == "updating"
    assert 0 < index_status(store)["unindexed_rows"] < 200
    assert builder.run_sets(store, "ns")
    assert index_status(store) == {"status": "up-to-date"}


def test_the_index_check_reports_damaged_postings(store):
    filled(store, random.Random(4))
    assert verified(store, "ns") == []
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM sparse_postings WHERE dim=0 AND set_id=1")
    (problem,) = verified(store, "ns")
    assert problem.startswith("ns: sparse postings of ")


def test_a_small_namespace_rebuilt_at_a_start_gets_its_postings(store):
    filled(store, random.Random(4), 10)
    with store.transaction(write=True) as db:
        db.execute("UPDATE index_meta SET version=3 WHERE name='ns'")
    index.backfill(store)
    assert paths(store, BEST) == ["sparse-index"]
    assert index_status(store) == {"status": "up-to-date"}
    assert_sound(store)


def test_writes_with_the_index_switched_off(store, monkeypatch):
    rng = random.Random(6)
    keys = filled(store, rng)
    monkeypatch.setenv("REEF_INDEX", "0")
    write(store, "ns", {"deletes": keys[:10]})
    assert paths(store, BEST) == ["scan"]
    monkeypatch.delenv("REEF_INDEX")
    assert paths(store, BEST) == ["scan"]
    index.backfill(store)
    assert paths(store, BEST) == ["sparse-index"]
    assert_sound(store)


def test_a_stored_vector_that_is_not_half_precision_is_left_to_the_scan(store, monkeypatch):
    filled(store, random.Random(6), 60)
    with store.transaction(write=True) as db:
        body = json.dumps({"id": 5000, "s": {"a": 0.1}}).encode()
        pid = db.execute("INSERT INTO payloads(body) VALUES(?)", (body,)).lastrowid
        db.execute("INSERT INTO docs(name,key,pid) VALUES('ns','5000',?)", (pid,))
        index.rebuild(store, db, "ns")
    write(store, "ns", {"upsert_rows": [{"id": 1, "s": {"a": 1}}]})
    assert paths(store, BEST) == ["scan"]
    assert_like_the_scan(store, random.Random(1), count=20)
    write(store, "ns", {"upsert_rows": [{"id": 2, "s": {"a": 1}}]})
    with store.transaction() as db:
        assert not sparse_index.unfinished(db, "ns")


def test_an_encrypted_namespace_has_no_postings(tmp_path, monkeypatch):
    import base64

    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    store = Store(tmp_path / "e.db")
    filled(store, random.Random(1))
    locked = {"mode": "customer-managed", "key_name": "k"}
    write(store, "locked", {"copy_from_namespace": "ns", "encryption": locked})
    assert paths(store, BEST, "locked") == ["scan"]
    with store.transaction() as db:
        assert sparse_index.sets(db, "locked") == {}
    write(store, "open", {"copy_from_namespace": "locked", "encryption": {"mode": "default"}})
    assert_like_the_scan(store, random.Random(1), "open", 10)
