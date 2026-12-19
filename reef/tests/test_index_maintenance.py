"""Index maintenance under concurrent writers: training publication, drains, WAL and backups."""

import copy
import gc
import io
import json
import os
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest

from reef import attributes, backup, index, index_cli, ivf
from reef import store as store_module
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store


@pytest.fixture
def small(monkeypatch):
    monkeypatch.setattr(index.settings, "train_min", 32)
    monkeypatch.setattr(index.settings, "migrate", 16)
    return index.settings


def write(store, name, body):
    with store.transaction(write=True) as db:
        return store.write(db, name, copy.deepcopy(body))


def verified(store, name):
    with store.transaction() as db:
        return index.verify(store, db, name)


def generations(store, name):
    """Map of IVF generation to row count for one namespace."""
    with store.transaction() as db:
        return dict(
            db.execute("SELECT gen,count(*) FROM ivf WHERE name=? GROUP BY gen", (name,)).fetchall()
        )


def vectors(start, stop):
    return [{"id": i, "vector": [float(i % 7), float(i % 11) + 1.0]} for i in range(start, stop)]


def test_training_publishes_while_another_writer_changes_the_row_count(tmp_path, monkeypatch, small):
    """Every k-means run overlaps an insert by a second writer, yet centroids are published."""
    path = tmp_path / "reef.sqlite"
    store, other = Store(path), Store(path)
    kmeans = ivf._kmeans
    runs = []

    def kmeans_with_concurrent_insert(data, k, metric):
        runs.append(len(data))
        new_id = 1000 + len(runs)
        write(other, "main", {"upsert_rows": [{"id": new_id, "vector": [1.0, 2.0]}]})
        return kmeans(data, k, metric)

    monkeypatch.setattr(ivf, "_kmeans", kmeans_with_concurrent_insert)
    write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 40)})
    with store.transaction() as db:
        trained = db.execute("SELECT trained FROM centroids WHERE name='main'").fetchall()
    assert [row[0] for row in trained] == [40]
    assert runs == [40]
    assert generations(store, "main").get(0, 0) == 0
    assert verified(store, "main") == []


def test_generation_zero_drain_yields_the_write_lock_between_chunks(tmp_path, monkeypatch, small):
    """Another connection can take the write lock at every pause between drain chunks."""
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    free_at_pause = []

    def probe_write_lock(held):
        probe = sqlite3.connect(path, timeout=0)
        try:
            probe.execute("BEGIN IMMEDIATE")
            probe.rollback()
            free_at_pause.append(True)
        except sqlite3.OperationalError:
            free_at_pause.append(False)
        finally:
            probe.close()

    monkeypatch.setattr(ivf, "_pause_between_chunks", probe_write_lock)
    write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 100)})
    # 100 generation-zero rows in chunks of 16: at least six pauses, each with the lock free.
    assert len(free_at_pause) >= 6
    assert all(free_at_pause)
    assert generations(store, "main").get(0, 0) == 0
    assert verified(store, "main") == []


def test_interrupted_generation_zero_drain_resumes_on_the_next_write(tmp_path, monkeypatch, small):
    store = Store(tmp_path / "reef.sqlite")
    migrate = ivf._migrate
    calls = []

    def fail_second_chunk(*args):
        calls.append(args)
        if len(calls) == 2:
            raise sqlite3.OperationalError("database is locked")
        return migrate(*args)

    with monkeypatch.context() as patch:
        patch.setattr(ivf, "_migrate", fail_second_chunk)
        write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 100)})
    backlog = generations(store, "main").get(0, 0)
    assert backlog > small.migrate
    write(store, "main", {"upsert_rows": vectors(100, 101)})
    assert generations(store, "main").get(0, 0) == 0
    assert verified(store, "main") == []


def test_startup_backfill_resumes_an_interrupted_drain(tmp_path, monkeypatch, small):
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    migrate = ivf._migrate
    calls = []

    def fail_second_chunk(*args):
        calls.append(args)
        if len(calls) == 2:
            raise sqlite3.OperationalError("database is locked")
        return migrate(*args)

    with monkeypatch.context() as patch:
        patch.setattr(ivf, "_migrate", fail_second_chunk)
        write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 100)})
    assert generations(store, "main").get(0, 0) > 0
    restarted = Store(path)
    index.backfill(restarted)
    assert generations(restarted, "main").get(0, 0) == 0
    assert verified(restarted, "main") == []


