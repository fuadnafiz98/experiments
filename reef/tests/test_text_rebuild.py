"""Schema changes that need other index entries: built in steps, while the old ones keep serving."""

import base64
import io
import json
import random
import sqlite3
import threading
import time
from contextlib import closing

import pytest
from conftest import settle, verified, write

from reef import builder, export, index, ordered, text_index
from reef.index_meta import BUILDING_SET, FILTERS, SERVING, TEXT, field_sets
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store
from reef.worker import MAINTAIN, Worker

WORDS = "café cafe reefs reef the Coral coral kelp running run tide Über uber".split()
OPTIONS = [
    True,
    {"ascii_folding": True},
    {"stemming": True, "remove_stopwords": True},
    {"case_sensitive": True, "k1": 2.0},
    {"tokenizer": "whitespace"},
]
SCHEMA = {
    "id": "uint",
    "body": {"type": "string", "full_text_search": True},
    "title": {"type": "string", "full_text_search": True, "filterable": True},
    "words": {"type": "[]string", "full_text_search": True},
    "plain": {"type": "string", "filterable": False},
    "hidden": {"type": "int", "filterable": False},
    "share": {"type": "float", "filterable": False},
    "tag": {"type": "string"},
}
QUERIES = [
    {"rank_by": ["body", "BM25", "cafe reef"], "limit": 5},
    {"rank_by": ["body", "BM25", "Coral"], "limit": 50, "filters": ["tag", "Eq", "a"]},
    {"rank_by": ["body", "BM25", "running the"], "limit": 7, "filters": ["tag", "NotEq", "a"]},
    {"rank_by": ["body", "BM25", {"query": "ree", "last_as_prefix": True}], "limit": 9},
    {
        "rank_by": ["Sum", [["title", "BM25", "Über"], ["words", "BM25", "kelp café"]]],
        "limit": 9,
        "include_attributes": ["title"],
    },
    {"rank_by": ["id", "asc"], "limit": 50, "filters": ["body", "ContainsAllTokens", "café"]},
    {"rank_by": ["id", "desc"], "limit": 9, "filters": ["words", "ContainsAnyToken", "Coral run"]},
    {
        "aggregate_by": {"n": ["Count"]},
        "filters": ["body", "ContainsAllTokens", "cor", {"last_as_prefix": True}],
    },
    {"rank_by": ["id", "asc"], "limit": 9, "filters": ["title", "ContainsTokenSequence", "the reef"]},
    {"aggregate_by": {"n": ["Count"]}, "filters": ["title", "ContainsAnyToken", "tide uber"]},
]
OPTIONAL = [
    {"rank_by": ["plain", "BM25", "cafe reef"], "limit": 5},
    {"rank_by": ["id", "asc"], "limit": 50, "filters": ["plain", "ContainsAllTokens", "reef"]},
    {"rank_by": ["id", "asc"], "limit": 50, "filters": ["plain", "Eq", "reef"]},
    {"rank_by": ["id", "asc"], "limit": 50, "filters": ["hidden", "Eq", 3]},
    {"rank_by": ["id", "asc"], "limit": 50, "filters": ["hidden", "Gt", 2]},
    {"rank_by": ["share", "desc"], "limit": 7},
    {"aggregate_by": {"n": ["Count"]}, "filters": ["share", "Lte", 1.5]},
    {"aggregate_by": {"n": ["Count"]}, "group_by": ["hidden"], "limit": 50},
    {"aggregate_by": {"s": ["Sum", "hidden"]}},
]


@pytest.fixture
def store(tmp_path, monkeypatch):
    """Create a store whose worker queues builds but does not run them: `step` does."""
    monkeypatch.setattr(builder, "GROUP_ROWS", 4)
    monkeypatch.setattr(builder, "CLEAR_ROWS", 7)
    store = Store(tmp_path / "x.db")
    store.worker = Worker(store, {builder.BUILD: None, MAINTAIN: None})
    return store


def sentence(rng, most=6):
    return " ".join(rng.choices(WORDS, k=rng.randint(0, most)))


