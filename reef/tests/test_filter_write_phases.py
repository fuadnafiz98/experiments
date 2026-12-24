"""Filter writes in two phases, the queue of writers, the revision of a namespace, and pin flags."""

import base64
import copy
import json
import os
import random
import sqlite3
import stat
import threading
from collections import Counter
from contextlib import closing
from types import SimpleNamespace

import pytest
from conftest import verified, write

from reef import index, index_meta, metrics, operations, readers, writes
from reef.layout import Codec, read_layout
from reef.schema import merge_schema
from reef.store import (
    FILTER_WRITES_LOCKED,
    FilterRows,
    Missing,
    PinMemory,
    Rows,
    Store,
    WriteBusy,
    WriteQueue,
    encode,
)

SCHEMA = {
    "id": "uint",
    "n": "int",
    "s": "string",
    "tags": "[]string",
    "nums": "[]int",
    "hidden": {"type": "string", "filterable": False},
    "text": {"type": "string", "full_text_search": True},
    "vector": {"type": "[2]f32", "ann": True},
    "half": {"type": "[3]f16", "ann": True},
    "sparse": "{}f16",
}
KINDS = {"uint": list(range(12)), "string": [str(n) for n in range(6)] + list("abcdé,")}


# --------------------------------------------------------------------------------------------------
# Both ways to evaluate the filters.


def state(store, name="ns"):
    """Schema, metric and documents of a namespace, or None."""
    with store.transaction() as db:
        info = store.info(db, name, optional=True)
        if info is None:
            return None
        return info["schema"], info["metric"], list(store.documents(db, name))


def outcome(store, body, name="ns"):
    """The answer to a write as text, member order included, or its error."""
    try:
        answer = store.submit(name, copy.deepcopy(body))
    except Exception as error:
        return type(error).__name__, str(error)
    answer.pop("performance", None)
    return json.dumps(answer)


def document(rng, key):
    row = {
        "id": key,
        "vector": [rng.random(), rng.random()],
        "n": rng.choice([None, 0, 1, 2, 3]),
        "s": rng.choice(["w", "x", 'a "vector":[1,2]', "é", None]),
        "tags": rng.choice([None, [], ["x"], ["x", "y"], ["y", "z"]]),
        "nums": rng.choice([None, [1], [1, 2], [2]]),
        "hidden": rng.choice(["h", "hh"]),
        "text": rng.choice(["coral reef", "kelp", 'say ,"vector":[ now', None]),
        "half": [rng.random(), 0.2, 0.3],
        "sparse": rng.choice([None, {"half": 1.0, "vector": 0.5}]),
    }
    always = {"id", "vector", "half"}
    return {name: value for name, value in row.items() if name in always or rng.random() < 0.8}


def expression(rng, keys):
    leaves = [
        ["n", rng.choice(["Eq", "NotEq", "Lt", "Gte"]), rng.choice([0, 1, 2, None])],
        ["s", rng.choice(["Eq", "Glob"]), rng.choice(["w", "x", 'a "vector":[1,2]'])],
        ["tags", "Contains", "x"],
        ["nums", "Lt", rng.choice([[1, 2], [1, None]])],
        ["id", "In", rng.sample(keys, 5)],
        ["text", "ContainsAllTokens", "reef"],
        ["vector", "Eq", None],
        ["n", "Eq", {"$ref_new": "n"}],
    ]
    weights = [6, 3, 3, 1, 5, 2, 0.3, 0.2]
    expr = rng.choices(leaves, weights)[0]
    roll = rng.random()
    if roll < 0.2:
        return ["Not", expr]
    if roll < 0.4:
        return [rng.choice(["And", "Or"]), [expr, rng.choices(leaves, weights)[0]]]
    return expr


