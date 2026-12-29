"""Both forms of a stored document hold the same: every answer, size and dump is equal in each."""

import base64
import json
import math
import os
import random
import re
import sqlite3
import struct
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path

import numpy as np
import pytest
from conftest import open_store, settle, verified, write
from fastapi.testclient import TestClient
from test_export import SCHEMA as RICH
from test_export import dumped, load, rich_row

from reef import bodies, chunkstore, index, rewrite
from reef.api import create_app
from reef.export import main as export_main
from reef.store import Store, encode

ROOT = Path(__file__).parents[1]
KEYS = {"k": base64.b64encode(b"k" * 32).decode()}
SEALED = {"encryption": {"mode": "customer-managed", "key_name": "k"}, "sharding": {"num_shards": 3}}
SCHEMA = {
    "id": "uint",
    "text": {"type": "string", "full_text_search": True},
    "cat": "string",
    "n": "int",
    "vec": {"type": "[4]f32", "ann": True},
    "half": "[3]f16",
    "small": "[2]i8",
    'odd "é, name': "[2]f32",
    ":y": "[2]f32",
    "multi": {"type": "[][2]f32", "ann": {"late_interaction": True}},
    "sparse": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}},
}
QUERIES = [
    {"rank_by": ["vec", "ANN", [1, 0.5, -1, 0]], "limit": 7, "include_attributes": True},
    {"rank_by": ["vec", "kNN", [0, 0, 1, 1]], "limit": 5, "filters": ["cat", "Eq", "a"]},
    {"rank_by": ["vec", "kNN", [0, 0, 1, 1]], "limit": 4, "offset": 3, "include_attributes": ["half"]},
    {"rank_by": ["half", "ANN", [1, 0, 0]], "limit": 6, "include_attributes": ["half", "vec"]},
    {"rank_by": ["small", "ANN", [1, -2]], "limit": 6, "include_attributes": ["small"]},
    {"rank_by": ["half", "kNN", [1, 0, 1]], "limit": 6, "filters": ["n", "Gte", 1]},
    {"rank_by": ["text", "BM25", "coral reef"], "limit": 9, "include_attributes": True},
    {"rank_by": ["text", "BM25", "coral"], "limit": 9, "filters": ["cat", "NotEq", "a"]},
    {"rank_by": ["n", "desc"], "limit": 11, "exclude_attributes": ["vec"]},
    {"rank_by": ["id", "asc"], "limit": 50, "include_attributes": True},
    {"aggregate_by": {"c": ["Count"], "s": ["Sum", "n"]}, "group_by": ["cat"]},
    {"aggregate_by": {"c": ["Count"]}, "filters": ["text", "ContainsAllTokens", "coral"]},
    {"rank_by": ["id", "asc"], "limit": 5, "filters": ["text", "ContainsTokenSequence", "reef kelp"]},
    {
        "queries": [
            {"rank_by": ["vec", "ANN", [1, 1, 1, 1]], "limit": 3},
            {"rank_by": ["n", "asc"], "limit": 3, "include_attributes": ["small"]},
        ]
    },
]


def make_rows(count, seed=1):
    """Return documents with every kind of vector, and other attributes null or missing."""
    rng = random.Random(seed)
    rows = []
    for number in range(count):
        row = {
            "text": " ".join(rng.choices(["coral", "reef", "kelp", "crab"], k=rng.randrange(1, 9))),
            "cat": rng.choice("ab"),
            "n": rng.choice([None, 1, 2]),
            "vec": [rng.gauss(0, 1) for _ in range(4)],
            "half": [rng.gauss(0, 1) for _ in range(3)],
            "small": [rng.randrange(-128, 128) for _ in range(2)],
            'odd "é, name': [0.1, -0.0],
            ":y": [number, 1e-40],
            "multi": [[1, 0.1]] * rng.randrange(1, 3),
            "sparse": {"a": 0.1, "f32": 2},
        }
        members = list(row.items())
        rng.shuffle(members)
        others = {"text", "cat", "n", "sparse"}
        missing = rng.sample(sorted(others), rng.randrange(3))
        rows.append({"id": number, **{name: row[name] for name, _ in members if name not in missing}})
    return rows


def seed(store, name, count=60, layout=None):
    body = {"schema": SCHEMA, "distance_metric": "cosine_distance", "upsert_rows": make_rows(count)}
    write(store, name, body | (layout or {}))