def row(rng, number):
    """Return a document, some without the attributes or with empty ones."""
    found = {"id": number, "tag": rng.choice("ab"), "body": sentence(rng), "title": sentence(rng)}
    found["words"] = [sentence(rng, 2) for _ in range(rng.randint(0, 3))]
    found["plain"] = rng.choice(["reef", "cafe reef", "", None])
    found["hidden"] = rng.choice([None, 1, 2, 3, 4])
    found["share"] = rng.choice([None, 0.5, -0.0, 1.5, 3.25])
    for name in rng.sample(["body", "title", "words", "plain"], k=rng.randint(0, 2)):
        found.pop(name)
    return found


def filled(store, rng, count=60):
    write(store, "ns", {"schema": SCHEMA, "upsert_rows": [row(rng, i) for i in range(count)]})


def step(store, name="ns"):
    """Run one step of the build with as little work as possible; return whether nothing was left."""
    with store.transaction(write=True) as db:
        return builder._step_sets(store, db, name, 0.0)


def finish(store, name="ns"):
    """Run the build to its end; return the number of steps."""
    steps = 1
    while not step(store, name):
        steps += 1
    return steps


def states(store, name="ns"):
    """Return {(kind, field): sorted states} of the sets in the database."""
    found = {}
    with store.transaction() as db:
        for one in field_sets(db, name):
            found.setdefault((one.kind, one.field), []).append(one.state)
    return {key: sorted(value) for key, value in found.items()}


def info_of(store, name="ns"):
    with store.transaction() as db:
        return store.info(db, name)


def answer(rows, body, info):
    try:
        return search(rows, json.loads(json.dumps(body)), info["schema"], info["metric"])[0]
    except ValueError as error:
        return str(error)


def assert_like_the_scan(store, name="ns", queries=(*QUERIES, *OPTIONAL)):
    """Check that the index is consistent and answers like the documents under the effective schema."""
    with store.transaction() as db:
        info = store.info(db, name)
        assert index.current(db, info)
        assert index.verify(store, db, name) == []
        rows = list(store.documents(db, name))
        for body in queries:
            found = answer(IndexedSource(store, db, info), body, info)
            assert found == answer(ListSource(rows), body, info), body


def path(store, body, name="ns"):
    """Return how the first part of a query is answered: (path, reason)."""
    with store.transaction() as db:
        info = store.info(db, name)
        source = IndexedSource(store, db, info)
        search(source, body, info["schema"], info["metric"])
        return tuple(source.plans[0])


def entries(store, name="ns"):
    """Return every index row, with the names of the attributes in place of the stored ones."""
    with store.transaction() as db:
        names = {one.stored: one.field for one in field_sets(db, name)}
        return {
            table: sorted(
                repr((names.get(field, field), *rest))
                for field, *rest in db.execute(f"SELECT {columns} FROM {table} WHERE name=?", (name,))
            )
            for table, columns in index.TABLES.items()
            if table in ("attrs", "ordered", "postings", "text_lengths", "text_totals")
        }


def assert_like_a_rebuild(store, name="ns"):
    before = entries(store, name)
    with store.transaction(write=True) as db:
        index.rebuild(store, db, name)
        assert field_sets(db, name) == []
    assert entries(store, name) == before


def random_write(rng, number):
    kind = rng.random()
    if kind < 0.3:
        return {"upsert_rows": [row(rng, rng.randrange(80)) for _ in range(1)]}
    if kind < 0.45:
        return {"deletes": rng.sample(range(80), 3)}
    if kind < 0.75:
        name = rng.choice(["body", "title", "plain", "tag"])
        ids = rng.sample(range(80), 3)
        return {"patch_rows": [{"id": i, name: rng.choice([sentence(rng), None])} for i in ids]}
    if kind < 0.85:
        return {"patch_by_filter": {"filters": ["id", "Lt", 9], "patch": {"hidden": rng.randint(1, 4)}}}
    return {"upsert_rows": [row(rng, 100 + number)]}


