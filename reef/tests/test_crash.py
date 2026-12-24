"""Abrupt process exits at specific points in a WAL-backed write."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from reef import builder, index
from reef.store import Store

EXIT_AT_CRASH = 73
WRITER = """
import json
import os
import sqlite3
import sys

from reef import attributes
from reef.store import Store

path, point, mutation, exit_code = sys.argv[1:]
store = Store(path)
payload_inserts = 0
if point == "second-payload":
    # One row per statement, so that the crash falls between two rows.
    attributes.WRITE_BATCH = 1

def crash():
    os._exit(int(exit_code))

def trace(sql):
    global payload_inserts
    if sql.startswith("INSERT INTO payloads"):
        payload_inserts += 1
        if payload_inserts == 2 and point == "second-payload":
            crash()
    if sql.startswith("INSERT INTO docs") and point == "after-payloads":
        crash()
    if sql == "COMMIT" and point == "before-commit":
        crash()

# Keep an old reader open so the writer's close cannot checkpoint the new commit.
reader = sqlite3.connect(path)
reader.execute("BEGIN")
reader.execute("SELECT COUNT(*) FROM docs").fetchone()
with store.transaction(write=True) as db:
    db.set_trace_callback(trace)
    store.write(db, "main", json.loads(mutation))
if point == "after-commit":
    crash()
raise AssertionError(f"Missed crash point: {point}")
"""


@pytest.mark.parametrize("point", ["second-payload", "after-payloads", "before-commit", "after-commit"])
def test_wal_recovery_after_writer_crash(tmp_path, point):
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    original = [{"id": 1, "n": 1}, {"id": 2, "n": 2}, {"id": 4, "n": 4}]
    with store.transaction(write=True) as db:
        store.write(db, "main", {"upsert_rows": original})
        store.write(db, "branch", {"branch_from_namespace": "main"})

    result = subprocess.run(
        [
            sys.executable,
            "-c",
            WRITER,
            str(path),
            point,
            json.dumps(
                {
                    "patch_rows": [{"id": 1, "n": 10, "new_field": "from write"}],
                    "upsert_rows": [{"id": 3, "n": 30}],
                    "deletes": [2],
                }
            ),
            str(EXIT_AT_CRASH),
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == EXIT_AT_CRASH, result.stderr

    committed = point == "after-commit"
    if committed:
        wal = path.with_name(path.name + "-wal")
        assert wal.stat().st_size > 32  # WAL header plus at least one committed frame.
    recovered = Store(path)
    info, rows = recovered.snapshot("main")
    expected = (
        [{"id": 1, "n": 10, "new_field": "from write"}, {"id": 3, "n": 30}, {"id": 4, "n": 4}]
        if committed
        else original
    )
    assert sorted(rows, key=lambda row: row["id"]) == expected
    assert ("new_field" in info["schema"]) == committed
    assert sorted(recovered.snapshot("branch")[1], key=lambda row: row["id"]) == original
    with recovered.transaction(write=True) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        payload_count = db.execute("SELECT COUNT(*) FROM payloads").fetchone()[0]
        assert payload_count == (5 if committed else 3)
        recovered.write(db, "main", {"upsert_rows": [{"id": 5, "n": 50}]})
    assert sorted(Store(path).snapshot("main")[1], key=lambda row: row["id"]) == [
        *expected,
        {"id": 5, "n": 50},
    ]


BUILDER = """
import os
import sys

from reef import builder, index
from reef.store import Store

path, point, steps, exit_code = sys.argv[1:]
builder.FIRST_WORK_MS = builder.MIN_WORK_MS = builder.MAX_WORK_MS = 0
step, taken = builder._step, 0

def crash_in_step(store, db, *args):
    global taken
    complete = step(store, db, *args)
    taken += 1
    if taken == int(steps):
        if point == "before-commit":
            os._exit(int(exit_code))
        db.commit()
        os._exit(int(exit_code))
    return complete

builder._step = crash_in_step
index.backfill(Store(path))
raise AssertionError("Missed crash point")
"""


@pytest.mark.parametrize("version", [None, index.UPGRADABLE_FORMAT])
@pytest.mark.parametrize("point", ["before-commit", "after-commit"])
def test_a_crash_during_an_index_build_loses_at_most_one_step(tmp_path, monkeypatch, version, point):
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    rows = [{"id": i, "n": i, "word": f"w{i % 7}", "vector": [i, 1.0]} for i in range(500)]
    schema = {"word": {"type": "string", "full_text_search": True}}
    body = {"schema": schema, "distance_metric": "cosine_distance", "upsert_rows": rows}
    with store.transaction(write=True) as db:
        store.write(db, "main", body)
        if version:
            db.execute("UPDATE index_meta SET version=?", (version,))
        else:
            index.drop(db, "main")
    root = Path(__file__).resolve().parents[1]
    indexed = 0
    # Every run gets a little further than the one before.
    for _ in range(4):
        command = [sys.executable, "-c", BUILDER, str(path), point, "3", str(EXIT_AT_CRASH)]
        result = subprocess.run(
            command, cwd=root, capture_output=True, text=True, timeout=30, check=False
        )
        assert result.returncode == EXIT_AT_CRASH, result.stderr
        with store.transaction() as db:
            build = builder.read(db, "main")
            assert build.docs >= indexed
            indexed = build.docs
            info = store.info(db, "main")
            assert index.indexed(db, info) == bool(version)
            assert not index.current(db, info)
    assert indexed >= 100
    advance, starts = builder._advance, []
    monkeypatch.setattr(
        builder,
        "_advance",
        lambda db, info, build, until: starts.append(build.docs) or advance(db, info, build, until),
    )
    index.backfill(Store(path))
    assert starts[0] == indexed
    with store.transaction() as db:
        assert index.current(db, store.info(db, "main"))
        assert index.verify(store, db, "main") == []
        assert db.execute("SELECT count(*) FROM index_builds").fetchone()[0] == 0