@pytest.fixture(autouse=True)
def keyring(tmp_path, monkeypatch):
    path = tmp_path / "keys.json"
    path.write_text(json.dumps(KEYS))
    monkeypatch.setenv("REEF_KEYS_FILE", str(path))
    monkeypatch.delenv(bodies.FORMAT_VARIABLE, raising=False)


def formats(store):
    """Return {format: number of payloads}, by the column and by the bodies of plain documents."""
    with store.transaction() as db:
        found = db.execute("SELECT size IS NOT NULL,count(*) FROM payloads GROUP BY 1").fetchall()
        plain = db.execute(
            """SELECT size,body FROM payloads JOIN docs USING(pid)
            WHERE name NOT IN (SELECT name FROM layouts WHERE key_name IS NOT NULL)"""
        ).fetchall()
    for size, body in plain:
        assert bodies.is_binary(body) == (size is not None)
        assert size in (None, bodies.size(body))
    return {2 if binary else 1: count for binary, count in found}


def places(store, name):
    """Return the SQLite types of vectors.vec, which show how the index holds the vectors."""
    with store.transaction() as db:
        sql = "SELECT DISTINCT typeof(vec) FROM vectors WHERE name=?"
        return {kind for (kind,) in db.execute(sql, (name,))}


def state(store):
    """Return all that a client can learn: dumps, sizes and the consistency of every index."""
    with store.transaction() as db:
        names = [name for (name,) in db.execute("SELECT name FROM namespaces ORDER BY name")]
        totals = [tuple(index.measured_totals(db, name)) for name in names]
        tracked = [tuple(row) for row in db.execute("SELECT name,docs,bytes FROM namespace_sizes")]
    assert all(verified(store, name) == [] for name in names)
    return [dumped(store, name) for name in names], totals, sorted(tracked)


def test_every_document_survives_both_formats():
    vectors = bodies.dense(SCHEMA)
    assert [name for name, _, _ in vectors] == sorted(["vec", "half", "small", 'odd "é, name', ":y"])
    openings = {b',"vec":[', b',"small":['}
    packed = 0
    for number, row in enumerate(make_rows(200)):
        for name, dtype, _ in vectors:
            if dtype != "i8":
                row[name] = np.array(row[name], dtype={"f32": "f4", "f16": "f2"}[dtype]).tolist()
        for name, _, _ in vectors[: number % 5]:
            row[name] = None
        text = encode(row)
        data = bodies.encode_binary(row, vectors)
        packed += bodies.is_binary(data)
        assert bodies.text(data) == text and list(bodies.decode(data)) == list(row)
        assert bodies.size(data) == bodies.size(text) == len(text)
        assert bodies.read(data, openings) == bodies.read(text, openings)
        assert bodies.converted(text, vectors, 2) == data
        assert bodies.converted(data, vectors, 1) == text
    assert packed == 200


@pytest.mark.parametrize("dtype,code", [("f16", "<e"), ("f32", "<f")])
def test_precision_is_kept_bit_for_bit(dtype, code):
    width = struct.calcsize(code)
    rng = random.Random(2)
    numbers = range(2**16) if width == 2 else [rng.getrandbits(32) for _ in range(50_000)]
    values = [struct.unpack(code, number.to_bytes(width, "little"))[0] for number in numbers]
    values = [value for value in values if math.isfinite(value)] + [0.0, -0.0]
    row = {"id": 1, "v": values}
    data = bodies.encode_binary(row, (("v", dtype, len(values)),))
    assert bodies.is_binary(data)
    assert struct.pack(f"<{len(values)}d", *bodies.decode(data)["v"]) == struct.pack(
        f"<{len(values)}d", *values
    )
    assert bodies.text(data) == encode(row)


@pytest.mark.parametrize(
    "value",
    [[1, 2.0], [0.1, 0.2], [1.0], [1.0, 2.0, 3.0], [], "AAAA", [True, 1.0], [1e300, 1.0], {"a": 1}],
)
def test_a_vector_that_would_change_stays_text(value):
    """Check that a document whose stored vector would change in the binary form stays text."""
    text = encode({"id": 1, "v": value, "w": [1.0]})
    vectors = (("v", "f32", 2), ("w", "f32", 1))
    assert bodies.converted(text, vectors, 2) == text