def random_change(rng):
    kind = rng.random()
    if kind < 0.5:
        name = rng.choice(["body", "title"])
        return {name: {"type": "string", "full_text_search": rng.choice(OPTIONS)}}
    if kind < 0.7:
        return {"plain": {"type": "string", "full_text_search": rng.choice([*OPTIONS, False])}}
    if kind < 0.9:
        name, given = rng.choice([("hidden", "int"), ("share", "float"), ("plain", "string")])
        return {name: {"type": given, "filterable": rng.random() < 0.6}}
    return {"words": {"type": "[]string", "full_text_search": rng.choice([*OPTIONS, False, False])}}


@pytest.mark.parametrize("seed", range(12))
def test_every_step_answers_like_the_scan_whatever_is_written_meanwhile(store, seed):
    rng = random.Random(seed)
    filled(store, rng)
    for number in range(70):
        if number % 14 == 0 or rng.random() < 0.08:
            body = {"schema": random_change(rng)}
            write(store, "ns", body | (random_write(rng, number) if rng.random() < 0.3 else {}))
        elif rng.random() < 0.4:
            write(store, "ns", random_write(rng, number))
        step(store)
        assert_like_the_scan(store, queries=[*rng.sample(QUERIES, 3), *rng.sample(OPTIONAL, 3)])
    finish(store)
    assert_like_the_scan(store)
    info = info_of(store)
    wanted = info["wanted_schema"]
    for name, spec in wanted.items():
        spec = spec if isinstance(spec, dict) else {"type": spec}
        assert info["schema"][name].get("full_text_search") == spec.get("full_text_search")
    assert {state for found in states(store).values() for state in found} <= {SERVING}
    assert_like_a_rebuild(store)


def test_the_old_options_keep_serving_until_the_switch(store):
    rows = [{"id": i, "body": "café" if i % 2 else "cafe"} for i in range(60)]
    write(store, "ns", {"schema": {"id": "uint", "body": SCHEMA["body"]}, "upsert_rows": rows})
    query = {"rank_by": ["body", "BM25", "cafe"], "limit": 100}
    folding = {"body": {"type": "string", "full_text_search": {"ascii_folding": True}}}
    write(store, "ns", {"schema": folding})
    seen = []
    while True:
        info = info_of(store)
        assert info["wanted_schema"]["body"]["full_text_search"] == {"ascii_folding": True}
        with store.transaction() as db:
            found = answer(IndexedSource(store, db, info), query, info)
            status = index.status(db, info, 60, 6000)
        seen.append((len(found["rows"]), status["status"], status.get("unindexed_rows")))
        assert path(store, query)[0] == "bm25-stream"
        if step(store):
            break
    serving = [one for one in seen if one[1] == "updating"]
    assert serving == [(30, "updating", left) for left in range(60, -1, -4)]
    assert set(seen[len(serving) :]) == {(60, "up-to-date", None)}
    assert_like_a_rebuild(store)


def test_an_attribute_without_a_complete_set_is_read_from_the_documents(store):
    filled(store, random.Random(1))
    change = {
        "plain": {"type": "string", "full_text_search": True, "filterable": True},
        "hidden": {"type": "int", "filterable": True},
    }
    write(store, "ns", {"schema": change})
    words = {"rank_by": ["plain", "BM25", "reef"], "limit": 5}
    sort = {"rank_by": ["hidden", "desc"], "limit": 2}
    assert path(store, words) == ("scan", text_index.UNFINISHED)
    assert path(store, sort)[0] == "scan"
    assert path(store, QUERIES[0])[0] == "bm25-stream"
    assert_like_the_scan(store)
    finish(store)
    assert path(store, words)[0] == "bm25-stream"
    assert path(store, sort)[0] == "ordered-walk"
    assert states(store) == {}
    assert_like_a_rebuild(store)


def test_a_second_change_abandons_the_running_build(store):
    filled(store, random.Random(2))
    for number, options in enumerate(OPTIONS[1:4]):
        write(store, "ns", {"schema": {"body": {"type": "string", "full_text_search": options}}})
        for _ in range(3 + number):
            step(store)
        assert_like_the_scan(store)
    assert states(store) == {(TEXT, "body"): ["building", "leaving", "serving"]}
    write(store, "ns", {"schema": {"body": {"type": "string", "full_text_search": True}}})
    assert states(store) == {(TEXT, "body"): ["leaving"] * 2}
    finish(store)
    assert states(store) == {}
    assert_like_a_rebuild(store)


