"""Measurements for the open questions of the improvement plan that need no change to Reef.

Run from ``reef/`` with ``PYTHONPATH=.:docs/reports/r10/baseline``:

    python -m probes connections <chat db> <workdir> <out.json>
    python -m probes vectors <workdir> <out.json> --dims 512
    python -m probes exact <chat db> <out.json>
    python -m probes interpreter <out.json>
    python -m probes memory <chat db> <out.json>

connections: reads with today's new connection per transaction, with ``PRAGMA mmap_size`` of 1 GB,
with a pool of reused read connections, and with both. The application is patched in the server
process only. vectors: exact nearest-10 latency while one namespace grows. exact: its parts at 67,764 vectors. interpreter: threads that
fetch many SQLite rows one by one, or the same keys as one JSON value. memory: resident size of
processes that opened the database read-only.
"""

import argparse
import http.client
import json
import os
import sqlite3
import statistics
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

from benchmarks.read_perf import run as catalog
from benchmarks.read_perf.shapes import CHAT_SHAPES, Server, chat_path, percentile

MMAP, POOL = "BENCHMARK_MMAP_BYTES", "BENCHMARK_POOL"
PORT = 19583
VARIANTS = {
    "today": {},
    "mmap_1gb": {MMAP: str(1 << 30)},
    "pool": {POOL: "1"},
    "pool_and_mmap_1gb": {MMAP: str(1 << 30), POOL: "1"},
}
CHAT_READS = [
    "newest_in34",
    "bm25_word",
    "bm25_selective_word_in34",
    "bm25_sentence",
    "bm25_single_eq",
    "group_person_in34",
    "ann_10",
]
SIZES = [10_000, 25_000, 50_000, 67_764, 100_000, 200_000, 400_000]


def create_app():
    """Reef with memory mapping or a pool of read connections, as the environment says."""
    from reef import api, store

    mapped, pooled = int(os.getenv(MMAP, "0")), bool(os.getenv(POOL))
    idle = []
    original = store.Store._connect

    class Reused(store._Connection):
        def close(self):
            idle.append(self)

    def connect(self, write):
        if write or not pooled:
            db = original(self, write)
        elif idle:
            return idle.pop()
        else:
            db = sqlite3.connect(self.path, timeout=15, factory=Reused, check_same_thread=False)
        if mapped:
            db.execute(f"PRAGMA mmap_size={mapped}")
        return db

    store.Store._connect = connect
    return api.create_app()


def timed(server, path, body, count=20):
    """Latencies in ms of ``count`` requests after three untimed ones, on one connection."""
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=600)
    taken = []
    for _ in range(count + 3):
        started = time.perf_counter()
        status, _, data = server.request("GET" if body is None else "POST", path, body, connection)
        taken.append(1000 * (time.perf_counter() - started))
        if status != 200:
            raise RuntimeError(f"{path}: {status} {data[:300]}")
    connection.close()
    return taken[3:]


def connections(chat_db, workdir, out):
    """Median latencies of the read benchmark's four operations and of chat shapes per variant."""
    catalog_db = workdir / "catalog.db"
    if not catalog_db.exists():
        catalog.seed(catalog_db)
    result = {name: {} for name in VARIANTS}
    with (workdir / "probes.server.log").open("w") as log:
        # Two rounds in opposite orders, so drift does not favour one variant.
        for variants in (list(VARIANTS), list(VARIANTS)[::-1]):
            for name in variants:
                options = {"settings": VARIANTS[name], "app": "probes:create_app"}
                taken = {}
                with Server(catalog_db, PORT, log, **options) as server:
                    for case in catalog.cases():
                        if case["role"] == "admin":
                            body = case["body"] and json.loads(case["body"])
                            found = timed(server, case["path"], body, count=10)
                            taken.setdefault(case["kind"], []).extend(found)
                with Server(chat_db, PORT, log, **options) as server:
                    for shape in CHAT_READS:
                        taken[shape] = timed(server, chat_path(shape), CHAT_SHAPES[shape])
                for operation, values in taken.items():
                    result[name].setdefault(operation, []).extend(values)
    summary = {
        name: {
            operation: {
                "p50_ms": round(statistics.median(values), 2),
                "p95_ms": round(percentile(values, 0.95), 2),
                "n": len(values),
            }
            for operation, values in operations.items()
        }
        for name, operations in result.items()
    }
    out.write_text(json.dumps(summary, indent=1) + "\n")
    for operation in summary["today"]:
        print(operation, *(f"{name}={summary[name][operation]['p50_ms']}" for name in VARIANTS))


