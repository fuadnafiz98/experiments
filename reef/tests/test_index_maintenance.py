"""Index maintenance under concurrent writers: training publication, drains, WAL and backups."""

import copy
import gc
import io
import json
import os
import random
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import verified, write

from reef import attributes, backup, builder, index, index_cli, ivf, worker
from reef import store as store_module
from reef.maintenance import Startup, reclaim_steps, storage_stats
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store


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


def test_index_rebuild_cli_works_beside_a_writer(tmp_path, monkeypatch, capsys):
    """Another process writes between the steps, and its rows are in the finished index."""
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 100)})
    write(store, "small", {"upsert_rows": [{"id": 1}]})
    monkeypatch.setattr(builder, "FIRST_WORK_MS", 0)
    monkeypatch.setattr(builder, "MAX_WORK_MS", 0)
    clear, steps = builder._clear, []

    def clear_after_a_write(*args):
        steps.append(args)
        return clear(*args)

    def write_between(kind, size, *args, **options):
        write(
            store, "main", {"upsert_rows": vectors(200 + len(steps), 201 + len(steps)), "deletes": [7]}
        )
        return 0

    monkeypatch.setattr(builder, "_clear", clear_after_a_write)
    monkeypatch.setattr(builder, "next_size", write_between)
    assert index_cli.main(["rebuild", "--db", str(path)]) == 0
    assert capsys.readouterr().out == "main: rebuilt\nsmall: rebuilt\n"
    assert steps and verified(store, "main") == [] == verified(store, "small")
    monkeypatch.setenv("REEF_INDEX", "0")
    assert index_cli.main(["rebuild", "--db", str(path), "--namespace", "small"]) == 0
    assert "small: not indexed" in capsys.readouterr().out


def test_reclaim_leaves_the_checkpoint_out_of_its_turns(tmp_path):
    """Copying the log into the database takes long, and writers wait for a turn, not between two."""
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    rows = [{"id": i, "text": f"{i:04}" * 1000} for i in range(3000)]
    schema = {"text": {"type": "string", "filterable": False}}
    # The file can only shrink by moving the pages of the second namespace forward.
    for name in ("main", "kept"):
        write(store, name, {"schema": schema, "upsert_rows": rows})
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='main'")
    sizes = []

    @contextmanager
    def turn():
        before = path.stat().st_size
        yield
        sizes.append((before, path.stat().st_size))

    with closing(sqlite3.connect(path)) as other:
        other.execute("SELECT count(*) FROM docs").fetchone()
        assert reclaim_steps(path, 1024, turn) > 3000
    assert len(sizes) > 2 and all(before == after for before, after in sizes)
    assert path.stat().st_size < sizes[0][0] * 0.7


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


WAIT = 30


@pytest.fixture
def served(tmp_path, small):
    """A store whose index maintenance runs on the worker, as in the server."""
    store = Store(tmp_path / "reef.sqlite")
    startup = Startup(store)
    startup.start()
    assert startup.wait(WAIT)
    yield store
    startup.stop(WAIT)


def queued_only(store):
    """Give the store a worker that never runs a job; return the list of its jobs."""
    jobs = []
    store.worker = SimpleNamespace(submit=lambda *job: jobs.append(job))
    return jobs


def backlog(store, name="main"):
    """How many rows are not in the newest generation."""
    with store.transaction() as db:
        newest = db.execute("SELECT max(gen) FROM centroids WHERE name=?", (name,)).fetchone()[0]
    return sum(count for gen, count in generations(store, name).items() if gen < newest)