def test_filters_switched_off_and_on_during_the_build(store):
    filled(store, random.Random(3))
    for enabled in (True, False, True):
        write(store, "ns", {"schema": {"hidden": {"type": "int", "filterable": enabled}}})
        step(store)
        step(store)
        assert_like_the_scan(store)
    assert states(store) == {(FILTERS, "hidden"): [BUILDING_SET]}
    finish(store)
    assert_like_a_rebuild(store)


def test_entries_that_were_left_alone_are_deleted_before_a_set_is_built_again(store):
    filled(store, random.Random(19))
    write(store, "ns", {"schema": {"tag": {"type": "string", "filterable": False}}})
    write(store, "ns", {"patch_by_filter": {"filters": ["id", "Gte", 0], "patch": {"tag": "c"}}})
    write(store, "ns", {"schema": {"tag": {"type": "string", "filterable": True}}})
    assert states(store) == {(FILTERS, "tag"): [BUILDING_SET]}
    finish(store)
    assert_like_the_scan(store)
    assert_like_a_rebuild(store)


def test_an_attribute_dropped_and_declared_again_during_the_build(store):
    filled(store, random.Random(4))
    write(store, "ns", {"schema": {"body": {"type": "string", "full_text_search": OPTIONS[1]}}})
    step(store)
    write(store, "ns", {"schema": {"body": {"drop": True}}})
    assert states(store) == {}
    assert_like_the_scan(store, queries=[QUERIES[4], QUERIES[6]])
    body = {"schema": {"body": {"type": "string", "full_text_search": OPTIONS[2]}}}
    write(store, "ns", body | {"patch_rows": [{"id": i, "body": "reefs"} for i in range(5)]})
    assert states(store) == {}
    assert_like_the_scan(store)
    assert_like_a_rebuild(store)


@pytest.mark.parametrize("operation", ["copy_from_namespace", "branch_from_namespace"])
def test_a_copy_made_during_a_build_finishes_it_itself(store, operation):
    filled(store, random.Random(5))
    change = {"body": {"type": "string", "full_text_search": OPTIONS[1]}}
    write(store, "ns", {"schema": change | {"hidden": {"type": "int", "filterable": True}}})
    for _ in range(4):
        step(store)
    write(store, "twin", {operation: "ns"})
    assert (builder.BUILD, "twin") in store.worker._waiting
    assert states(store, "twin") == states(store)
    write(store, "twin", {"deletes": [1, 59], "upsert_rows": [row(random.Random(6), 2)]})
    for name in ("twin", "ns"):
        assert_like_the_scan(store, name)
        finish(store, name)
        assert_like_the_scan(store, name)
        assert info_of(store, name)["wanted_schema"]["body"]["full_text_search"] == OPTIONS[1]
        assert_like_a_rebuild(store, name)


def test_a_namespace_deleted_during_a_build(store):
    filled(store, random.Random(7))
    write(store, "ns", {"schema": {"body": {"type": "string", "full_text_search": OPTIONS[1]}}})
    step(store)
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='ns'")
        for table in ("field_sets", *index.TABLES):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    assert builder.run_sets(store, "ns") is False
    filled(store, random.Random(7))
    assert_like_the_scan(store)


def test_an_encrypted_namespace_follows_a_change_at_once(store, tmp_path, monkeypatch):
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    sealed = Store(tmp_path / "sealed.db")
    layout = {"encryption": {"mode": "customer-managed", "key_name": "k"}}
    rows = [row(random.Random(8), i) for i in range(30)]
    write(sealed, "ns", {"schema": SCHEMA, "upsert_rows": rows, **layout})
    write(sealed, "ns", {"schema": {"body": {"type": "string", "full_text_search": OPTIONS[1]}}})
    info = info_of(sealed)
    assert info["schema"] == info["wanted_schema"]
    assert info["schema"]["body"]["full_text_search"] == OPTIONS[1]
    assert states(sealed) == {}