def request(rng, keys):
    """A write with at least one filter operation, most of them valid."""
    fresh = rng.sample(keys, len(keys))
    body = {}
    roll = rng.random()
    if roll < 0.6:
        body["delete_by_filter"] = expression(rng, keys)
    if roll > 0.45:
        patch = rng.choice([{"n": 5}, {"s": "patched", "n": None}, {"extra": 1.5}, {"tags": ["x"]}, {}])
        if rng.random() < 0.05:
            patch = {"vector": [1, 2]}
        body["patch_by_filter"] = {"filters": expression(rng, keys), "patch": patch}
    for name in ("delete_by_filter_allow_partial", "patch_by_filter_allow_partial"):
        if rng.random() < 0.5:
            body[name] = True
    if rng.random() < 0.3:
        body["upsert_rows"] = [document(rng, fresh.pop()) for _ in range(rng.randint(1, 3))]
    if rng.random() < 0.3:
        body["patch_rows"] = [{"id": fresh.pop(), "n": rng.randint(0, 3)} for _ in range(2)]
    if rng.random() < 0.3:
        body["deletes"] = [fresh.pop(), fresh.pop()]
    if rng.random() < 0.05:
        body["deletes"] = [None]
    for name in ("upsert_condition", "patch_condition", "delete_condition"):
        if rng.random() < 0.2:
            body[name] = rng.choice([["n", "Gte", 1], ["n", "Lt", {"$ref_new": "n"}], ["s", "Eq", "w"]])
    if rng.random() < 0.5:
        body["return_affected_ids"] = True
    if rng.random() < 0.1:
        body["schema"] = rng.choice([{"s": {"drop": True}}, {"extra": "float"}, {"n": "string"}])
    if rng.random() < 0.03:
        body["unknown"] = 1
    return body


def pair(tmp_path, monkeypatch):
    """A store that evaluates filters under the lock, and one that does so before."""
    before = Store(tmp_path / "phases.db")
    monkeypatch.setenv("REEF_FILTER_WRITES", "locked")
    locked = Store(tmp_path / "locked.db")
    assert locked.filter_writes == FILTER_WRITES_LOCKED
    return locked, before


def counted_snapshots(monkeypatch):
    """Counts how often the first phase ran, and the second applied the request again."""
    tally = Counter()
    evaluate, plan = Store._evaluate_filters, Store._plan

    def evaluated(self, name, body, prepared):
        snapshot = evaluate(self, name, body, prepared)
        tally["snapshot" if snapshot else "none"] += 1
        return snapshot

    def planned(self, *args):
        tally["applied again"] += isinstance(args[-1], writes.Selection)
        return plan(self, *args)

    monkeypatch.setattr(Store, "_evaluate_filters", evaluated)
    monkeypatch.setattr(Store, "_plan", planned)
    return tally


@pytest.mark.parametrize("again", [False, True], ids=["reused", "applied-again"])
@pytest.mark.parametrize("seed", [1, 2, 3])
def test_two_phases_answer_like_the_locked_evaluation(tmp_path, monkeypatch, seed, again):
    """Without other writes in between, every answer, error, document and index entry is the same."""
    rng = random.Random(seed)
    locked, before = pair(tmp_path, monkeypatch)
    tally = counted_snapshots(monkeypatch)
    if again:
        # No two stamps are equal, so the second phase never takes over the plan of the first.
        real = index_meta.state_stamp
        monkeypatch.setattr(
            index_meta, "state_stamp", lambda *args: (stamp := real(*args)) and (object(), stamp)
        )
    answers = Counter()
    for step in range(400):
        if step % 25 == 0:
            keys = KINDS[rng.choice(list(KINDS))]
            schema = SCHEMA | {"id": "string" if isinstance(keys[0], str) else "uint"}
            rows = [document(rng, key) for key in keys]
            created = {"upsert_rows": rows, "schema": schema, "distance_metric": "cosine_distance"}
            for store in (locked, before):
                with store.transaction(write=True) as db:
                    db.execute("DELETE FROM namespaces")
                store.submit("ns", copy.deepcopy(created))
        body = request(rng, keys)
        limits = {name: rng.choice([1, 2, 3, 100]) for name in writes.FILTER_LIMITS}
        monkeypatch.setattr(writes, "FILTER_LIMITS", limits)
        expected = outcome(locked, body)
        assert outcome(before, body) == expected, (step, limits, body)
        assert state(before) == state(locked), (step, body)
        assert verified(before, "ns") == [], (step, body)
        answers["ok" if isinstance(expected, str) else "refused"] += 1
        answers["remaining"] += 'rows_remaining": true' in expected
    assert answers["ok"] > 200 and answers["refused"] > 20 and answers["remaining"] > 20, answers
    assert tally["snapshot"] > 200
    assert tally["applied again"] == (tally["snapshot"] if again else 0)


