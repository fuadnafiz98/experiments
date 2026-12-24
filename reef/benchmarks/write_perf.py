"""How long large edits take, and how long other writers wait for them.

Run from a checkout's ``reef/`` directory over a database seeded with
``python -m benchmarks.read_perf.shapes seed <db> --corpus chat``:

    python -m benchmarks.write_perf <db> <out.json> --workdir <dir> --port <port>

Every probe runs on its own copy of the database, made in ``--workdir`` and removed afterwards:

    delete_channel  delete_by_filter of one channel
    patch_channel   patch_by_filter of one attribute on one channel
    delete_older    delete_by_filter of the older half by time
    ascii_folding   a schema change that rebuilds the text index
    batches         5,120 rows in batches of 256

During the first four, a second client posts one row every 100 ms to another namespace, from two
seconds before the edit until two seconds after it; a post that cannot start on time starts late.
Each probe runs without and with a client that repeats ``bm25_sentence`` on the edited namespace.

The server is Reef with timers around its write phases. ``phases`` holds seconds of the edit:
``wait_lock`` for SQLite's write lock, ``locked`` from getting it to the end of the commit, and
inside that ``apply`` (reading, matching and changing rows; ``scan`` is its reading part), ``index``
(all index maintenance; ``index_text`` and the like are its parts) and ``commit``. With ``batches`` they are sums over
all requests. Phases of the posts are not recorded. ``BENCHMARK_SWITCH_INTERVAL`` in the environment
sets the server's ``sys.setswitchinterval`` in seconds.
"""

import argparse
import http.client
import json
import os
import shutil
import statistics
import sys
import threading
import time
from contextlib import contextmanager
from functools import wraps
from pathlib import Path

from benchmarks.generate import CHAT_DOCS, CHAT_SCHEMA, CHAT_TEXT_SEARCH, ChatCorpus
from benchmarks.read_perf.shapes import CHAT, CHAT_SHAPES, Server, chat_path, chat_write, percentile
from benchmarks.read_perf.sweep import SWITCH_INTERVAL

OTHER = "other"
CHANNEL = ["channel_id", "Eq", "c01"]
HALF = "2025-07-02T12:00:00Z"
TEXT = CHAT_SCHEMA["text"]
FOLDED = {**TEXT, "full_text_search": {**CHAT_TEXT_SEARCH, "ascii_folding": True}}
EDITS = {
    "delete_channel": {"delete_by_filter": CHANNEL},
    "patch_channel": {"patch_by_filter": {"filters": CHANNEL, "patch": {"channel_id": "c40"}}},
    "delete_older": {"delete_by_filter": ["ts", "Lt", HALF]},
    "ascii_folding": {"schema": {"text": FOLDED}},
}
BATCHES = "batches"
BATCH_ROWS, BATCH_SIZE = 5120, 256
POST_EVERY_SECONDS = 0.1
AROUND_SECONDS = 2
SEARCH = "bm25_sentence"
PHASES = "BENCHMARK_PHASES"


def create_app():
    """The Reef application with timers around its write phases, appended to a file per write."""
    from reef import api, attributes, index, ivf, ordered, store, text_index

    if interval := os.getenv(SWITCH_INTERVAL):
        sys.setswitchinterval(float(interval))
    current = threading.local()
    output = open(os.environ[PHASES], "a", buffering=1)

    def timed(module, name, phase):
        original = getattr(module, name)

        @wraps(original)
        def measured(*args, **kwargs):
            record = getattr(current, "record", None)
            started = time.perf_counter()
            try:
                return original(*args, **kwargs)
            finally:
                if record is not None:
                    record[phase] = record.get(phase, 0) + time.perf_counter() - started

        setattr(module, name, measured)

    timed(store, "apply", "apply")
    timed(store.Rows, "scan", "scan")
    timed(index, "update", "index")
    for module, phase in ((attributes, "attributes"), (ordered, "ordered"), (text_index, "text")):
        timed(module, "update", f"index_{phase}")
    timed(ivf, "update", "index_vectors")

    original_write, original_transaction = store.Store.write, store.Store.transaction
    original_exit = store._Connection.__exit__

    def write(self, db, name, body, **kwargs):
        current.record["namespace"] = name
        return original_write(self, db, name, body, **kwargs)

    def leave(self, *exc):
        """End of a transaction: the commit and with it the write lock."""
        started = time.perf_counter()
        try:
            return original_exit(self, *exc)
        finally:
            if (record := getattr(self, "phases", None)) is not None:
                record["commit"] = time.perf_counter() - started
                record["locked"] = time.perf_counter() - record.pop("locked_at")

    @contextmanager
    def transaction(self, write=False):
        if not write:
            with original_transaction(self) as db:
                yield db
            return
        started = time.perf_counter()
        with original_transaction(self, write=True) as db:
            locked_at = time.perf_counter()
            record = db.phases = {"wait_lock": locked_at - started, "locked_at": locked_at}
            current.record = record
            try:
                yield db
            finally:
                current.record = None
        if "namespace" in record:
            output.write(json.dumps(record) + "\n")

    store.Store.write = write
    store.Store.transaction = transaction
    store._Connection.__exit__ = leave
    return api.create_app()