def test_a_write_does_not_wait_for_the_training_it_causes(served, monkeypatch):
    kmeans, started, release = ivf._kmeans, threading.Event(), threading.Event()

    def blocked(data, k, metric):
        started.set()
        assert release.wait(WAIT)
        return kmeans(data, k, metric)

    monkeypatch.setattr(ivf, "_kmeans", blocked)
    try:
        write(served, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 40)})
        assert started.wait(WAIT)
        # Writes to the same namespace and to another one pass, and do not void the run.
        write(served, "main", {"upsert_rows": vectors(40, 45), "deletes": [3]})
        write(served, "other", {"upsert_rows": [{"id": 1}]})
        assert generations(served, "main") == {0: 44}
        assert verified(served, "main") == []
        assert not served.worker.wait_idle(0)
    finally:
        release.set()
    assert served.worker.wait_idle(WAIT)
    assert generations(served, "main") == {1: 44}
    assert verified(served, "main") == []


def test_a_write_leaves_older_generations_to_the_worker(tmp_path, small):
    store = Store(tmp_path / "reef.sqlite")
    write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 40)})
    write(store, "main", {"upsert_rows": vectors(40, 170)})
    old = generations(store, "main")[1]
    jobs = queued_only(store)
    write(store, "main", {"upsert_rows": vectors(170, 171)})
    assert generations(store, "main")[1] == old and jobs == [(worker.MAINTAIN, "main")]
    # The write that removes the last row of a generation also removes its centroids.
    with store.transaction() as db:
        rows = db.execute("SELECT key FROM ivf WHERE name='main' AND gen=1").fetchall()
    write(store, "main", {"deletes": [int(key) for (key,) in rows]})
    assert list(generations(store, "main")) == [2]
    assert verified(store, "main") == []
    # Without a worker the writes move the rows themselves.
    store.worker = None
    write(store, "main", {"upsert_rows": vectors(1000, 1700)})
    left = backlog(store)
    assert left > 0
    write(store, "main", {"upsert_rows": vectors(0, 1)})
    assert backlog(store) < left


@pytest.mark.parametrize("seed", range(3))
def test_writes_and_worker_steps_interleave(served, monkeypatch, seed):
    """After every write the index is consistent and probing every cluster answers like the scan."""
    monkeypatch.setenv("REEF_ANN_PROBES", "all")
    rng = random.Random(seed)
    monkeypatch.setattr(ivf, "_pause_between_chunks", lambda held: time.sleep(rng.random() / 200))
    live = set()
    write(served, "main", {"distance_metric": "euclidean_squared", "upsert_rows": vectors(0, 2)})
    mixed = 0
    for batch in range(60):
        rows = [
            {"id": batch * 100 + i, "vector": [rng.gauss(0, 1), rng.gauss(0, 1)]}
            for i in range(rng.randint(1, 30))
        ]
        live.update(row["id"] for row in rows)
        write(served, "main", {"upsert_rows": rows})
        gone = rng.sample(sorted(live), min(len(live), rng.randint(0, 6)))
        live.difference_update(gone)
        write(served, "main", {"deletes": gone})
        assert verified(served, "main") == []
        mixed += len(generations(served, "main")) > 1
        body = {"rank_by": ["vector", "ANN", [0.1, 0.2]], "top_k": 15}
        indexed, exhaustive = both(served, "main", body)
        assert indexed == exhaustive
    assert mixed
    assert served.worker.wait_idle(WAIT)
    assert len(generations(served, "main")) == 1
    assert verified(served, "main") == []


def test_a_stop_in_the_middle_of_a_drain_is_resumed_by_the_next_start(tmp_path, monkeypatch, small):
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    startup = Startup(store)
    startup.start()
    assert startup.wait(WAIT)
    steps = []

    def cancel_after_two_steps(held):
        steps.append(held)
        if len(steps) == 2:
            startup.worker.cancel()

    with monkeypatch.context() as patch:
        patch.setattr(ivf, "_pause_between_chunks", cancel_after_two_steps)
        write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 100)})
        startup.worker._thread.join(WAIT)
        startup.stop(WAIT)
    assert len(steps) == 2 and backlog(store) > 0
    assert store.worker is None and verified(store, "main") == []
    restarted = Store(path)
    startup = Startup(restarted)
    startup.start()
    try:
        assert startup.wait(WAIT) and startup.worker.wait_idle(WAIT)
        assert backlog(restarted) == 0
        assert verified(restarted, "main") == []
    finally:
        startup.stop(WAIT)