def vectors(workdir, out, dims):
    """Exact ANN latency as a namespace of float32 vectors grows."""
    from reef.config import index_settings
    from reef.store import Store

    index_settings.train_min = 10**9  # The exact scan needs no centroids.
    database = workdir / f"vectors-{dims}.db"
    rng = np.random.default_rng(3)
    query = rng.standard_normal(dims, dtype=np.float32).tolist()
    body = {"rank_by": ["vector", "ANN", query], "limit": 10}
    store = Store(database)
    results, written = [], 0
    with (workdir / "probes.server.log").open("w") as log:
        for size in SIZES:
            while written < size:
                stop = min(written + 2000, size)
                batch = rng.standard_normal((stop - written, dims), dtype=np.float32).tolist()
                rows = [{"id": written + i, "vector": vector} for i, vector in enumerate(batch)]
                schema = {"vector": {"type": f"[{dims}]f32", "ann": True}}
                store.submit(
                    "vectors",
                    {"upsert_rows": rows, "distance_metric": "cosine_distance", "schema": schema},
                )
                written = stop
            store.final_checkpoint()
            settings = {"REEF_ANN_EXACT_BELOW": str(10**9)}
            with Server(database, PORT, log, settings=settings) as server:
                path = "/v2/namespaces/vectors/query"
                started = time.perf_counter()
                server.request("POST", path, body)
                first = 1000 * (time.perf_counter() - started)
                taken = timed(server, path, body, count=7)
            row = {
                "vectors": size,
                "dims": dims,
                "first_ms": round(first, 1),
                "p50_ms": round(statistics.median(taken), 1),
                "microseconds_per_vector": round(1000 * statistics.median(taken) / size, 2),
            }
            results.append(row)
            print(json.dumps(row), flush=True)
    out.write_text(json.dumps(results, indent=1) + "\n")


def exact(chat_db, out):
    """Where an exact nearest-10 query over the chat vectors spends its time, in milliseconds."""
    from reef.ann import EXACT, SCAN_BATCH_ROWS
    from reef.ivf import _matrix
    from reef.ranking import dense_distances

    dims = 512
    query = np.random.default_rng(3).standard_normal(dims)
    taken = {"read": [], "convert": [], "score": [], "score_from_memory": []}
    with sqlite3.connect(f"file:{chat_db}?mode=ro", uri=True) as db:
        for _ in range(8):
            read = convert = score = 0
            cursor, blocks = db.execute(EXACT, ("chat", "vector")), []
            while True:
                started = time.perf_counter()
                rows = cursor.fetchmany(SCAN_BATCH_ROWS)
                fetched = time.perf_counter()
                read += fetched - started
                if not rows:
                    break
                blocks.append(_matrix([row[1] for row in rows], dims))
                matrix = blocks[-1].astype(np.float64)
                converted = time.perf_counter()
                dense_distances(matrix, query, "cosine_distance")
                convert, score = convert + converted - fetched, score + time.perf_counter() - converted
            started = time.perf_counter()
            for block in blocks:
                dense_distances(block.astype(np.float64), query, "cosine_distance")
            memory = time.perf_counter() - started
            for name, seconds in zip(taken, (read, convert, score, memory), strict=True):
                taken[name].append(1000 * seconds)
    # The first round reads the file into the page cache.
    result = {name: round(statistics.median(values[1:]), 1) for name, values in taken.items()}
    out.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result))