def test_bodies_that_reef_does_not_write_are_left_alone():
    vectors = (("v", "f32", 1),)
    for text in (
        b'{"id": 1,"v":[1.0]}',
        b'{"id":1,"a":"\\u00e9","v":[1.0]}',
        b'{"id":1,"b":NaN,"v":[1.0]}',
    ):
        assert bodies.converted(text, vectors, 2) == text
    assert bodies.converted(b'{"id":1}', vectors, 2) == b'{"id":1}'
    assert bodies.converted(b'{"id":1,"v":null}', vectors, 2) == b'{"id":1,"v":null}'


def test_a_body_cut_short_is_an_error():
    data = bodies.encode_binary({"id": 1, "v": [1.0, 2.0], "t": "x"}, (("v", "f32", 2),))
    for length in range(1, len(data)):
        with pytest.raises(ValueError):
            bodies.decode(data[:length])


def test_one_database_in_either_form_holds_the_same(tmp_path):
    stores = [open_store(tmp_path / f"{one}.db", one) for one in (1, 2)]
    for store in stores:
        seed(store, "plain")
        seed(store, "sealed", layout=SEALED)
        write(store, "nothing", {"upsert_rows": [{"id": 1, "a": "b"}]})
        for name in ("plain", "sealed"):
            write(store, name, {"patch_rows": [{"id": 3, "n": 9}, {"id": 4, "cat": None}]})
            write(store, name, {"patch_by_filter": {"filters": ["n", "Eq", 2], "patch": {"n": 5}}})
            write(store, name, {"deletes": [5], "upsert_rows": make_rows(8, seed=9)[6:]})
            write(store, name, {"delete_by_filter": ["n", "Eq", 9]})
            write(store, f"{name}-copy", {"copy_from_namespace": name})
            write(store, f"{name}-branch", {"branch_from_namespace": name})
            write(store, f"{name}-branch", {"patch_rows": [{"id": 7, "n": 1}]})
        write(store, "opened", {"copy_from_namespace": "sealed", "encryption": {"mode": "default"}})
    text, binary = stores
    assert formats(text).keys() == {1} and formats(binary)[1] == 1
    assert state(text) == state(binary)
    assert places(text, "plain-copy") == {"blob"}
    assert places(binary, "plain") == places(binary, "plain-copy") == {"integer"}


CACHED = ("cache_temperature", "cache_hit_ratio")


def answers(client):
    """Return the bodies of all answers, without the time they took."""
    found = []
    with client.app.state.startup.store.transaction(write=True) as db:
        db.execute("UPDATE pins SET generation=randomblob(16)")
    for name in ("plain", "sealed", "pinned", "branch"):
        for query in QUERIES:
            response = client.post(f"/v2/namespaces/{name}/query", json=query)
            assert response.status_code == 200, (query, response.text)
            answer = response.json()
            for one in (answer, *answer.get("results", ())):
                for changing in ("server_total_ms", "query_execution_ms", *CACHED):
                    one.get("performance", {}).pop(changing, None)
            found.append(json.dumps(answer))
        meta = client.get(f"/v1/namespaces/{name}/metadata").json()
        meta.get("pinning", {}).get("status", {}).pop("updated_at", None)
        found.append(json.dumps(meta))
    return found


@pytest.mark.parametrize("enabled", ["1", "0"])
def test_answers_are_equal_before_during_and_after_a_conversion(tmp_path, monkeypatch, enabled):
    path = tmp_path / "x.db"
    store = open_store(path, 1)
    seed(store, "plain")
    seed(store, "sealed", layout=SEALED)
    seed(store, "pinned")
    write(store, "branch", {"branch_from_namespace": "plain"})
    before = state(store)
    app = create_app(path, "k")
    with TestClient(app, headers={"Authorization": "Bearer k"}) as client:
        pin = {"pinning": {"replicas": 1}}
        assert client.patch("/v1/namespaces/pinned/metadata", json=pin).is_success
        settle(client)
        monkeypatch.setenv("REEF_INDEX", enabled)
        expected = answers(client)
        monkeypatch.setattr(rewrite, "FIRST_ROWS", 20)
        monkeypatch.setattr(rewrite, "next_size", lambda *args, **options: 20)
        for wanted in (2, 1):
            stop = threading.Event()
            half = rewrite.rewrite(store, wanted, stop, lambda done: done >= 80 and stop.set())
            assert not half.finished and half.converted == 80
            assert formats(store) == {wanted: 80, 3 - wanted: 100}
            assert answers(client) == expected
            rest = rewrite.rewrite(store, wanted)
            assert rest == (100, 0, frozenset(), True)
            assert formats(store) == {wanted: 180}
            assert answers(client) == expected
            with store.transaction() as db:
                assert bodies.marked(db) == (wanted == 2)
            monkeypatch.setenv("REEF_INDEX", "1")
            assert state(store) == before
            assert (
                places(store, "plain")
                == places(store, "branch")
                == {"integer" if wanted == 2 else "blob"}
            )
            monkeypatch.setenv("REEF_INDEX", enabled)


