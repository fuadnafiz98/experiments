"""Throughput, latency, refusals and memory of one server under several REEF_MAX_CONCURRENT_QUERIES.

    python -m benchmarks.concurrency_limit seed limits.db --docs 50000
    python -m benchmarks.concurrency_limit sweep limits.db result.json --limits 8,12,16,24

Closed-loop clients send a mix of vector, text and filter queries to a Uvicorn process over
keep-alive connections. They share two equal namespaces, because one namespace never has more than 16
slots. A client pauses PAUSE_AFTER_BUSY_SECONDS after a refusal. Every cell has a new server, whose
vector columns are loaded before the clock starts, and the limits run in turn in every round.
"""

import argparse
import http.client
import json
import random
import statistics
import threading
import time
from pathlib import Path

from benchmarks.read_perf.shapes import Server, documents, percentile, write_body
from benchmarks.read_perf.sweep import PAUSE_AFTER_BUSY_SECONDS, cpu_seconds

NAMESPACES = ("first", "second")
DIMENSIONS = 384
BATCH = 2000


def seed(path, docs):
    """Write `docs` documents to each namespace of a new database."""
    from reef.store import Store

    store = Store(path)
    for number, name in enumerate(NAMESPACES):
        rng = random.Random(number)
        for start in range(0, docs, BATCH):
            rows = documents(start, min(start + BATCH, docs), rng)
            store.submit(name, write_body(rows, start == 0))


def requests(rng, count):
    """[(kind, path, body)] of a random mix: 40 % vector, 30 % text and 30 % filter queries."""
    found = []
    for _ in range(count):
        kind = rng.choices(["vector", "text", "filter"], [4, 3, 3])[0]
        if kind == "vector":
            vector = [round(rng.uniform(-1, 1), 4) for _ in range(DIMENSIONS)]
            body = {"rank_by": ["vec", "ANN", vector], "limit": 10}
            if rng.random() < 0.5:
                body["filters"] = ["price", "Lt", rng.randrange(10_000, 100_000)]
        elif kind == "text":
            words = f"t{rng.randrange(20)} t{rng.randrange(500)}"
            body = {"rank_by": ["text", "BM25", words], "limit": 10}
        else:
            low = rng.randrange(90_000)
            both = [["price", "Gte", low], ["cat", "Eq", rng.choice(["red", "blue"])]]
            body = {"filters": ["And", both], "rank_by": ["price", "asc"], "limit": 20}
        path = f"/v2/namespaces/{rng.choice(NAMESPACES)}/query"
        found.append((kind, path, json.dumps(body).encode()))
    return found


def client(server, mix, first, stop_at, answers):
    """Send requests of the mix in turn until `stop_at`; append (kind, status, milliseconds)."""
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=600)
    place = first
    while time.perf_counter() < stop_at:
        kind, path, body = mix[place % len(mix)]
        place += 1
        started = time.perf_counter()
        connection.request("POST", path, body=body, headers=server.headers())
        response = connection.getresponse()
        response.read()
        answers.append((kind, response.status, 1000 * (time.perf_counter() - started)))
        if response.status == 429:
            time.sleep(PAUSE_AFTER_BUSY_SECONDS)
    connection.close()


def memory_peak(pid):
    """Peak resident memory of a process in MB."""
    lines = Path(f"/proc/{pid}/status").read_text().splitlines()
    return next(int(line.split()[1]) / 1024 for line in lines if line.startswith("VmHWM"))


def cell(database, port, log, limit, clients, seconds, mix):
    """The numbers of one limit under one load."""
    settings = {"REEF_MAX_CONCURRENT_QUERIES": str(limit)}
    with Server(database, port, log, settings=settings) as server:
        warm = {"rank_by": ["vec", "ANN", [1.0] * DIMENSIONS], "limit": 1}
        for name in NAMESPACES:
            for _ in range(2):
                server.request("POST", f"/v2/namespaces/{name}/query", warm)
        pid, answers = server.process.pid, []
        cpu, started = cpu_seconds(pid), time.perf_counter()
        threads = [
            threading.Thread(target=client, args=(server, mix, 97 * i, started + seconds, answers))
            for i in range(clients)
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        elapsed = time.perf_counter() - started
        good = [spent for _, status, spent in answers if status == 200]
        statuses = [status for _, status, _ in answers]
        return {
            "answers_per_second": len(good) / elapsed,
            "p50_ms": percentile(good, 0.5),
            "p99_ms": percentile(good, 0.99),
            "vector_p50_ms": percentile([t for k, s, t in answers if k == "vector" and s == 200], 0.5),
            "refused_percent": 100 * statuses.count(429) / len(statuses),
            "other_errors": sum(status not in (200, 429) for status in statuses),
            "cores_used": (cpu_seconds(pid) - cpu) / elapsed,
            "memory_peak_mb": memory_peak(pid),
        }


def main():
    """Seed a database or run the sweep."""

    def numbers(text):
        return [int(part) for part in text.split(",")]

    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=("seed", "sweep"))
    parser.add_argument("database", type=Path)
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--docs", type=int, default=50_000)
    parser.add_argument("--limits", type=numbers, default=[8, 12, 16, 24])
    parser.add_argument("--clients", type=numbers, default=[4, 16, 32])
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--seconds", type=float, default=8)
    parser.add_argument("--port", type=int, default=19583)
    options = parser.parse_args()
    if options.action == "seed":
        seed(options.database, options.docs)
        return
    mix = requests(random.Random(5), 3000)
    cells = {}
    with options.out.with_suffix(".log").open("w") as log:
        for number in range(options.rounds):
            limits = options.limits[::-1] if number % 2 else options.limits
            for clients in options.clients:
                for limit in limits:
                    found = cell(
                        options.database, options.port, log, limit, clients, options.seconds, mix
                    )
                    cells.setdefault((clients, limit), []).append(found)
                    shown = {name: round(value, 1) for name, value in found.items()}
                    print(clients, limit, json.dumps(shown), flush=True)
    result = [
        {"clients": clients, "limit": limit}
        | {name: round(statistics.median(one[name] for one in found), 1) for name in found[0]}
        | {"rounds": len(found)}
        for (clients, limit), found in sorted(cells.items())
    ]
    options.out.write_text(json.dumps(result, indent=1) + "\n")


if __name__ == "__main__":
    main()