def message(position):
    """A row like the chat messages, without a vector, for the other namespace."""
    return {"id": f"post{position}", "channel_id": "c00", "author_id": "p1", "text": "the mast is up"}


class Poster:
    """A client that posts one row every 100 ms to another namespace."""

    def __init__(self, server):
        self.server = server
        self.posts = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join()

    def _run(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=600)
        body = {"schema": {"text": TEXT}}
        due = time.perf_counter()
        while not self._stop.wait(max(0, due - time.perf_counter())):
            body["upsert_rows"] = [message(len(self.posts))]
            started = time.perf_counter()
            status, _, _ = self.server.request("POST", f"/v2/namespaces/{OTHER}", body, connection)
            ended = time.perf_counter()
            self.posts.append((started, ended, status))
            due = max(due + POST_EVERY_SECONDS, ended)
        connection.close()


class Searcher:
    """A client that repeats one search."""

    def __init__(self, server, active=True):
        self.server = server
        self.active = active
        self.searches = []
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run)

    def __enter__(self):
        if self.active:
            self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self.active:
            self._thread.join()

    def _run(self):
        connection = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=600)
        while not self._stop.is_set():
            started = time.perf_counter()
            status, _, _ = self.server.request(
                "POST", chat_path(SEARCH), CHAT_SHAPES[SEARCH], connection
            )
            self.searches.append((started, time.perf_counter(), status))
        connection.close()


def before(events, begun):
    """Summary in ms of the (start, end, status) events that ended before the edit began."""
    return latencies([event for event in events if event[1] <= begun], 0, begun)


def latencies(events, begun, ended):
    """Summary in ms of the (start, end, status) events that overlap an interval."""
    during = [event for event in events if event[1] > begun and event[0] < ended]
    good = [1000 * (end - start) for start, end, status in during if status == 200]
    return {
        "answered": len(good),
        "failed": [
            {"status": status, "ms": round(1000 * (end - start))}
            for start, end, status in during
            if status != 200
        ],
        "median_ms": round(statistics.median(good), 1) if good else None,
        "p95_ms": round(percentile(good, 0.95), 1) if good else None,
        "slowest_ms": round(max(1000 * (end - start) for start, end, _ in during), 1)
        if during
        else None,
    }


def phases_of(path, name):
    """Sums of the recorded phases of all writes to a namespace, in seconds."""
    total = {}
    for line in path.read_text().splitlines():
        record = json.loads(line)
        if record.pop("namespace") == name:
            for phase, seconds in record.items():
                total[phase] = round(total.get(phase, 0) + seconds, 3)
    return total