def test_documents_change_their_form_when_they_are_written(tmp_path):
    """Check that each write follows the current format setting, and the index follows the write."""
    path = tmp_path / "x.db"
    seed(open_store(path, 1), "ns")
    twin = open_store(tmp_path / "twin.db", 1)
    seed(twin, "ns")
    steps = [
        {"patch_rows": [{"id": 1, "n": 4}, {"id": 2, "text": "longer than it was"}]},
        {"upsert_rows": make_rows(4, seed=5)},
        {"patch_by_filter": {"filters": ["cat", "Eq", "a"], "patch": {"cat": "c"}}},
        {"upsert_rows": [make_rows(1, seed=6)[0] | {"id": 99, "vec": [1, 2, 3, 4]}]},
        {"deletes": [2, 99]},
    ]
    for body_format in (2, 1, 2, 1):
        store = open_store(path, body_format)
        for number, body in enumerate(steps):
            assert write(store, "ns", body) == write(twin, "ns", body)
            assert state(store) == state(twin), (body_format, number)
        write(store, f"copy{body_format}", {"copy_from_namespace": "ns"})
        write(twin, f"copy{body_format}", {"copy_from_namespace": "ns"})
        assert state(store) == state(twin)
        for name in ("copy1", "copy2"):
            for one in (store, twin):
                with one.transaction(write=True) as db:
                    db.execute("DELETE FROM namespaces WHERE name=?", (name,))
    assert formats(store).keys() == {1, 2}


def test_a_rebuilt_index_refers_to_the_documents(tmp_path):
    store = open_store(tmp_path / "x.db", 1)
    seed(store, "ns")
    before = state(store)
    rewrite.rewrite(store, 2)
    with store.transaction(write=True) as db:
        index.rebuild(store, db, "ns")
    assert state(store) == before and places(store, "ns") == {"integer"}


def test_training_reads_vectors_from_the_documents(tmp_path, small):
    rows = [{"id": n, "v": [math.sin(n), math.cos(n), 1.0]} for n in range(200)]
    body = {"schema": {"v": {"type": "[3]f16", "ann": True}}, "distance_metric": "euclidean_squared"}
    trained = []
    for body_format in (1, 2):
        store = open_store(tmp_path / f"{body_format}.db", body_format)
        for start in range(0, 200, 40):
            write(store, "ns", body | {"upsert_rows": rows[start : start + 40]})
        assert verified(store, "ns") == []
        with store.transaction() as db:
            sql = "SELECT gen,k,data FROM centroids ORDER BY gen"
            trained.append([tuple(row) for row in db.execute(sql)])
    assert trained[0] and trained[0] == trained[1]


def test_dumps_load_into_either_form(tmp_path):
    rows = [rich_row(f"é{number}", number) for number in range(120)]
    stores = [open_store(tmp_path / f"{one}.db", one) for one in (1, 2)]
    body = {"schema": RICH, "distance_metric": "cosine_distance", "upsert_rows": rows}
    for store in stores:
        write(store, "ns", body)
    data = dumped(stores[0], "ns")
    assert data == dumped(stores[1], "ns")
    for store in stores:
        assert load(store, "loaded", data) == 120
        assert dumped(store, "loaded") == data and verified(store, "loaded") == []


BEFORE = """
DROP TRIGGER size_insert; DROP TRIGGER size_delete;
DROP TRIGGER size_measured; DROP TRIGGER size_begun; DROP INDEX unmeasured;
DROP TRIGGER build_insert; DROP TRIGGER build_delete;
ALTER TABLE payloads DROP COLUMN size;
ALTER TABLE docs DROP COLUMN logical;
ALTER TABLE namespace_sizes DROP COLUMN logical;
"""