def voluntary_switches():
    """Voluntary context switches of this process."""
    import resource

    return resource.getrusage(resource.RUSAGE_SELF).ru_nvcsw


def interpreter(out):
    """Whether fetching rows hands the interpreter lock over once per row on this Python."""
    path = f"/dev/shm/interpreter-{os.getpid()}.db"
    keys = 68_000
    try:
        with sqlite3.connect(path) as db:
            db.execute("CREATE TABLE k(key TEXT PRIMARY KEY) WITHOUT ROWID")
            db.executemany("INSERT INTO k VALUES(?)", ((f"m{i:07}",) for i in range(keys)))

        def rows(db):
            return len([row[0] for row in db.execute("SELECT key FROM k")])

        def one_value(db):
            return len(json.loads(db.execute("SELECT json_group_array(key) FROM k").fetchone()[0]))

        def work(read, times):
            db = sqlite3.connect(path)
            for _ in range(times):
                assert read(db) == keys
            db.close()

        results = [{"python": sys.version.split()[0], "sqlite": sqlite3.sqlite_version, "keys": keys}]
        for read in (rows, one_value):
            for count in (1, 2, 4):
                threads = [threading.Thread(target=work, args=(read, 10)) for _ in range(count)]
                switches, started = voluntary_switches(), time.perf_counter()
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
                elapsed = time.perf_counter() - started
                row = {
                    "read": read.__name__,
                    "threads": count,
                    "reads_per_second": round(10 * count / elapsed, 1),
                    "voluntary_switches_per_read": round(
                        (voluntary_switches() - switches) / (10 * count), 1
                    ),
                }
                results.append(row)
                print(json.dumps(row), flush=True)
        out.write_text(json.dumps(results, indent=1) + "\n")
    finally:
        Path(path).unlink(missing_ok=True)


MEMORY = """
import json, sys
from pathlib import Path

def resident():
    lines = Path("/proc/self/status").read_text().splitlines()
    fields = dict(line.split(":", 1) for line in lines)
    return {name: round(int(fields[name].split()[0]) / 1024, 1) for name in ("VmRSS", "RssAnon")}

steps = {"python": resident()}
from reef import api
from reef.models import search
from reef.source import IndexedSource
from reef.store import Store
from benchmarks.read_perf.shapes import CHAT_SHAPES
steps["reef imported"] = resident()
store = Store(sys.argv[1], read_only=True)
with store.transaction() as db:
    info = store.info(db, "chat")
steps["database opened"] = resident()
for shape in ("newest_in34", "bm25_word", "ann_10", "word_count_in34"):
    with store.transaction() as db:
        search(IndexedSource(store, db, info), CHAT_SHAPES[shape], info["schema"], info["metric"])
    steps["after " + shape] = resident()
print(json.dumps(steps))
"""


def memory(chat_db, out):
    """Resident MiB of one reader process, step by step."""
    done = subprocess.run(
        [sys.executable, "-c", MEMORY, str(chat_db)], check=True, capture_output=True, text=True
    )
    out.write_text(json.dumps(json.loads(done.stdout), indent=1) + "\n")
    print(done.stdout.strip())


def main():
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name, places in (
        ("connections", ["db", "workdir", "out"]),
        ("vectors", ["workdir", "out"]),
        ("exact", ["db", "out"]),
        ("interpreter", ["out"]),
        ("memory", ["db", "out"]),
    ):
        command = commands.add_parser(name)
        for place in places:
            command.add_argument(place, type=Path)
        if name == "vectors":
            command.add_argument("--dims", type=int, default=512)
    args = parser.parse_args()
    if args.command == "connections":
        connections(args.db, args.workdir, args.out)
    elif args.command == "vectors":
        vectors(args.workdir, args.out, args.dims)
    elif args.command == "exact":
        exact(args.db, args.out)
    elif args.command == "interpreter":
        interpreter(args.out)
    else:
        memory(args.db, args.out)


if __name__ == "__main__":
    main()