@pytest.mark.parametrize("operation", ["delete_by_filter", "patch_by_filter"])
@pytest.mark.parametrize("partial", [False, True])
@pytest.mark.parametrize("matching", [3, 4])
def test_the_limit_and_one_more(tmp_path, monkeypatch, operation, partial, matching):
    monkeypatch.setattr(writes, "FILTER_LIMITS", dict.fromkeys(writes.FILTER_LIMITS, 3))
    rows = [{"id": n, "n": int(n < matching), "s": "x" * 50} for n in range(9)]
    expr = ["n", "Eq", 1]
    body = {operation: expr if operation.startswith("d") else {"filters": expr, "patch": {"n": 2}}}
    if partial:
        body[f"{operation}_allow_partial"] = True
    answers = []
    for store in pair(tmp_path, monkeypatch):
        store.submit("ns", {"upsert_rows": rows})
        answers.append(outcome(store, body))
    assert answers[0] == answers[1]
    if matching == 4 and not partial:
        assert answers[0] == ("ValueError", f"{operation} can modify at most 3 documents")
        return
    answer = json.loads(answers[0])
    assert answer["rows_affected"] == 3 and answer.get("rows_remaining") == (
        matching == 4 if partial else None
    )
    # A scan that stopped at the limit is billed for every row, as one that did not.
    assert answer["billing"]["query"]["billable_logical_bytes_queried"] == 9 * (8 + 8 + 50)


def test_vectors_that_no_filter_names_are_cut_but_billed(tmp_path):
    store = Store(tmp_path / "x.db")
    rng = random.Random(4)
    rows = [document(rng, key) for key in range(40)]
    store.submit("ns", {"upsert_rows": rows, "schema": SCHEMA, "distance_metric": "cosine_distance"})
    body = {"delete_by_filter": ["n", "Eq", 1]}
    with store.transaction() as db:
        info = store.info(db, "ns")
        codec = Codec(read_layout(db, "ns"), store.keys)
        lean = FilterRows(db, "ns", codec, body, info["schema"])
        whole = Rows(db, "ns", codec)
        cut = dict(lean.items())
        assert all(row["vector"] == row["half"] == () for row in cut.values())
        assert list(cut) == list(whole)
        for key, row in whole.items():
            assert row.keys() == cut[key].keys() and lean.get(key) == row
        assert lean.queried(info["schema"]) == whole.queried(info["schema"])
        assert dict(lean.some([3, 99, "4"])) == {3: cut[3]}


# --------------------------------------------------------------------------------------------------
# Other writes between the phases.


def between(monkeypatch, action):
    """Run `action(store)` once, after the next first phase and before its write lock."""
    evaluate, pending = Store._evaluate_filters, [action]
    seen = SimpleNamespace(snapshot=None)

    def evaluated(self, name, body, prepared):
        snapshot = evaluate(self, name, body, prepared)
        if pending:
            seen.snapshot = snapshot
            pending.pop()(self)
        return snapshot

    monkeypatch.setattr(Store, "_evaluate_filters", evaluated)
    return seen