def peak_wal_size_under_overlapping_readers(path, writes):
    """Write while three reader threads keep overlapping snapshots open; return the peak WAL size."""
    store = Store(path)
    stop = threading.Event()

    def read_repeatedly(offset):
        stop.wait(offset)
        while not stop.is_set():
            with store.transaction() as db:
                db.execute("SELECT count(*) FROM docs").fetchone()
                stop.wait(0.02)

    readers = [threading.Thread(target=read_repeatedly, args=(i * 0.007,)) for i in range(3)]
    for reader in readers:
        reader.start()
    peak = 0
    try:
        for batch in range(writes):
            rows = [{"id": batch * 20 + i, "text": "x" * 500} for i in range(20)]
            write(store, "main", {"upsert_rows": rows})
            peak = max(peak, os.path.getsize(f"{path}-wal"))
    finally:
        stop.set()
        for reader in readers:
            reader.join()
    return peak


def test_wal_stays_bounded_under_overlapping_readers(tmp_path, monkeypatch):
    limit = 256 * 1024
    monkeypatch.setattr(store_module, "WAL_CHECKPOINT_RETRY_SECONDS", 0.01)
    monkeypatch.setenv("REEF_WAL_CHECKPOINT_BYTES", "0")
    unbounded = peak_wal_size_under_overlapping_readers(tmp_path / "off.sqlite", 80)
    monkeypatch.setenv("REEF_WAL_CHECKPOINT_BYTES", str(limit))
    bounded = peak_wal_size_under_overlapping_readers(tmp_path / "on.sqlite", 80)
    assert unbounded > 8 * limit
    assert bounded < 4 * limit


def both(store, name, body):
    """Search through IndexedSource and through the full scan; return (indexed, exhaustive)."""
    outcomes = []
    with store.transaction() as db:
        info = store.info(db, name)
        rows = [row for row, _ in store.scan(db, name)]
        for source in (IndexedSource(store, db, info), ListSource(rows)):
            outcomes.append(
                json.dumps(search(source, copy.deepcopy(body), info["schema"], info["metric"])[0])
            )
    return outcomes


def text_of_encoded_length(length, seed):
    """A string whose JSON encoding is exactly `length` UTF-8 bytes, with a multi-byte character."""
    body = "é" + str(seed) + "-"
    return body + "x" * (length - 2 - len(body.encode()))


def test_long_strings_get_no_postings_and_filters_on_them_still_match_the_scan(tmp_path):
    store = Store(tmp_path / "reef.sqlite")
    limit = attributes.MAX_POSTING_BYTES
    lengths = [limit - 2, limit - 1, limit, limit + 1, limit + 2, 4000]
    values = {length: text_of_encoded_length(length, length) for length in lengths}
    rows = []
    for i in range(60):
        length = lengths[i % len(lengths)]
        rows.append(
            {
                "id": i,
                "chunk": values[length],
                "tags": [values[length], "short"],
                "body": "coral reef" if i % 2 else "kelp forest",
                "tenant": f"t{i % 3}",
            }
        )
    schema = {"body": {"type": "string", "full_text_search": True}}
    write(store, "docs", {"schema": schema, "upsert_rows": rows})
    with store.transaction() as db:
        longest = db.execute("SELECT max(length(CAST(value AS BLOB))) FROM attrs").fetchone()[0]
    assert longest <= limit
    assert verified(store, "docs") == []

    over, under = values[limit + 1], values[limit]
    filters = [
        ["chunk", "Eq", under],
        ["chunk", "Eq", over],
        ["chunk", "In", [under, over]],
        ["chunk", "In", [values[limit - 1], under]],
        ["tags", "Contains", over],
        ["tags", "ContainsAny", [under, over]],
        ["tags", "Eq", [over, "short"]],
        ["And", [["chunk", "Eq", over], ["tenant", "Eq", "t1"]]],
        ["Or", [["chunk", "Eq", over], ["tenant", "Eq", "t1"]]],
    ]
    for expr in filters:
        for rank in (["id", "asc"], ["body", "BM25", "coral"]):
            body = {"rank_by": rank, "filters": expr, "top_k": 100}
            indexed, exhaustive = both(store, "docs", body)
            assert indexed == exhaustive, body
            assert json.loads(exhaustive), body
    with store.transaction() as db:
        info = store.info(db, "docs")
        source = IndexedSource(store, db, info)

        def planned(expr):
            body = {"rank_by": ["id", "asc"], "filters": expr}
            return attributes.candidates(source, body, info["schema"], cap=1000)

        assert planned(["chunk", "Eq", under]) is not None
        assert planned(["chunk", "Eq", over]) is None
        assert planned(["chunk", "In", [under, over]]) is None
        assert planned(["And", [["chunk", "Eq", over], ["tenant", "Eq", "t1"]]]) is not None
        assert attributes.scalar_equality_keys(source, ["chunk", "Eq", over], info["schema"]) is None