def test_a_change_is_effective_at_once_without_an_index_or_with_few_documents(store, monkeypatch):
    changed = {"schema": {"body": {"type": "string", "full_text_search": OPTIONS[1]}}}
    filled(store, random.Random(9), count=4)
    write(store, "ns", changed)
    assert states(store) == {}
    assert info_of(store)["schema"]["body"]["full_text_search"] == OPTIONS[1]
    assert_like_a_rebuild(store)
    write(store, "ns", {"upsert_rows": [row(random.Random(9), i) for i in range(40)]})
    monkeypatch.setenv("REEF_INDEX", "0")
    write(store, "ns", {"schema": {"body": {"type": "string", "full_text_search": OPTIONS[2]}}})
    assert info_of(store)["schema"]["body"]["full_text_search"] == OPTIONS[2]


def test_a_store_without_a_worker_builds_before_the_write_returns(tmp_path):
    store = Store(tmp_path / "x.db")
    filled(store, random.Random(10))
    write(store, "ns", {"schema": {"body": {"type": "string", "full_text_search": OPTIONS[1]}}})
    assert states(store) == {(TEXT, "body"): [SERVING]}
    assert info_of(store)["schema"]["body"]["full_text_search"] == OPTIONS[1]
    write(store, "ns", {"schema": {"body": {"type": "string", "full_text_search": OPTIONS[2]}}})
    assert states(store) == {}
    assert_like_a_rebuild(store)


def test_a_worker_without_the_job_leaves_the_build_to_the_request(tmp_path):
    store = Store(tmp_path / "x.db")
    store.worker = Worker(store, {MAINTAIN: None})
    filled(store, random.Random(11))
    write(store, "ns", {"schema": {"body": {"type": "string", "full_text_search": OPTIONS[1]}}})
    assert states(store) == {}
    assert_like_the_scan(store)
    assert_like_a_rebuild(store)


def test_a_restart_goes_on_with_a_build(store, tmp_path):
    filled(store, random.Random(12))
    write(store, "ns", {"schema": {"body": {"type": "string", "full_text_search": OPTIONS[1]}}})
    for _ in range(5):
        step(store)
    with store.transaction() as db:
        (cursor,) = [one.cursor for one in field_sets(db, "ns") if one.state == BUILDING_SET]
    assert cursor is not None
    again = Store(tmp_path / "x.db")
    assert_like_the_scan(again)
    index.backfill(again)
    assert states(again) == {(TEXT, "body"): [SERVING]}
    assert verified(again, "ns") == []


@pytest.mark.parametrize("changed", ["body", "share"])
@pytest.mark.parametrize("when", ["building", "built"])
def test_an_older_release_distrusts_the_index_and_leaves_no_trace(store, when, changed):
    """Check an older release, which compares its schema signature and rebuilds under the plain names."""
    filled(store, random.Random(13))
    change = {
        "body": {"type": "string", "full_text_search": OPTIONS[1]},
        "share": {"type": "float", "filterable": True},
    }
    write(store, "ns", {"schema": {changed: change[changed]}})
    step(store)
    if when == "built":
        finish(store)
    with store.transaction(write=True) as db:
        info = store.info(db, "ns")
        plain = index.signature(info["wanted_schema"], None)
        meta = "SELECT signature FROM index_meta WHERE name='ns'"
        trusted = (when, changed) == ("built", "share")
        assert (db.execute(meta).fetchone()[0] == plain) is trusted
        for table in (*index.TABLES, "index_builds"):
            db.execute(f"DELETE FROM {table} WHERE name='ns'")
        db.execute("INSERT INTO index_meta VALUES('ns',6,60,?,0,randomblob(16))", (plain,))
        rows = list(store.documents(db, "ns"))
        for structure in (index.attributes, ordered, text_index):
            structure.insert(db, "ns", structure.fields(info["wanted_schema"]), rows)
    assert_like_the_scan(store)
    assert info_of(store)["schema"] == info_of(store)["wanted_schema"]
    index.backfill(store)
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM field_sets").fetchone()[0] == 0