@pytest.mark.parametrize("seed", range(40))
def test_writes_in_between_are_kept(tmp_path, monkeypatch, seed):
    """The outcome is that of the locked evaluation, afterwards, on the ids found before."""
    rng = random.Random(seed)
    keys = KINDS["uint"]
    created = {
        "upsert_rows": [document(rng, key) for key in keys[:9]],
        "schema": SCHEMA,
        "distance_metric": "cosine_distance",
    }
    others = []
    for _ in range(rng.randint(1, 3)):
        kind = rng.choice(["upsert_rows", "patch_rows", "deletes"])
        chosen = rng.sample(keys, 3)
        others.append(
            {
                "upsert_rows": {"upsert_rows": [document(rng, key) for key in chosen]},
                "patch_rows": {"patch_rows": [{"id": key, "n": rng.randint(0, 3)} for key in chosen]},
                "deletes": {"deletes": chosen},
            }[kind]
        )
    body = {}
    while not body or {"schema", "unknown"} & body.keys():
        body = request(rng, keys)
    reference, store = pair(tmp_path, monkeypatch)
    for each in (reference, store):
        each.submit("ns", copy.deepcopy(created))
    for other in others:
        reference.submit("ns", copy.deepcopy(other))

    def interfere(store):
        for other in others:
            write(store, "ns", copy.deepcopy(other))

    seen = between(monkeypatch, interfere)
    answer = outcome(store, body)
    if seen.snapshot is None:
        assert isinstance(answer, tuple)  # Refused in the first phase.
        return
    ids = seen.snapshot.selection.ids
    limited = copy.deepcopy(body)
    if "delete_by_filter" in body:
        found = ["id", "In", ids["delete_by_filter"]]
        limited["delete_by_filter"] = ["And", [found, body["delete_by_filter"]]]
    if "patch_by_filter" in body:
        found = ["id", "In", ids["patch_by_filter"]]
        limited["patch_by_filter"]["filters"] = ["And", [found, body["patch_by_filter"]["filters"]]]
    monkeypatch.undo()
    monkeypatch.setenv("REEF_FILTER_WRITES", "locked")
    expected = outcome(reference, limited)
    assert state(store) == state(reference)
    assert verified(store, "ns") == []
    if isinstance(expected, tuple):
        assert answer == expected
        return
    answer, expected = json.loads(answer), json.loads(expected)
    for each in (answer, expected):
        # Billed for the rows read before, which the reference never saw.
        each["billing"]["query"].pop("billable_logical_bytes_queried")
    assert answer == expected


def test_rows_that_stop_or_begin_to_match_in_between(tmp_path, monkeypatch):
    store = Store(tmp_path / "x.db")
    store.submit("ns", {"upsert_rows": [{"id": n, "n": int(n < 4)} for n in range(8)]})

    def interfere(store):
        store.submit("ns", {"patch_rows": [{"id": 0, "n": 9}, {"id": 7, "n": 1}], "deletes": [1]})

    between(monkeypatch, interfere)
    answer = store.submit("ns", {"delete_by_filter": ["n", "Eq", 1], "return_affected_ids": True})
    assert answer["deleted_ids"] == [2, 3]
    assert [row["id"] for row in state(store)[2]] == [0, 4, 5, 6, 7]


def recreate(store):
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='ns'")
    store.submit("ns", {"upsert_rows": [{"id": 1, "n": 2, "s": "new"}, {"id": 5, "n": 1}]})