def test_attribute_posting_limit_is_part_of_the_index_signature(monkeypatch):
    schema = {"chunk": {"type": "string"}}
    before = index.signature(schema, None)
    monkeypatch.setattr(attributes, "MAX_POSTING_BYTES", attributes.MAX_POSTING_BYTES + 1)
    assert index.signature(schema, None) != before


def test_in_list_cap_counts_distinct_operands(tmp_path):
    store = Store(tmp_path / "reef.sqlite")
    rows = [{"id": i, "tenant": f"t{i % 4}"} for i in range(100)]
    write(store, "docs", {"upsert_rows": rows})
    cap = 30
    with store.transaction() as db:
        info = store.info(db, "docs")
        source = IndexedSource(store, db, info)

        def planned(expr):
            body = {"rank_by": ["id", "asc"], "filters": expr}
            return attributes.candidates(source, body, info["schema"], cap=cap)

        assert planned(["id", "In", [5] * (cap + 20)]) == {"5"}
        assert planned(["id", "In", [5, 6] * cap]) == {"5", "6"}
        assert planned(["id", "In", list(range(cap + 1))]) is None
    for expr in (["id", "In", [5] * 50], ["tenant", "In", ["t1"] * 50]):
        indexed, exhaustive = both(
            store, "docs", {"rank_by": ["id", "asc"], "filters": expr, "top_k": 100}
        )
        assert indexed == exhaustive


def database_fingerprint(path):
    """Schema text and file bytes, to prove a command left the database untouched."""
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        schema = db.execute("SELECT type,name,sql FROM sqlite_master ORDER BY name").fetchall()
    return schema, path.read_bytes()


def test_index_check_is_read_only_and_reports_an_outdated_database(tmp_path, capsys):
    path = tmp_path / "old.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE namespaces(name TEXT PRIMARY KEY, schema_json TEXT NOT NULL)")
        db.commit()
    before = database_fingerprint(path)
    assert index_cli.main(["check", "--db", str(path)]) == 1
    assert "predate this version" in capsys.readouterr().out
    assert database_fingerprint(path) == before


def test_index_check_runs_while_a_writer_holds_the_lock(tmp_path, capsys):
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 10)})
    with closing(sqlite3.connect(path, timeout=0)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        writer.execute("DELETE FROM write_windows")
        started = time.monotonic()
        assert index_cli.main(["check", "--db", str(path)]) == 0
        assert time.monotonic() - started < 5
        writer.rollback()
    assert "1 namespaces checked, 0 problems" in capsys.readouterr().out


def test_index_check_rejects_missing_and_corrupt_files(tmp_path, capsys):
    missing = tmp_path / "missing.sqlite"
    with pytest.raises(SystemExit) as exit_info:
        index_cli.main(["check", "--db", str(missing)])
    assert exit_info.value.code == 2
    assert not missing.exists()
    corrupt = tmp_path / "corrupt.sqlite"
    corrupt.write_bytes(b"not a database" * 100)
    assert index_cli.main(["check", "--db", str(corrupt)]) == 1
    assert "cannot be checked" in capsys.readouterr().out


def test_index_rebuild_cli_still_rebuilds(tmp_path, capsys):
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 10)})
    assert index_cli.main(["rebuild", "--db", str(path), "--namespace", "main"]) == 0
    assert index_cli.main(["rebuild", "--db", str(path), "--namespace", "absent"]) == 1
    assert "main: rebuilt" in capsys.readouterr().out
    assert verified(store, "main") == []


DEAD_PID = 2**30  # above Linux pid_max, so no process can have it


def staging_directories(directory):
    return sorted(path.name for path in directory.glob(f"{backup.STAGING_PREFIX}*"))