def run_edit(server, name, searching):
    """One large edit beside a poster and, if asked, a searcher."""
    edit = EDITS[name]
    count = {"aggregate_by": {"n": ["Count"]}}
    if "delete_by_filter" in edit:
        count["filters"] = edit["delete_by_filter"]
    elif "patch_by_filter" in edit:
        count["filters"] = edit["patch_by_filter"]["filters"]
    _, _, data = server.request("POST", f"/v2/namespaces/{CHAT}/query", count)
    with Searcher(server, searching) as searcher, Poster(server) as poster:
        time.sleep(AROUND_SECONDS)
        begun = time.perf_counter()
        status, _, answer = server.request("POST", f"/v2/namespaces/{CHAT}", edit)
        ended = time.perf_counter()
        time.sleep(AROUND_SECONDS)
    if status != 200:
        raise RuntimeError(f"{name}: {status} {answer[:300]}")
    return {
        "rows": json.loads(data)["aggregations"]["n"],
        "seconds": round(ended - begun, 3),
        "posts_before": before(poster.posts, begun),
        "posts_during": latencies(poster.posts, begun, ended),
        "searches_before": before(searcher.searches, begun),
        "searches_during": latencies(searcher.searches, begun, ended),
    }


def run_batches(server, bodies, searching):
    """The batch writes, beside a searcher if asked."""
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=600)
    writes = []
    with Searcher(server, searching) as searcher:
        time.sleep(AROUND_SECONDS)
        begun = time.perf_counter()
        for body in bodies:
            started = time.perf_counter()
            status, _, answer = server.request("POST", f"/v2/namespaces/{CHAT}", body, connection)
            writes.append((started, time.perf_counter(), status))
            if status != 200:
                raise RuntimeError(f"batch: {status} {answer[:300]}")
        ended = time.perf_counter()
    connection.close()
    return {
        "rows": BATCH_ROWS,
        "seconds": round(ended - begun, 3),
        "rows_per_second": round(BATCH_ROWS / (ended - begun), 1),
        "batches": latencies(writes, begun, ended),
        "searches_during": latencies(searcher.searches, begun, ended),
    }


def batch_bodies(docs):
    """Requests that add 5,120 messages after the seeded ones."""
    rows = ChatCorpus(docs, extra=BATCH_ROWS).later_rows()
    return [chat_write(rows[start : start + BATCH_SIZE]) for start in range(0, BATCH_ROWS, BATCH_SIZE)]


def probe(args, name, searching, bodies, log):
    """One probe on a fresh copy of the database."""
    database, phases = args.workdir / "write.db", args.workdir / "phases.jsonl"
    leftovers = [args.workdir / f"write.db{suffix}" for suffix in ("", "-wal", "-shm", ".lock")]
    try:
        shutil.copyfile(args.db, database)
        settings = {PHASES: str(phases)}
        with Server(
            database, args.port, log, settings=settings, app="benchmarks.write_perf:create_app"
        ) as server:
            server.request("POST", chat_path(SEARCH), CHAT_SHAPES[SEARCH])
            if name == BATCHES:
                result = run_batches(server, bodies, searching)
            else:
                result = run_edit(server, name, searching)
        return {
            "probe": name,
            "searching": searching,
            **result,
            "phases": phases_of(phases, CHAT),
        }
    finally:
        for path in [*leftovers, phases]:
            path.unlink(missing_ok=True)


def main():
    """Command-line entry point."""
    names = [*EDITS, BATCHES]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("db", type=Path, help="seeded chat database; it is only copied")
    parser.add_argument("out", type=Path)
    parser.add_argument("--workdir", type=Path, required=True, help="space for one copy of the database")
    parser.add_argument("--port", type=int, default=19582)
    parser.add_argument("--only", default=",".join(names), help="comma-separated probe names")
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--scale", choices=list(CHAT_DOCS), default="full", help="size of the database")
    args = parser.parse_args()
    wal = Path(f"{args.db}-wal")
    if wal.exists() and wal.stat().st_size:
        parser.error("the database has a write-ahead log; stop the process that uses it first")
    args.workdir.mkdir(parents=True, exist_ok=True)
    wanted = args.only.split(",")
    if unknown := set(wanted) - set(names):
        parser.error(f"unknown probes: {sorted(unknown)}")
    bodies = batch_bodies(CHAT_DOCS[args.scale]) if BATCHES in wanted else []
    results = []
    with args.out.with_suffix(".server.log").open("w") as log:
        for repeat in range(args.repeats):
            for name in wanted:
                for searching in (False, True):
                    result = {"repeat": repeat, **probe(args, name, searching, bodies, log)}
                    results.append(result)
                    print(json.dumps(result), flush=True)
    args.out.write_text(json.dumps(results, indent=1) + "\n")


if __name__ == "__main__":
    main()
