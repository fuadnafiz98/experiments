"""Throughput of overlapping requests against one Reef process, and the cost of abandoned ones.

Run from a checkout's ``reef/`` directory over a database seeded with
``python -m benchmarks.read_perf.shapes seed <db> --corpus chat``:

    python -m benchmarks.read_perf.sweep <db> <out.json> --port <port>
    python -m benchmarks.read_perf.sweep <db> <out.json> --port <port> --abandon 5

The sweep starts one server per value of ``--limits`` (``REEF_MAX_CONCURRENT_QUERIES``) and runs
each shape with each number of closed-loop clients: a client sends its next request when the last
one was answered, for ``--seconds``. Requests under way at the end are waited for, so a rate is
answers divided by the time until the last answer. A client pauses 0.1 s after a 429.

``--abandon n`` times one-word BM25 alone, then ``--repeats`` times starts n counts of a word,
closes their connections after 50 ms and times one-word BM25 again.

``--switch-interval`` sets the server's ``sys.setswitchinterval`` in seconds.

Context switches are the sum over the threads of the server process: ``/proc/<pid>/status`` counts
its main thread only. Threads are sampled every 0.1 s, so the last switches of a thread that ends
in between are missed.
"""

import argparse
import http.client
import json
import os
import statistics
import sys
import threading
import time
from pathlib import Path

from benchmarks.read_perf.shapes import CHAT_SHAPES, Server, chat_path, percentile

SHAPES = ["newest_in34", "bm25_word", "bm25_sentence_in34", "group_person_in34", "ann_10"]
ABANDONED = "word_count_in34"
TIMED = "bm25_word"
CLOSED_AFTER_SECONDS = 0.05
PAUSE_AFTER_BUSY_SECONDS = 0.1
SAMPLE_SECONDS = 0.1
SWITCH_INTERVAL = "BENCHMARK_SWITCH_INTERVAL"
SWITCHES = {"voluntary_ctxt_switches": "voluntary", "nonvoluntary_ctxt_switches": "involuntary"}


def create_app():
    """The Reef application with the interpreter switch interval of the environment."""
    from reef import api

    sys.setswitchinterval(float(os.environ[SWITCH_INTERVAL]))
    return api.create_app()


def cpu_seconds(pid):
    """User and system time of a process, ended threads included."""
    fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


def thread_switches(pid):
    """{thread: (voluntary, involuntary)} context switches so far."""
    found = {}
    for task in Path(f"/proc/{pid}/task").iterdir():
        try:
            lines = (task / "status").read_text().splitlines()
        except (FileNotFoundError, ProcessLookupError):
            continue
        counts = dict(line.split(":\t") for line in lines if "ctxt_switches" in line)
        found[task.name] = tuple(int(counts[name]) for name in SWITCHES)
    return found


class Usage:
    """CPU seconds and context switches of a process while the block runs."""

    def __init__(self, pid):
        self.pid = pid
        self._done = threading.Event()

    def __enter__(self):
        self._first = thread_switches(self.pid)
        self._last = dict(self._first)
        self._cpu = cpu_seconds(self.pid)
        self._sampler = threading.Thread(target=self._sample)
        self._sampler.start()
        return self

    def _sample(self):
        while not self._done.wait(SAMPLE_SECONDS):
            self._last.update(thread_switches(self.pid))

    def __exit__(self, *exc):
        self._done.set()
        self._sampler.join()
        self._last.update(thread_switches(self.pid))
        self.cpu = cpu_seconds(self.pid) - self._cpu
        self.switches = {
            name: sum(now[i] - self._first.get(tid, (0, 0))[i] for tid, now in self._last.items())
            for i, name in enumerate(SWITCHES.values())
        }