def make_old(path):
    """Take from a database what later releases added to it: format 2 and the logical sizes."""
    with closing(sqlite3.connect(path)) as db:
        triggers = [
            re.sub(r",\s+logical=logical.* WHERE", " WHERE", sql).replace(bodies.SIZE, "length(body)")
            for name, sql in db.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'")
            if bodies.SIZE in sql and name not in ("size_measured", "size_begun")
        ]
        assert len(triggers) == 4 and "logical" not in "".join(triggers)
        db.executescript(BEFORE + ";\n".join(triggers) + ";")


def test_an_old_database_is_read_as_it_is_and_can_be_converted(tmp_path):
    path = tmp_path / "x.db"
    seed(open_store(path, 1), "ns")
    before = state(open_store(path, 1))
    make_old(path)
    untouched = path.read_bytes()
    assert state(Store(path, read_only=True)) == before
    assert path.read_bytes() == untouched
    store = open_store(path, 2)
    assert state(store) == before
    write(store, "ns", {"patch_rows": [{"id": 1, "n": 1}]})
    with store.transaction() as db:
        tracked = db.execute("SELECT docs,bytes FROM namespace_sizes").fetchone()
        assert tuple(index.measured_totals(db, "ns")) == tuple(tracked)
    after = state(store)
    assert formats(store) == {1: 59, 2: 1}
    assert rewrite.rewrite(store, 2).converted == 59
    assert state(store) == after
    assert rewrite.rewrite(store, 1).converted == 60
    assert state(store) == after


def test_a_later_format_is_refused(tmp_path):
    path = tmp_path / "x.db"
    Store(path)
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA user_version=3")
    with pytest.raises(ValueError, match="format 3, and this release reads up to 2"):
        Store(path)


@pytest.mark.parametrize("value", ["0", "3", "x"])
def test_the_setting_is_checked(tmp_path, monkeypatch, value):
    monkeypatch.setenv(bodies.FORMAT_VARIABLE, value)
    with pytest.raises(ValueError, match="REEF_BODY_FORMAT must be"):
        Store(tmp_path / "x.db")


def run(path, wanted, code=""):
    """Start the command in a process of its own, with `code` run before it."""
    program = f"""
import os, sys
from reef import bodies, rewrite
rewrite.FIRST_ROWS = 10
rewrite.next_size = lambda *args, **options: 10
{code}
sys.exit(rewrite.main(["--db", {str(path)!r}, "--body-format", "{wanted}"]))
"""
    return subprocess.Popen(
        [sys.executable, "-c", program],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=dict(os.environ),
    )


DIES = """
calls = []
def dies(name, owner, at, today):
    def call(*args, **options):
        calls.append(1)
        if len(calls) == at:
            os._exit(9)
        return today(*args, **options)
    setattr(owner, name, call)
"""


@pytest.mark.parametrize("wanted", [2, 1])
@pytest.mark.parametrize("place", ["the index of a document", "after a step", "a signal"])
def test_a_killed_rewrite_is_resumed(tmp_path, wanted, place):
    path = tmp_path / "x.db"
    store = open_store(path, 3 - wanted)
    seed(store, "plain", 400)
    seed(store, "sealed", 100, SEALED)
    write(store, "branch", {"branch_from_namespace": "plain"})
    before = state(store)
    follow = "refer" if wanted == 2 else "hold"
    code = {
        "the index of a document": f"{DIES}\ndies('{follow}', bodies, 95, bodies.{follow})",
        "after a step": f"{DIES}\ndies('_changes', rewrite, 6, rewrite._changes)",
        "a signal": """
rewrite.REPORT_SECONDS = 0
import time
today = rewrite._changes
rewrite._changes = lambda *args: (time.sleep(0.02), today(*args))[1]
""",
    }[place]
    process = run(path, wanted, code)
    if place == "a signal":
        for _ in range(3):
            assert "documents converted" in process.stderr.readline()
        process.kill()
    process.communicate(timeout=60)
    assert process.returncode in (9, -9)
    done = formats(store)
    assert 0 < done[wanted] < 500
    assert state(store) == before
    process = run(path, wanted)
    out, err = process.communicate(timeout=60)
    assert (process.returncode, err) == (0, "")
    assert out == f"converted: {500 - done[wanted]}\nunchanged: 0\n"
    assert formats(store) == {wanted: 500}
    assert state(store) == before