def test_the_switch_reaches_the_readers_of_a_pinned_namespace(store):
    filled(store, random.Random(14))
    pin = "SELECT generation FROM pins WHERE name='ns'"
    with store.transaction(write=True) as db:
        db.execute("INSERT INTO pins(name,workers) VALUES('ns',1)")
    write(store, "ns", {"schema": {"body": {"type": "string", "full_text_search": OPTIONS[1]}}})
    generations = []
    while info_of(store)["schema"]["body"]["full_text_search"] is True:
        with store.transaction() as db:
            generations.append(db.execute(pin).fetchone()[0])
        step(store)
    with store.transaction() as db:
        assert db.execute(pin).fetchone()[0] not in generations
    assert len(set(generations)) == 1


def test_an_older_database_opened_read_only(store):
    filled(store, random.Random(15))
    with closing(sqlite3.connect(store.path)) as db:
        db.execute("DROP TABLE field_sets")
        db.commit()
    assert info_of(Store(store.path, read_only=True))["schema"]["body"] == SCHEMA["body"] | {
        "filterable": False
    }


def test_long_strings_are_refused_when_filters_are_enabled(store, monkeypatch):
    rows = [{"id": i, "plain": "x"} for i in range(30)] + [{"id": 30, "plain": "x" * 5000}]
    write(store, "ns", {"schema": SCHEMA, "upsert_rows": rows})
    enable = {"plain": {"type": "string", "filterable": True}}
    with pytest.raises(ValueError, match="Invalid value for plain: String exceeds"):
        store.update_schema("ns", enable)
    assert states(store) == {}
    store.submit("ns", {"schema": enable, "upsert_rows": [{"id": 30, "plain": "short"}]})
    assert states(store) == {(FILTERS, "plain"): [BUILDING_SET]}


def test_strings_are_checked_before_the_write_lock_unless_a_write_comes_between(store, monkeypatch):
    filled(store, random.Random(16))
    checks, check = [], Store._check_strings

    def spied(self, db, *args):
        checks.append(db.in_transaction and hasattr(db, "lock_wait"))
        check(self, db, *args)
        if len(checks) == 1 and between:
            write(store, "ns", between)

    monkeypatch.setattr(Store, "_check_strings", spied)
    between = None
    store.update_schema("ns", {"plain": {"type": "string", "filterable": True}})
    assert checks == [False]
    write(store, "ns", {"schema": {"plain": {"type": "string", "filterable": False}}})
    checks.clear()
    between = {"upsert_rows": [{"id": 500, "plain": "x" * 5000}]}
    with pytest.raises(ValueError, match="String exceeds"):
        store.update_schema("ns", {"plain": {"type": "string", "filterable": True}})
    assert checks == [False, True]


def test_writers_get_the_lock_between_the_steps_of_a_worker(tmp_path):
    store = Store(tmp_path / "x.db")
    rng = random.Random(17)
    write(store, "ns", {"schema": SCHEMA, "upsert_rows": [row(rng, i) for i in range(1500)]})
    worker = Worker(
        store,
        {builder.BUILD: lambda name, stop: builder.run_sets(store, name, stop), MAINTAIN: print},
    )
    worker.start()
    try:
        store.update_schema("ns", {"body": {"type": "string", "full_text_search": OPTIONS[1]}})
        written = 0
        while not worker.wait_idle(0):
            store.submit("ns", {"upsert_rows": [row(rng, rng.randrange(1600))]})
            written += 1
        assert written > 1
    finally:
        worker.stop(10)
    assert states(store) == {(TEXT, "body"): [SERVING]}
    assert verified(store, "ns") == []


def test_a_build_stops_between_two_steps(store):
    filled(store, random.Random(18))
    write(store, "ns", {"schema": {"body": {"type": "string", "full_text_search": OPTIONS[1]}}})
    stop = threading.Event()
    stop.set()
    started = time.monotonic()
    assert builder.run_sets(store, "ns", stop) is False
    assert time.monotonic() - started < 5
    assert states(store) == {(TEXT, "body"): ["building", "serving"]}
    assert builder.run_sets(store, "ns") is True
    assert states(store) == {(TEXT, "body"): [SERVING]}