def populated_database(path, rows=300):
    store = Store(path)
    write(store, "main", {"upsert_rows": [{"id": i, "text": "y" * 1000} for i in range(rows)]})
    return store


def test_backup_removes_stale_staging_but_not_live_ones(tmp_path):
    path = tmp_path / "reef.sqlite"
    populated_database(path, rows=5)
    stale = tmp_path / f"{backup.STAGING_PREFIX}{DEAD_PID}-abc"
    live = tmp_path / f"{backup.STAGING_PREFIX}{os.getpid()}-def"
    for directory in (stale, live):
        directory.mkdir()
        (directory / "snapshot.sqlite3").write_bytes(b"partial")
    output = io.BytesIO()
    backup.backup(path, output)
    assert output.getvalue().startswith(b"SQLite format 3")
    assert staging_directories(tmp_path) == [live.name]


def test_sigterm_during_backup_removes_the_staging_directory(tmp_path):
    path = tmp_path / "reef.sqlite"
    populated_database(path)
    env = {**os.environ, "REEF_DB": str(path)}
    # Nobody reads stdout, so the copy blocks on a full pipe with the snapshot staged.
    process = subprocess.Popen(
        [sys.executable, "-m", "reef.backup"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        cwd=Path(backup.__file__).parent.parent,
    )
    try:
        for _ in range(200):
            if staging_directories(tmp_path) or process.poll() is not None:
                break
            time.sleep(0.05)
        assert staging_directories(tmp_path), process.stderr.read() if process.poll() else ""
        time.sleep(0.2)
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=20) == backup.TERMINATED_EXIT_CODE
    finally:
        process.kill()
        process.stdout.close()
        process.stderr.close()
    assert staging_directories(tmp_path) == []


def test_backup_to_output_file_is_atomic(tmp_path):
    path = tmp_path / "reef.sqlite"
    populated_database(path, rows=5)
    destination = tmp_path / "out" / "snapshot.sqlite3"
    destination.parent.mkdir()
    backup.backup_to_file(path, destination)
    with closing(sqlite3.connect(destination)) as db:
        assert db.execute("SELECT count(*) FROM docs").fetchone()[0] == 5
    assert sorted(p.name for p in destination.parent.iterdir()) == ["snapshot.sqlite3"]
    assert staging_directories(tmp_path) == []
    corrupt = tmp_path / "corrupt.sqlite"
    corrupt.write_bytes(b"not a database" * 100)
    failed = tmp_path / "out" / "failed.sqlite3"
    with pytest.raises(sqlite3.DatabaseError):
        backup.backup_to_file(corrupt, failed)
    assert sorted(p.name for p in destination.parent.iterdir()) == ["snapshot.sqlite3"]


HOLD_DATABASE = """
import sys
from reef.store import Store
store = Store(sys.argv[1], exclusive=True)
print("ready", flush=True)
sys.stdin.read()
"""


def test_second_server_process_on_a_database_fails_with_a_clear_error(tmp_path):
    path = tmp_path / "reef.sqlite"
    holder = subprocess.Popen(
        [sys.executable, "-c", HOLD_DATABASE, str(path)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        cwd=Path(backup.__file__).parent.parent,
    )
    try:
        assert holder.stdout.readline().strip() == "ready"
        with pytest.raises(store_module.DatabaseInUse, match="one server process per database"):
            Store(path, exclusive=True)
        # Tools that do not serve traffic still open the database.
        Store(path)
        Store(path, read_only=True)
    finally:
        holder.stdin.close()
        holder.wait(timeout=10)
        holder.stdout.close()
    Store(path, exclusive=True)
    Store(path, exclusive=True)  # a second store in the same process shares the claim


def test_process_lock_is_released_when_the_last_server_store_is_collected(tmp_path):
    path = tmp_path / "reef.sqlite"
    first, second = Store(path, exclusive=True), Store(path, exclusive=True)
    del first
    gc.collect()
    assert path.resolve() in store_module._claimed
    del second
    gc.collect()
    assert path.resolve() not in store_module._claimed
    probe = subprocess.run(
        [sys.executable, "-c", HOLD_DATABASE, str(path)],
        input="",
        capture_output=True,
        text=True,
        cwd=Path(backup.__file__).parent.parent,
        timeout=30,
    )
    assert probe.returncode == 0, probe.stderr