def test_a_busy_database_puts_the_maintenance_back_in_the_queue(served, monkeypatch):
    monkeypatch.setattr(worker, "RETRY_SECONDS", 0.05)
    migrate, calls = ivf._migrate, []

    def busy_once(*args):
        calls.append(args)
        if len(calls) == 1:
            raise store_module.WriteBusy(0.0)
        return migrate(*args)

    monkeypatch.setattr(ivf, "_migrate", busy_once)
    write(served, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 40)})
    assert served.worker.wait_idle(WAIT)
    assert len(calls) > 1 and generations(served, "main") == {1: 40}


def test_a_failed_job_does_not_end_the_worker(served, monkeypatch, caplog):
    with monkeypatch.context() as patch:
        patch.setattr(ivf, "_kmeans", lambda *args: 1 / 0)
        write(served, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 40)})
        assert served.worker.wait_idle(WAIT)
    assert "background job maintain main failed" in caplog.text
    write(served, "main", {"upsert_rows": vectors(40, 41)})
    assert served.worker.wait_idle(WAIT)
    assert generations(served, "main") == {1: 41}


def test_equal_waiting_jobs_run_once_in_the_order_of_arrival():
    done, release = [], threading.Event()

    def run(name, stop):
        assert release.wait(WAIT)
        done.append(name)

    store = SimpleNamespace(worker=None)
    background = worker.Worker(store, {worker.MAINTAIN: run})
    for name in ("a", "b", "a", "c", "b"):
        background.submit(worker.MAINTAIN, name)
    waiting = {name: value for name, _, value in background.gauges()}
    assert waiting == {"reef_worker_jobs_waiting": 3, "reef_worker_jobs_running": 0}
    background.start()
    assert store.worker is background
    release.set()
    assert background.wait_idle(WAIT)
    assert done == ["a", "b", "c"]
    background.stop(WAIT)
    assert store.worker is None


def test_steps_grow_and_shrink_towards_the_time_they_may_take():
    def after(held, size=200):
        return worker.next_size(worker.MAINTAIN, size, held, most=2000)

    assert after(worker.STEP_SECONDS) == 200
    assert after(worker.STEP_SECONDS / 1.5) == 300
    assert after(0.0) == 400 and after(10.0) == 100
    assert after(0.0, 1500) == 2000 and after(10.0, 1) == 1
    assert worker.next_size(worker.MAINTAIN, 60, 10.0, least=50, most=2000) == 50
    assert worker.next_size(worker.MAINTAIN, 16, 10.0, least=50, most=16) == 16


def test_a_drain_advances_where_every_step_is_slow(tmp_path, monkeypatch, small):
    """The time of a step that does not depend on its rows must not shrink the steps to one row."""
    monkeypatch.setattr(worker, "STEP_SECONDS", 0.0)
    monkeypatch.setattr(small, "migrate", 2000)
    monkeypatch.setattr(small, "drain_pause", 0)
    steps = []
    monkeypatch.setattr(ivf, "_pause_between_chunks", steps.append)
    store = Store(tmp_path / "reef.sqlite")
    write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 1000)})
    assert generations(store, "main") == {1: 1000}
    # 200 rows, 100, and then the least number.
    assert len(steps) == 2 + 700 / ivf.MIN_DRAIN_ROWS


def rewrite_everything(store):
    """Change, delete, null and restore vectors; the last row leaves and returns with its vector."""
    write(store, "main", {"upsert_rows": [{"id": i, "vector": [9.0, -i - 1.0]} for i in range(10)]})
    write(store, "main", {"deletes": list(range(10, 20))})
    write(store, "main", {"deletes": [20]})
    write(store, "main", {"upsert_rows": vectors(20, 21)})