def test_the_server_answers_a_schema_change_before_it_is_built(client, monkeypatch):
    url = "/v2/namespaces/ns"
    rows = [{"id": i, "body": "café" if i % 2 else "cafe"} for i in range(60)]
    schema = {"id": "uint", "body": SCHEMA["body"]}
    assert client.post(url, json={"schema": schema, "upsert_rows": rows}).is_success
    settle(client)
    may_build, build = threading.Event(), builder.run_sets

    def held_back(*args):
        may_build.wait(30)
        return build(*args)

    monkeypatch.setattr(builder, "run_sets", held_back)
    options = {"ascii_folding": True}
    change = {"body": {"type": "string", "full_text_search": options}}
    query = {"rank_by": ["body", "BM25", "cafe"], "limit": 100}

    def shown():
        found = client.get("/v1/namespaces/ns/schema").json(), client.get(f"{url}/metadata").json()
        for schema in (found[0], found[1]["schema"]):
            assert schema["body"]["full_text_search"]["ascii_folding"] is True
        return found[1]["index"], len(client.post(f"{url}/query", json=query).json()["rows"])

    try:
        answer = client.post("/v1/namespaces/ns/schema", json=change)
        assert answer.json()["body"]["full_text_search"]["ascii_folding"] is True
        status, matches = shown()
        assert (status["status"], status["unindexed_rows"], matches) == ("updating", 60, 30)
        assert status["unindexed_bytes"] > 0
        output = io.BytesIO()
        export.dump(client.app.state.startup.store, "ns", output)
        header = json.loads(output.getvalue().split(b"\n")[0])
        assert header["schema"]["body"]["full_text_search"] == options
    finally:
        may_build.set()
    settle(client)
    assert shown() == ({"status": "up-to-date"}, 60)


RETYPED = {
    "string": ["reef", "kelp"],
    "int": [3, 4],
    "float": [1.5, 2.5],
    "bool": [True, False],
    "datetime": ["2025-01-31T10:00:00Z", "2025-02-28T10:00:00Z"],
    "[]string": [["reef", "kelp"], ["tide"]],
    "[]int": [[1, 2], [3]],
}


@pytest.mark.parametrize("pending", [False, True])
@pytest.mark.parametrize("old", ["text", "words", *RETYPED])
def test_an_attribute_may_be_dropped_and_come_back_with_another_type(store, old, pending):
    """Check that the new type is the one its values show, also while the index is still being built."""
    kind = {"text": "string", "words": "[]string"}.get(old, old)
    for new, values in RETYPED.items():
        if new == "datetime":
            continue
        name = f"{old.removeprefix('[]')}-{len(old)}-{new.removeprefix('[]')}-{len(new)}"
        rows = [{"id": i, "a": RETYPED[kind][i % 2]} for i in range(12)]
        spec = {"type": kind, "filterable": True}
        if old in ("text", "words"):
            spec["full_text_search"] = True
        write(store, name, {"schema": {"id": "uint", "a": spec}, "upsert_rows": rows})
        if pending:
            changed = spec | ({"full_text_search": OPTIONS[1]} if old in ("text", "words") else {})
            changed["filterable"] = False
            write(store, name, {"schema": {"a": changed}})
            write(store, name, {"schema": {"a": spec}})
        again = [{"id": i, "a": values[i % 2]} for i in range(3)]
        write(store, name, {"schema": {"a": {"drop": True}}, "upsert_rows": again})
        write(store, name, {"upsert_rows": [{"id": 20, "a": values[0]}]})
        builder.run_sets(store, name)
        assert verified(store, name) == []
        body = {"rank_by": ["id", "asc"], "limit": 50, "include_attributes": True}
        with store.transaction() as db:
            info = store.info(db, name)
            assert info["schema"]["a"]["type"] == new
            found = search(IndexedSource(store, db, info), body, info["schema"], info["metric"])
        assert [row["id"] for row in found[0]["rows"] if row.get("a") is not None] == [0, 1, 2, 20]