def test_a_rewrite_beside_writers_loses_nothing(tmp_path):
    store = open_store(tmp_path / "x.db", 1)
    twin = open_store(tmp_path / "twin.db", 1)
    for one in (store, twin):
        seed(one, "ns", 400)
    rng = random.Random(4)
    changes = [
        {"patch_rows": [{"id": rng.randrange(400), "n": step}]}
        if step % 3
        else {"upsert_rows": [make_rows(400, seed=step)[rng.randrange(400)]]}
        for step in range(60)
    ]
    ended = threading.Event()

    def convert():
        wanted = 2
        while not ended.is_set():
            rewrite.rewrite(other, wanted)
            wanted = 3 - wanted

    other = open_store(tmp_path / "x.db", 1)
    thread = threading.Thread(target=convert)
    thread.start()
    try:
        for number, body in enumerate(changes):
            store.body_format = 1 + number % 2
            write(store, "ns", body)
            write(twin, "ns", body)
    finally:
        ended.set()
        thread.join()
    assert state(store) == state(twin)


def test_a_namespace_without_its_key_is_named(tmp_path, monkeypatch, capsys):
    path = tmp_path / "x.db"
    store = open_store(path, 1)
    seed(store, "sealed", 20, SEALED)
    seed(store, "plain", 20)
    monkeypatch.delenv("REEF_KEYS_FILE")
    assert rewrite.main(["--db", str(path), "--body-format", "2"]) == 1
    out, err = capsys.readouterr()
    assert out == "converted: 20\nunchanged: 20\n"
    assert err == "not converted, its key is missing or wrong: sealed\n"
    assert export_main(["dump", "plain", "--db", str(path), "--output", str(tmp_path / "out")]) == 0


def test_very_wide_vectors_are_read_from_the_documents(tmp_path):
    dims, rng = 10_752, np.random.default_rng(3)
    rows = [{"id": n, "v": rng.standard_normal(dims).astype("f4").tolist()} for n in range(12)]
    schema = {"id": "uint", "v": {"type": f"[{dims}]f32", "ann": True}}
    body = {"schema": schema, "distance_metric": "cosine_distance", "upsert_rows": rows}
    found = []
    for form in (1, 2):
        path = tmp_path / f"{form}.db"
        store = open_store(path, form)
        write(store, "ns", body)
        assert places(store, "ns") == {"integer" if form == 2 else "blob"}
        app = create_app(path, "k")
        with TestClient(app, headers={"Authorization": "Bearer k"}) as client:
            settle(client)
            for limit in (1, 5):
                query = {
                    "rank_by": ["v", "ANN", rows[3]["v"]],
                    "limit": limit,
                    "include_attributes": True,
                }
                answer = client.post("/v2/namespaces/ns/query", json=query).json()
                found.append(answer["rows"])
                found.append(answer["billing"])
    assert found[:4] == found[4:]


def test_incremental_backups_keep_a_half_converted_database(tmp_path, monkeypatch):
    monkeypatch.setattr(rewrite, "FIRST_ROWS", 5)
    store = open_store(tmp_path / "a.db", 1)
    for name, layout in (("plain", None), ("sealed", SEALED)):
        seed(store, name, layout=layout)
    chunkstore.backup(store.path, tmp_path / "chunks")
    stop = threading.Event()
    rewrite.rewrite(store, 2, stop, lambda _: stop.set())
    assert set(formats(store)) == {1, 2}
    manifest, _ = chunkstore.backup(store.path, tmp_path / "chunks")
    chunkstore.restore(manifest, tmp_path / "b.db")
    restored = Store(tmp_path / "b.db")
    assert state(restored) == state(store)
    assert formats(restored) == formats(store)


def test_a_body_that_was_cut_short_is_refused_wherever_the_cut_is():
    """Check that a body cut at any place is refused.

    Its vector bytes may be JSON white space, so the text before them can still parse.
    """
    whole = bodies.encode_binary({"id": 1, "v": [32] * 1000}, (("v", "i8", 1000),))
    assert bodies.decode(whole) == {"id": 1, "v": [32] * 1000}
    for length in range(1, len(whole)):
        for read in (bodies.decode, lambda data: json.loads(bodies.short_text(data, ()))):
            with pytest.raises(ValueError):
                read(whole[:length])