def recreate(store):
    """Replace the namespace by one of the same name with as many trainings."""
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='main'")
    body = {"distance_metric": "euclidean_squared", "upsert_rows": vectors(0, 50)}
    write(store, "main", body)
    with store.transaction(write=True) as db:
        blob = ivf.vector_blob([0.0, 1.0])
        db.execute("INSERT INTO centroids VALUES('main','vector',1,1,50,?)", (blob,))


@pytest.mark.parametrize("change", [rewrite_everything, recreate])
def test_writes_pass_while_a_drain_step_finds_the_clusters(tmp_path, monkeypatch, small, change):
    """A step computes without the write lock, and leaves alone what was written meanwhile."""
    monkeypatch.setenv("REEF_ANN_PROBES", "all")
    path = tmp_path / "reef.sqlite"
    store, other = Store(path), Store(path)
    queued_only(other)
    assign, seen = ivf._assign, []

    def assign_after_writes(moving, *args):
        labels = assign(moving, *args)
        if not seen:
            seen.append(len(moving))
            change(other)
        return labels

    queued_only(store)
    write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 100)})
    monkeypatch.setattr(small, "migrate", 60)
    monkeypatch.setattr(ivf, "_assign", assign_after_writes)
    ivf.run_maintenance(store, "main")
    assert seen == [60]
    assert backlog(store) == 0
    assert verified(store, "main") == []
    body = {"rank_by": ["vector", "ANN", [0.1, 0.2]], "top_k": 100}
    indexed, exhaustive = both(store, "main", body)
    assert indexed == exhaustive


def test_a_stop_ends_the_maintenance_before_the_next_part(tmp_path, monkeypatch, small):
    store, stop = Store(tmp_path / "reef.sqlite"), threading.Event()
    queued_only(store)
    write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 100)})
    ran = []
    monkeypatch.setattr(ivf, "_drain", lambda *args: (ran.append("drain"), stop.set()))
    monkeypatch.setattr(ivf, "_train", lambda *args: ran.append("train"))
    ivf.run_maintenance(store, "main", stop)
    assert ran == ["drain"]


def test_a_stopped_server_starts_again_with_its_worker(tmp_path, small):
    """The jobs that the stop gave up are found by the backfill of the second start."""
    store = Store(tmp_path / "reef.sqlite")
    startup = Startup(store)
    startup.start()
    assert startup.wait(WAIT)
    startup.stop(WAIT)
    queued_only(store)
    write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 100)})
    assert generations(store, "main") == {0: 100}
    startup.start()
    try:
        assert store.worker is startup.worker
        assert startup.wait(WAIT) and startup.worker.wait_idle(WAIT)
        assert generations(store, "main") == {1: 100}
    finally:
        startup.stop(WAIT)
    assert store.worker is None


def test_the_log_shrinks_again_after_a_reader_outlived_many_worker_steps(tmp_path, monkeypatch, small):
    """Every step appends to the write-ahead log, which cannot be reused while the reader is open."""
    limit = 64 * 1024
    monkeypatch.setenv("REEF_WAL_CHECKPOINT_BYTES", str(limit))
    monkeypatch.setattr(store_module, "WAL_CHECKPOINT_RETRY_SECONDS", 0.0)
    path = tmp_path / "reef.sqlite"
    store = Store(path)
    startup = Startup(store)
    startup.start()
    try:
        write(store, "other", {"upsert_rows": [{"id": 1}]})
        with closing(sqlite3.connect(path)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM docs").fetchone()
            write(store, "main", {"distance_metric": "cosine_distance", "upsert_rows": vectors(0, 300)})
            assert startup.worker.wait_idle(WAIT)
            assert storage_stats(path)["wal_bytes"] > limit
            assert reader.execute("SELECT count(*) FROM docs").fetchone() == (1,)
        assert generations(store, "main") == {1: 300}
        write(store, "other", {"upsert_rows": [{"id": 2}]})
        assert storage_stats(path)["wal_bytes"] <= limit
    finally:
        startup.stop(WAIT)