def settle(pid, timeout=60):
    """Wait until the server is idle, so one measurement does not run into the next."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        before = cpu_seconds(pid)
        time.sleep(0.3)
        if cpu_seconds(pid) - before <= 0.02:
            return
    raise RuntimeError("the server did not become idle")


def client(server, shape, stop_at, answers):
    """Send one shape until ``stop_at``; append (status, seconds) of each answer."""
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=600)
    while time.perf_counter() < stop_at:
        started = time.perf_counter()
        status, _, _ = server.request("POST", chat_path(shape), CHAT_SHAPES[shape], connection)
        answers.append((status, time.perf_counter() - started))
        if status == 429:
            time.sleep(PAUSE_AFTER_BUSY_SECONDS)
    connection.close()


def overlap(server, shape, clients, seconds):
    """One cell of the sweep: ``clients`` closed-loop clients sending ``shape``."""
    pid = server.process.pid
    settle(pid)
    answers = []
    with Usage(pid) as usage:
        started = time.perf_counter()
        threads = [
            threading.Thread(target=client, args=(server, shape, started + seconds, answers))
            for _ in range(clients)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        elapsed = time.perf_counter() - started
    good = [1000 * seconds for status, seconds in answers if status == 200]
    statuses = [status for status, _ in answers]
    return {
        "shape": shape,
        "clients": clients,
        "answers": len(good),
        "answers_per_second": round(len(good) / elapsed, 3),
        "p50_ms": round(percentile(good, 0.5), 2) if good else None,
        "p99_ms": round(percentile(good, 0.99), 2) if good else None,
        "busy_429": statuses.count(429),
        "other_errors": len(answers) - len(good) - statuses.count(429),
        "seconds": round(elapsed, 2),
        "cpu_seconds": round(usage.cpu, 2),
        "voluntary_switches": usage.switches["voluntary"],
        "involuntary_switches": usage.switches["involuntary"],
        "voluntary_switches_per_40_answers": (
            round(40 * usage.switches["voluntary"] / len(good)) if good else None
        ),
    }


def sweep(start, shapes, clients, limits, seconds):
    """Every cell for every limit; ``start(settings)`` makes a server."""
    cells = []
    for limit in limits:
        settings = {} if limit is None else {"REEF_MAX_CONCURRENT_QUERIES": str(limit)}
        with start(settings) as server:
            for shape in shapes:
                server.request("POST", chat_path(shape), CHAT_SHAPES[shape])
                for count in clients:
                    cell = {"max_concurrent_queries": limit, **overlap(server, shape, count, seconds)}
                    cells.append(cell)
                    print(json.dumps(cell), flush=True)
    return cells


def leave(server, shape):
    """Send one request and return its connection without reading the answer."""
    body = json.dumps(CHAT_SHAPES[shape]).encode()
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=600)
    connection.request("POST", chat_path(shape), body=body, headers=server.headers())
    return connection


def abandon(server, count, repeats):
    """Latency of one-word BM25 alone and right after ``count`` requests whose clients left."""

    def timed():
        started = time.perf_counter()
        status, _, _ = server.request("POST", chat_path(TIMED), CHAT_SHAPES[TIMED])
        return {"status": status, "ms": round(1000 * (time.perf_counter() - started), 2)}

    pid = server.process.pid
    timed()
    alone = [timed() for _ in range(max(5, repeats))]
    after = []
    for _ in range(repeats):
        settle(pid, 600)
        connections = [leave(server, ABANDONED) for _ in range(count)]
        time.sleep(CLOSED_AFTER_SECONDS)
        for connection in connections:
            connection.close()
        first = timed()
        started = time.perf_counter()
        settle(pid, 600)
        after.append({**first, "busy_seconds_after": round(time.perf_counter() - started, 2)})
    result = {
        "abandoned": count,
        "alone": alone,
        "after": after,
        "alone_p50_ms": statistics.median(item["ms"] for item in alone),
        "after_p50_ms": statistics.median(item["ms"] for item in after),
    }
    print(json.dumps(result), flush=True)
    return result


def numbers(text):
    """Integers from a comma-separated list; ``default`` leaves the setting unset."""
    return [None if part == "default" else int(part) for part in text.split(",")]


def main():
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("db", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--port", type=int, default=19581)
    parser.add_argument("--shapes", default=",".join(SHAPES), help="comma-separated chat shape names")
    parser.add_argument("--clients", type=numbers, default=[1, 2, 4, 8])
    parser.add_argument("--limits", type=numbers, default=[1, 2, 4, 8])
    parser.add_argument("--seconds", type=float, default=5)
    parser.add_argument("--abandon", type=int, help="measure this many abandoned requests instead")
    parser.add_argument("--repeats", type=int, default=5, help="with --abandon")
    parser.add_argument(
        "--switch-interval", type=float, help="seconds; the interpreter default is 0.005"
    )
    args = parser.parse_args()
    with args.out.with_suffix(".server.log").open("w") as log:

        def start(settings):
            if args.switch_interval is None:
                return Server(args.db, args.port, log, settings=settings)
            settings = {**settings, SWITCH_INTERVAL: str(args.switch_interval)}
            app = "benchmarks.read_perf.sweep:create_app"
            return Server(args.db, args.port, log, settings=settings, app=app)

        if args.abandon is not None:
            with start({}) as server:
                result = abandon(server, args.abandon, args.repeats)
        else:
            result = sweep(start, args.shapes.split(","), args.clients, args.limits, args.seconds)
    args.out.write_text(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    main()
