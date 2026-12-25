"""A load that fails or is stopped leaves the database as it found it."""

import io
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from conftest import verified, write

from reef import export
from reef.layout import KeyUnavailable
from reef.store import Missing, Store

SCHEMA = {"id": "uint", "a": "string"}


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "reef.sqlite")


@pytest.fixture
def lines(store):
    """Return the lines of a namespace file with three documents."""
    write(store, "source", {"schema": SCHEMA, "upsert_rows": [{"id": n, "a": "x"} for n in range(3)]})
    output = io.BytesIO()
    export.dump(store, "source", output)
    return output.getvalue().splitlines(keepends=True)


@pytest.fixture(autouse=True)
def one_row(monkeypatch):
    monkeypatch.setattr(export, "LOAD_ROWS", 1)


def state(store, name):
    """Return the stored record of a namespace, its metadata tables and its documents."""
    with store.transaction() as db:
        found = [
            [tuple(row) for row in db.execute(f"SELECT * FROM {table} WHERE name=?", (name,))]
            for table in ("namespaces", "namespace_lifetimes", "layouts", "docs")
        ]
        return found, db.execute("SELECT count(*) FROM payloads").fetchone()[0]


def interrupted(lines, error):
    yield from lines
    raise error


def absent(store, name):
    with pytest.raises(Missing):
        store.snapshot(name)
    return True


def test_a_doubled_document_leaves_no_namespace(store, lines):
    lines[2] = lines[1]
    with pytest.raises(ValueError, match="twice.*3 of 3 documents loaded; the namespace was deleted"):
        export.load(store, "new", lines)
    assert absent(store, "new")


@pytest.mark.parametrize(
    "error, raised",
    [
        (OSError("read failed"), ValueError),
        (KeyUnavailable("no key"), ValueError),
        (KeyboardInterrupt(), KeyboardInterrupt),
        (SystemExit(143), SystemExit),
        (MemoryError(), MemoryError),
    ],
)
@pytest.mark.parametrize("read", [1, 3])
def test_an_interrupted_load_leaves_no_namespace(store, lines, error, raised, read):
    with pytest.raises(raised):
        export.load(store, "new", interrupted(lines[:read], error))
    assert absent(store, "new")


@pytest.mark.parametrize("request_number", [1, 2])
def test_a_load_stopped_after_a_commit_leaves_no_namespace(store, lines, monkeypatch, request_number):
    submit, calls = store.submit, []

    def stopped(*args):
        submit(*args)
        calls.append(args)
        if len(calls) == request_number:
            raise SystemExit(143)

    monkeypatch.setattr(store, "submit", stopped)
    with pytest.raises(SystemExit):
        export.load(store, "new", lines)
    assert absent(store, "new")


@pytest.mark.parametrize("schema", [SCHEMA, {**SCHEMA, "vector": "[2]f32"}])
def test_a_failed_load_leaves_an_existing_namespace_as_it_was(store, schema):
    body = {"schema": schema, "distance_metric": "cosine_distance"}
    write(store, "old", {"create_namespace": True, **body})
    before = state(store, "old")
    with store.transaction() as db:
        header = json.dumps(export._describe(db, "old") | {"documents": 2}).encode()
    row = {"id": 1, "a": "x", "new": 5} | ({"vector": [1, 0]} if "vector" in schema else {})
    first = json.dumps(row).encode()
    with pytest.raises(ValueError, match="1 of 2 documents loaded; they were deleted again"):
        export.load(store, "old", [header, first, b"["])
    assert state(store, "old") == before
    with pytest.raises(KeyboardInterrupt):
        export.load(store, "old", interrupted([header, first], KeyboardInterrupt()))
    assert state(store, "old") == before
    assert verified(store, "old") == []
    assert export.load(store, "old", [header, first, first.replace(b"1", b"2", 1)]) == 2
    assert verified(store, "old") == []


def test_documents_of_another_client_stay_in_an_existing_namespace(store, lines):
    write(store, "old", {"create_namespace": True, "schema": SCHEMA})

    def shared():
        yield from lines[:2]
        write(store, "old", {"upsert_rows": [{"id": 9}]})
        raise OSError("read failed")

    with pytest.raises(ValueError, match="1 of 3 documents loaded; delete the namespace"):
        export.load(store, "old", shared())
    assert [row["id"] for row in store.snapshot("old")[1]] == [0, 9]


def test_a_document_of_another_client_stays_after_a_refused_request(store, lines):
    def shared():
        yield lines[0]
        write(store, "new", {"upsert_rows": [{"id": 9}]})
        yield b'{"id":-1}'

    with pytest.raises(ValueError, match="0 of 3 documents loaded; delete the namespace"):
        export.load(store, "new", shared())
    assert [row["id"] for row in store.snapshot("new")[1]] == [9]


def test_a_load_that_creates_nothing_deletes_nothing(store, lines, monkeypatch):
    submit = store.submit

    def overtaken(name, body):
        submit(name, {"create_namespace": True, "schema": {"id": "string"}})
        return submit(name, body)

    monkeypatch.setattr(store, "submit", overtaken)
    with pytest.raises(ValueError):
        export.load(store, "new", lines)
    assert store.snapshot("new")[0]["schema"]["id"]["type"] == "string"


def test_a_terminated_load_leaves_no_namespace(store, tmp_path):
    documents = [json.dumps({"id": n}).encode() + b"\n" for n in range(600)]
    header = {"schema": {"id": "uint"}, "distance_metric": None, "format": 1, "documents": 700}
    process = subprocess.Popen(
        [sys.executable, "-m", "reef.export", "load", "new", "--db", str(store.path)],
        stdin=subprocess.PIPE,
        cwd=Path(export.__file__).parent.parent,
    )
    try:
        process.stdin.write(json.dumps(header).encode() + b"\n" + b"".join(documents))
        process.stdin.flush()
        limit = time.monotonic() + 30
        while True:
            assert time.monotonic() < limit
            with store.transaction() as db:
                if export._count(db, "new") == 500:
                    break
            time.sleep(0.02)
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=30) == 143
    finally:
        process.kill()
        process.stdin.close()
    assert absent(store, "new")
