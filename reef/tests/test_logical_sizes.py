"""approx_logical_bytes: the sum of logical_size over the stored documents, whatever their format."""

import base64
import json
import sqlite3
from contextlib import closing

import numpy as np
import pytest
from conftest import verified, write

from reef import bodies, index, index_meta, rewrite
from reef.store import Store
from reef.writes import logical_size

L2 = "euclidean_squared"
SCHEMA = {
    "vector": {"type": "[8]f32", "ann": True},
    "half": {"type": "[4]f16", "ann": True},
    "note": {"type": "string", "filterable": False},
}
CUSTOMER_KEY = {"mode": "customer-managed", "key_name": "one"}


@pytest.fixture(autouse=True)
def keys(tmp_path, monkeypatch):
    path = tmp_path / "keys.json"
    path.write_text(json.dumps({"one": base64.b64encode(b"1" * 32).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(path))
    return path


def opened(tmp_path, body_format=1):
    store = Store(tmp_path / "x.db")
    store.body_format = body_format
    return store


def rows(count, first=0):
    rng = np.random.default_rng(first)
    return [
        {
            "id": first + number,
            "vector": rng.normal(size=8).astype(np.float32).tolist(),
            "half": rng.normal(size=4).astype(np.float16).tolist(),
            "note": "é" * number,
            "tags": ["red", "blue"][: number % 3],
            "n": number,
        }
        for number in range(count)
    ]


def totals(store, name):
    with store.transaction() as db:
        return tuple(index_meta.logical_totals(db, name))


def summed(store, name):
    info, documents = store.snapshot(name)
    return len(documents), sum(logical_size(row, info["wanted_schema"]) for row in documents)


def seed(store, name="ns", **options):
    write(store, name, {"schema": SCHEMA, "distance_metric": L2, "upsert_rows": rows(30), **options})


@pytest.mark.parametrize("body_format", [1, 2])
@pytest.mark.parametrize("encryption", [None, CUSTOMER_KEY], ids=["plain", "sealed"])
def test_every_write_keeps_the_sum(tmp_path, body_format, encryption):
    store = opened(tmp_path, body_format)
    seed(store, **({"encryption": encryption} if encryption else {}))
    for number, body in enumerate(
        (
            {"upsert_rows": rows(5, first=28)},
            {"patch_rows": [{"id": 3, "note": "longer than before", "n": None}]},
            {"deletes": [4, 5, 999]},
            {"patch_by_filter": {"filters": ["n", "Lt", 9], "patch": {"note": "patched", "new": 1.5}}},
            {"delete_by_filter": ["n", "Gt", 25]},
            {"schema": {"tags": {"drop": True}}},
        )
    ):
        write(store, "ns", body)
        assert totals(store, "ns") == summed(store, "ns"), number
    write(store, "copy", {"copy_from_namespace": "ns"})
    write(store, "sharded", {"copy_from_namespace": "ns", "sharding": {"num_shards": 3}})
    write(store, "sealed", {"copy_from_namespace": "ns", "encryption": CUSTOMER_KEY})
    write(store, "branch", {"branch_from_namespace": "ns"})
    for name in ("copy", "sharded", "sealed", "branch"):
        assert totals(store, name) == totals(store, "ns")
    write(store, "branch", {"deletes": [1]})
    for name in ("ns", "copy", "sharded", "sealed", "branch"):
        assert totals(store, name) == summed(store, name)
        assert verified(store, name) == []
    before = {name: totals(store, name) for name in ("ns", "sealed", "branch")}
    rewrite.rewrite(store, 3 - body_format)
    assert {name: totals(store, name) for name in before} == before


@pytest.mark.parametrize("body_format", [1, 2])
def test_the_figure_is_that_of_the_write_bill(tmp_path, body_format):
    store = opened(tmp_path, body_format)
    vectors = np.random.default_rng(1).normal(size=(100, 1536)).astype(np.float32).tolist()
    documents = [{"id": n, "vector": vector, "tag": "red"} for n, vector in enumerate(vectors)]
    bill = store.submit("ns", {"distance_metric": L2, "upsert_rows": documents})["billing"]
    documents, size = totals(store, "ns")
    assert documents == 100
    assert abs(size - bill["billable_logical_bytes_written"]) <= size / 100


def make_old(path):
    """Take from a database what the logical sizes added, with an old release's triggers."""
    with closing(sqlite3.connect(path)) as db:
        db.executescript(
            f"""DROP TRIGGER size_insert; DROP TRIGGER size_delete;
            DROP TRIGGER size_measured; DROP TRIGGER size_begun;
            DROP INDEX unmeasured;
            ALTER TABLE docs DROP COLUMN logical; ALTER TABLE namespace_sizes DROP COLUMN logical;
            CREATE TRIGGER size_insert AFTER INSERT ON docs BEGIN
                UPDATE namespace_sizes SET rev=rev+1,docs=docs+1,bytes=bytes+
                    coalesce((SELECT {bodies.SIZE} FROM payloads WHERE pid=new.pid),0) WHERE name=new.name;
            END;
            CREATE TRIGGER size_delete BEFORE DELETE ON docs BEGIN
                UPDATE namespace_sizes SET rev=rev+1,docs=docs-1,bytes=bytes-
                    coalesce((SELECT {bodies.SIZE} FROM payloads WHERE pid=old.pid),0) WHERE name=old.name;
            END;"""
        )


def text_totals(store, name):
    """What releases before the logical sizes reported: the bytes of the JSON texts."""
    _, documents = store.snapshot(name)
    return len(documents), sum(len(bodies.encode(row)) for row in documents)


def test_documents_of_an_older_release_are_measured_in_the_background(tmp_path, keys):
    store = opened(tmp_path)
    seed(store)
    seed(store, "sealed", encryption=CUSTOMER_KEY)
    write(store, "branch", {"branch_from_namespace": "ns"})
    names = ("ns", "sealed", "branch")
    old = [text_totals(store, name) for name in names]
    make_old(store.path)
    untouched = store.path.read_bytes()
    reader = Store(store.path, read_only=True)
    assert [totals(reader, name) for name in names] == old
    assert verified(reader, "ns") == [] and store.path.read_bytes() == untouched

    store = opened(tmp_path)
    assert [totals(store, name) for name in names] == old
    write(store, "branch", {"upsert_rows": rows(2, first=100)})
    documents, mixed = totals(store, "branch")
    assert documents == 32 and summed(store, "branch")[1] < mixed < text_totals(store, "branch")[1]
    assert verified(store, "branch") == []
    index.backfill(store)
    for name in names:
        assert totals(store, name) == summed(store, name)
        assert verified(store, name) == []
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM docs WHERE logical IS NULL").fetchone()[0] == 0


def test_a_namespace_whose_key_is_missing_keeps_the_old_figure(tmp_path, monkeypatch):
    store = opened(tmp_path)
    seed(store, "a", encryption=CUSTOMER_KEY)
    seed(store, "b")
    old = text_totals(store, "a")
    make_old(store.path)
    monkeypatch.delenv("REEF_KEYS_FILE")
    store = opened(tmp_path)
    index.backfill(store)
    assert totals(store, "a") == old
    assert totals(store, "b") == summed(store, "b")


def test_what_an_older_release_writes_to_a_new_database_is_measured_at_the_next_start(tmp_path):
    store = opened(tmp_path)
    seed(store)
    size = totals(store, "ns")[1]
    text = bodies.encode({"id": 999, "n": 1})
    with store.transaction(write=True) as db:
        db.execute("INSERT INTO payloads(pid,body) VALUES(1000,?)", (text,))
        db.execute("INSERT INTO docs(name,key,pid,shard) VALUES('ns','999',1000,0)")
        db.execute("DELETE FROM namespace_sizes WHERE name='ns'")
        db.execute("INSERT INTO namespace_sizes(name,docs,bytes) VALUES('ns',31,0)")
    assert totals(store, "ns") == (31, size + len(text))
    index.backfill(store)
    assert totals(store, "ns") == (31, size + 16) == summed(store, "ns")


def test_the_check_finds_a_wrong_figure(tmp_path):
    store = opened(tmp_path)
    seed(store)
    with store.transaction(write=True) as db:
        db.execute("UPDATE namespace_sizes SET logical=logical+1")
    (problem,) = verified(store, "ns")
    assert "logical" in problem
