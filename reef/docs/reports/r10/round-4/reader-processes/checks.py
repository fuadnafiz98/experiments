"""Checks of the prototype: equal answers, consistency, start, a killed reader, the write-ahead log.

From reef/ of a copy with prototype.patch, with a chat database of any scale:

    python .../checks.py small.db <scratch directory>
"""

import json
import multiprocessing
import os
import signal
import sqlite3
import statistics
import sys
import time
from contextlib import closing
from pathlib import Path

from benchmarks.read_perf.shapes import CHAT_SHAPES, Server, chat_path, digest

WRITES, ROWS = 300, 500
FIRST = {"rank_by": ["id", "asc"], "limit": 1}
SCHEMA = {"text": {"type": "string", "full_text_search": True}, "vector": "[2]f32"}


def same_answers(database):
    """Every chat shape, answered by threads and by two readers."""
    found = {}
    for readers in ("0", "2"):
        settings = {"REEF_READ_PROCESSES": readers}
        with open(os.devnull, "w") as log, Server(database, 19746, log, settings=settings) as server:
            for shape, body in CHAT_SHAPES.items():
                status, headers, data = server.request("POST", chat_path(shape), body)
                answer = digest(data) if status == 200 else data
                found.setdefault(shape, []).append((status, answer, headers.get("x-reef-plan")))
    different = [shape for shape, (threads, pool) in found.items() if threads != pool]
    print(len(found), "shapes, different:", different)


def echo(pipe):
    while True:
        pipe.send(pipe.recv())


def round_trips():
    context = multiprocessing.get_context("spawn")
    here, there = context.Pipe()
    process = context.Process(target=echo, args=(there,), daemon=True)
    process.start()
    for size in (200, 10_000, 1_000_000):
        times = []
        for _ in range(300):
            start = time.perf_counter()
            here.send(b"x" * size)
            here.recv()
            times.append(1000 * (time.perf_counter() - start))
        print(f"{size} bytes to a process and back: {statistics.median(times):.3f} ms")
    process.kill()


def row(number):
    """A row that a word, a vector and the newest-first order all find at once."""
    angle = [float(number), 1.0]
    return {"id": number, "n": number, "text": f"common word{number}", "vector": angle}


def read_back(store, pipes):
    """Each acknowledged write is in the next answer of every reader, on four read paths."""
    write = {"schema": SCHEMA, "distance_metric": "euclidean_squared"}
    store.submit("probe", write | {"upsert_rows": [row(number) for number in range(ROWS)]})
    seen, paths = 0, set()
    for number in range(ROWS, ROWS + WRITES):
        store.submit("probe", {"upsert_rows": [row(number)]})
        queries = [
            {"rank_by": ["vector", "ANN", [float(number), 1.0]], "limit": 1},
            {"rank_by": ["text", "BM25", f"word{number}"], "limit": 1},
            {"rank_by": ["n", "desc"], "limit": 1},
            {"aggregate_by": {"count": ["Count"]}},
        ]
        for query in queries:
            for pipe in pipes:
                pipe.send(("probe", query, 30.0))
            for pipe in pipes:
                reply = pipe.recv()
                if isinstance(reply, Exception):
                    raise reply
                answer = json.loads(reply[0])
                paths.update(reply[4])
                if "rows" in answer:
                    assert [found["id"] for found in answer["rows"]] == [number], (query, answer)
                else:
                    assert answer["aggregations"]["count"] == number + 1, answer
                seen += 1
    print(f"{seen} of {4 * 4 * WRITES} answers had the write; paths {sorted(paths)}")


def caches_vectors(path):
    """Whether a store opened as a reader opens it keeps the vectors that read_back() asks for."""
    from reef import vector_cache
    from reef.models import search
    from reef.source import IndexedSource
    from reef.store import Store

    store = Store(path, read_only=True)
    store.read_only = False
    with store.transaction() as db:
        info = store.info(db, "probe")
        query = {"rank_by": ["vector", "ANN", [1.0, 1.0]], "limit": 1}
        search(IndexedSource(store, db, info), query, info["schema"], info["metric"])
    return vector_cache.used(store)


def main():
    from reef.reader_pool import Pool

    from reef.store import Store

    same_answers(sys.argv[1])
    copy = Path(sys.argv[2]) / "checks.db"
    for suffix in ("", "-wal", "-shm"):
        Path(f"{copy}{suffix}").unlink(missing_ok=True)
    with closing(sqlite3.connect(sys.argv[1])) as source, closing(sqlite3.connect(copy)) as target:
        source.backup(target)
    store = Store(copy)
    print("load average", os.getloadavg()[0])
    round_trips()

    name = chat_path("newest_in34").split("/")[3]
    for _ in range(3):
        start = time.perf_counter()
        pool = Pool(copy, 1)
        pool.ask(name, FIRST, 30.0)
        print(f"start of a reader to its first answer: {1000 * (time.perf_counter() - start):.0f} ms")
        os.kill(pool.pids[0], signal.SIGKILL)

    os.environ["READER_CACHE"] = "1"
    pool = Pool(copy, 4)
    pipes = [pool.free.get() for _ in range(4)]
    # The server has connections of its own; without one, closing the last connection empties the log.
    with closing(sqlite3.connect(copy)) as held:
        held.execute("SELECT count(*) FROM namespaces").fetchone()
        read_back(store, pipes)
        print("bytes of vectors a reader keeps:", caches_vectors(copy))
        log = Path(f"{copy}-wal")
        before, store.wal_limit = log.stat().st_size, 1
        store.checkpoint_wal()
        print(f"log with four waiting readers: {before} bytes, after a checkpoint {log.stat().st_size}")

    for pipe in pipes:
        pipe.send((name, CHAT_SHAPES["bm25_word_all_matches"], 30.0))
    killed = time.perf_counter()
    for pid in pool.pids:
        os.kill(pid, signal.SIGKILL)
    for pipe in pipes:
        try:
            pipe.recv()
            print("answered before it was killed")
        except (EOFError, ConnectionResetError) as error:
            print(type(error).__name__, f"{1000 * (time.perf_counter() - killed):.1f} ms after SIGKILL")
    store.submit("probe", {"upsert_rows": [row(0)]})
    with store.transaction() as db:
        print("after a write, quick_check:", db.execute("PRAGMA quick_check(1)").fetchone()[0])


if __name__ == "__main__":
    main()