@pytest.mark.parametrize(
    "action, left",
    [
        # The first phase chose ids 1 and 2. Only 1 exists in the new namespace, and no longer matches.
        (recreate, [1, 5]),
        (lambda store: store.submit("ns", {"schema": {"n": {"filterable": False}}}), "not filterable"),
        (lambda store: store.submit("ns", {"schema": {"more": "string"}}), [3]),
        (lambda store: store.submit("other", {"upsert_rows": [{"id": 1}]}), [3]),
    ],
    ids=["recreated", "no longer filterable", "attribute added", "another namespace"],
)
def test_the_namespace_changes_in_between(tmp_path, monkeypatch, action, left):
    store = Store(tmp_path / "x.db")
    store.submit("ns", {"upsert_rows": [{"id": n, "n": n // 3, "s": "o"} for n in (1, 2, 3)]})
    write(store, "ns", {"patch_columns": {"id": [1, 2], "n": [1, 1]}})
    write(store, "ns", {"patch_columns": {"id": [3], "n": [0]}})
    between(monkeypatch, action)
    body = {"delete_by_filter": ["n", "Eq", 1]}
    if isinstance(left, str):
        with pytest.raises(ValueError, match=left):
            store.submit("ns", body)
        assert len(state(store)[2]) == 3
    else:
        store.submit("ns", body)
        assert [row["id"] for row in state(store)[2]] == left
    assert verified(store, "ns") == []


def test_the_namespace_goes_away_in_between(tmp_path, monkeypatch):
    store = Store(tmp_path / "x.db")

    def drop(store):
        with store.transaction(write=True) as db:
            db.execute("DELETE FROM namespaces WHERE name='ns'")

    for body, created in (
        ({"delete_by_filter": ["n", "Eq", 1]}, False),
        ({"delete_by_filter": ["n", "Eq", 1], "upsert_rows": [{"id": 9, "n": 1}]}, True),
    ):
        store.submit("ns", {"upsert_rows": [{"id": 1, "n": 1}]})
        with monkeypatch.context() as patched:
            between(patched, drop)
            if created:
                assert store.submit("ns", body)["rows_affected"] == 1
            else:
                with pytest.raises(Missing):
                    store.submit("ns", body)
        found = state(store)
        assert (found and [row["id"] for row in found[2]]) == ([9] if created else None)


def test_read_only_in_between(tmp_path, monkeypatch):
    store = Store(tmp_path / "x.db")
    store.submit("ns", {"upsert_rows": [{"id": 1, "n": 1}]})

    def protect(store):
        with store.transaction(write=True) as db:
            db.execute("UPDATE namespaces SET read_only=1")

    between(monkeypatch, protect)
    with pytest.raises(ValueError, match="read-only"):
        store.submit("ns", {"delete_by_filter": ["n", "Eq", 1]})
    assert len(state(store)[2]) == 1


def test_other_writers_go_on_while_the_filter_reads(tmp_path, monkeypatch):
    """The scan holds no lock: a write from inside it succeeds, and is not lost."""
    store = Store(tmp_path / "x.db")
    store.write_queue.wait = 0
    store.submit("ns", {"upsert_rows": [{"id": n, "n": 1, "s": "a"} for n in range(5)]})
    scan, posted = FilterRows._scan, []

    def scanning(self):
        for item in scan(self):
            if not posted:
                posted.append(store.submit("other", {"upsert_rows": [{"id": 1}]}))
                posted.append(store.submit("ns", {"patch_rows": [{"id": 4, "s": "b"}]}))
            yield item

    monkeypatch.setattr(FilterRows, "_scan", scanning)
    store.submit("ns", {"patch_by_filter": {"filters": ["n", "Eq", 1], "patch": {"n": 2}}})
    assert len(posted) == 2 and state(store, "other")[2] == [{"id": 1}]
    assert state(store)[2][4] == {"id": 4, "n": 2, "s": "b"}


# --------------------------------------------------------------------------------------------------
# When the filters stay under the lock.


def test_ids_with_the_same_text(tmp_path):
    """A key names one document, whether its id is a number or a string."""
    store = Store(tmp_path / "x.db")
    store.submit("ns", {"upsert_rows": [{"id": 1, "v": 1}]})
    with store.transaction(write=True) as db:
        codec = Codec(read_layout(db, "ns"), store.keys)
        store.insert(db, "ns", codec, "7", encode({"id": "7", "v": 1}))
    answer = store.submit("ns", {"delete_by_filter": ["v", "Eq", 1], "return_affected_ids": True})
    assert answer["deleted_ids"] == [1, "7"] and state(store)[2] == []


@pytest.fixture
def keyed(tmp_path, monkeypatch):
    keyfile = tmp_path / "keys"
    keyfile.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keyfile))


def test_namespaces_without_a_revision_are_read_under_the_lock(tmp_path, keyed, monkeypatch):
    tally = counted_snapshots(monkeypatch)
    store = Store(tmp_path / "x.db")
    rows = [{"id": n, "n": n % 2} for n in range(6)]
    encryption = {"mode": "customer-managed", "key_name": "k"}
    store.submit("sealed", {"upsert_rows": rows, "encryption": encryption})
    monkeypatch.setenv("REEF_INDEX", "0")
    store.submit("plain", {"upsert_rows": rows})
    for name in ("sealed", "plain"):
        store.submit(name, {"delete_by_filter": ["n", "Eq", 1]})
        assert [row["id"] for row in state(store, name)[2]] == [0, 2, 4]
    assert tally["snapshot"] == 0


def test_only_the_two_values_are_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_FILTER_WRITES", "sometimes")
    with pytest.raises(ValueError, match="REEF_FILTER_WRITES"):
        Store(tmp_path / "x.db")


def test_asynchronous_writes_take_no_filters(tmp_path):
    """They are copies, so nothing in them reads rows by a filter."""
    store = Store(tmp_path / "x.db")
    store.submit("ns", {"upsert_rows": [{"id": 1}]})
    with pytest.raises(ValueError, match="standalone copy"):
        operations.enqueue(
            store, "copy", {"copy_from_namespace": "ns", "delete_by_filter": ["id", "Eq", 1]}
        )


def test_the_caller_keeps_its_schema():
    schema = merge_schema({}, {"id": "uint"}, None)
    before = copy.deepcopy(schema)
    applied = writes.apply({}, {"upsert_rows": [{"id": 1, "new": "x"}]}, schema, None)
    assert schema == before and applied.schema.keys() == {"id", "new"}


def test_patching_an_embedding_source_names_the_way_out():
    schema = {"text": {"type": "string", "embed": {"model": "any", "attribute": "embed_text"}}}
    with pytest.raises(ValueError) as refused:
        writes.apply({}, {"patch_rows": [{"id": 1, "text": "x"}]}, schema, None)
    assert str(refused.value) == (
        "cannot patch embedding source 'text': upsert the whole row so that it is embedded again"
    )


# --------------------------------------------------------------------------------------------------
# The revision.


def stamp(store, name="ns"):
    with store.transaction() as db:
        return index_meta.state_stamp(db, name)


def revision(store):
    with store.transaction() as db:
        return db.execute("SELECT rev FROM namespace_sizes WHERE name='ns'").fetchone()[0]


def test_every_change_gives_another_stamp(tmp_path):
    store = Store(tmp_path / "x.db")
    rows = [{"id": n, "n": n} for n in range(5)]
    store.submit("ns", {"upsert_rows": rows})

    def rebuilt(store):
        with store.transaction(write=True) as db:
            index.rebuild(store, db, "ns")

    def upgraded(store):
        with store.transaction(write=True) as db:
            index.upgrade(store, db, "ns")

    def unindexed(store):
        with store.transaction(write=True) as db:
            index.drop(db, "ns")

    def replaced(store):
        with store.transaction(write=True) as db:
            db.execute("DELETE FROM namespaces")
        store.submit("ns", {"upsert_rows": rows})

    seen = [stamp(store)]
    revisions = [revision(store)]
    for change in (
        lambda store: store.submit("ns", {"upsert_rows": rows[:1]}),
        lambda store: store.submit("ns", {"deletes": [4]}),
        lambda store: store.submit("ns", {"schema": {"extra": "string"}}),
        rebuilt,
        upgraded,
        unindexed,
        rebuilt,
        lambda store: store.submit("ns", {"patch_rows": [{"id": 1, "n": 7}]}),
    ):
        change(store)
        seen.append(stamp(store))
        revisions.append(revision(store))
        assert seen[-1] is not None
    replaced(store)
    seen.append(stamp(store))
    assert len(set(seen)) == len(seen)
    assert revisions == sorted(revisions)
    store.submit("other", {"upsert_rows": rows})
    store.submit("ns", {"deletes": [99]})
    assert stamp(store) == seen[-1]
    assert stamp(store, "none") is None


def test_a_recreated_namespace_has_another_stamp_without_an_index(tmp_path):
    """The lifetime alone tells it apart: the documents, schema and revision are the same."""
    store = Store(tmp_path / "x.db")
    stamps = []
    for _ in range(2):
        store.submit("ns", {"upsert_rows": [{"id": 1, "n": 1}]})
        with store.transaction(write=True) as db:
            index.drop(db, "ns")
        stamps.append(stamp(store))
        with store.transaction(write=True) as db:
            db.execute("DELETE FROM namespaces")
    first, second = stamps
    assert first[0] != second[0] and first[1:] == second[1:]


OLD_SIZES = """
CREATE TABLE old(name TEXT PRIMARY KEY REFERENCES namespaces ON DELETE CASCADE,
    docs INTEGER NOT NULL, bytes INTEGER NOT NULL);
INSERT INTO old SELECT name,docs,bytes FROM namespace_sizes;
DROP TRIGGER size_insert;
DROP TRIGGER size_delete;
DROP TABLE namespace_sizes;
ALTER TABLE old RENAME TO namespace_sizes;
CREATE TRIGGER size_insert AFTER INSERT ON docs BEGIN
    UPDATE namespace_sizes SET docs=docs+1,bytes=bytes+
        coalesce((SELECT length(body) FROM payloads WHERE pid=new.pid),0) WHERE name=new.name;
END;
CREATE TRIGGER size_delete BEFORE DELETE ON docs BEGIN
    UPDATE namespace_sizes SET docs=docs-1,bytes=bytes-
        coalesce((SELECT length(body) FROM payloads WHERE pid=old.pid),0) WHERE name=old.name;
END;
"""


def test_a_database_without_the_revision_gets_it(tmp_path):
    path = tmp_path / "x.db"
    store = Store(path)
    store.submit("ns", {"upsert_rows": [{"id": n, "n": 1} for n in range(4)]})
    with closing(sqlite3.connect(path)) as db:
        db.executescript(OLD_SIZES)
    for _ in range(2):
        store = Store(path)
        first = revision(store)
        store.submit("ns", {"upsert_rows": [{"id": 1, "n": 2}]})
        assert revision(store) == first + 2
        assert verified(store, "ns") == []
    assert first == 2  # The second start left the column alone.


# --------------------------------------------------------------------------------------------------
# The queue of writers.


def test_writers_are_served_in_order():
    queue = WriteQueue(wait=30)
    served, threads = [], []

    def writer(number):
        with queue.turn():
            served.append(number)

    with queue.turn():
        for number in range(12):
            thread = threading.Thread(target=writer, args=(number,))
            thread.start()
            threads.append(thread)
            while len(queue._waiting) <= number:
                pass
    for thread in threads:
        thread.join(30)
    assert served == list(range(12))
    assert queue._since is None and not queue._waiting


def test_a_writer_that_waits_in_vain(tmp_path):
    store = Store(tmp_path / "x.db")
    store.write_queue.wait = 0
    with store.transaction(write=True) as db:
        with pytest.raises(WriteBusy) as short:
            store.submit("ns", {"upsert_rows": [{"id": 1}]})
        store.write_queue._since -= 3
        with pytest.raises(WriteBusy) as long:
            store.submit("ns", {"upsert_rows": [{"id": 1}]})
        store.write(db, "ns", {"upsert_rows": [{"id": 2}]})
    assert isinstance(short.value, sqlite3.OperationalError)  # Answered 503 and retried as before.
    assert short.value.headers == {"retry-after-ms": "200", "x-should-retry": "true"}
    assert 3000 <= int(long.value.headers["retry-after-ms"]) < 10_000
    assert store.submit("ns", {"upsert_rows": [{"id": 1}]})["rows_upserted"] == 1


def test_a_failed_write_passes_its_turn_on(tmp_path):
    store = Store(tmp_path / "x.db")
    store.write_queue.wait = 0
    for _ in range(2):
        with pytest.raises(ValueError):
            store.submit("ns", {"upsert_rows": [{"no": "id"}]})
    assert store.submit("ns", {"upsert_rows": [{"id": 1}]})["rows_upserted"] == 1


def test_another_process_still_gets_sqlites_own_wait(tmp_path, monkeypatch):
    store = Store(tmp_path / "x.db")
    monkeypatch.setattr("reef.store.BUSY_TIMEOUT_SECONDS", 0)
    with closing(sqlite3.connect(store.path)) as other:
        other.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError, match="locked"):
            store.submit("ns", {"upsert_rows": [{"id": 1}]})
        other.rollback()
    store.submit("ns", {"upsert_rows": [{"id": 1}]})


def test_the_wait_is_reported(tmp_path, monkeypatch):
    registry = metrics.Registry()
    monkeypatch.setattr(metrics, "REGISTRY", registry)
    store = Store(tmp_path / "x.db")
    answers = []
    begun = threading.Event()
    thread = threading.Thread(
        target=lambda: answers.append(store.submit("ns", {"upsert_rows": [{"id": 1}]}))
    )
    with store.transaction(write=True):
        thread.start()
        while not store.write_queue._waiting:
            begun.wait(0.01)
        begun.wait(0.1)
    thread.join(30)
    assert 90 <= answers[0]["performance"]["lock_wait_ms"] < 10_000
    text = registry.render()
    assert "reef_write_lock_wait_seconds_count 2" in text
    assert "reef_write_lock_held_seconds_count 2" in text


# --------------------------------------------------------------------------------------------------
# Pin flags and the database file.


def test_pin_flags_are_remembered_until_a_commit(tmp_path, monkeypatch):
    store = Store(tmp_path / "x.db", exclusive=True)
    store.submit("ns", {"upsert_rows": [{"id": 1}]})
    admitted, reads = [], []
    admit, read = store.query_gate.admit, store._read_pin
    monkeypatch.setattr(
        store.query_gate, "admit", lambda *a, **k: admitted.append(k["pinned"]) or admit(*a, **k)
    )
    monkeypatch.setattr(store, "_read_pin", lambda name: reads.append(name) or read(name))

    def ask():
        with store.query_limit.ticket(), store.query_slot("ns", {"rank_by": ["id", "asc"]}):
            pass
        return admitted[-1]

    assert [ask(), ask(), ask()] == [False] * 3 and len(reads) == 1
    with store.transaction(write=True) as db:
        readers.configure(db, "ns", {"replicas": 1})
    assert [ask(), ask()] == [True] * 2 and len(reads) == 2
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='ns'")
    assert ask() is False


def test_a_flag_that_a_commit_overtook_is_not_remembered():
    pins = PinMemory()

    def overtaken():
        pins.forget()
        return False

    assert pins.get("ns", overtaken) is False
    assert pins.get("ns", lambda: True) is True
    assert pins.get("ns", overtaken) is True


def test_only_the_server_remembers_pins(tmp_path):
    assert Store(tmp_path / "x.db")._pins is None


def test_a_new_database_is_private_and_an_old_one_keeps_its_mode(tmp_path):
    path = tmp_path / "x.db"
    before = os.umask(0)
    try:
        store = Store(path)
        with store.transaction(write=True) as db:
            store.write(db, "ns", {"upsert_rows": [{"id": 1}]})
            for suffix in ("", "-wal", "-shm"):
                assert stat.S_IMODE(os.stat(f"{path}{suffix}").st_mode) == 0o600
    finally:
        os.umask(before)
    path.chmod(0o640)
    Store(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o640
