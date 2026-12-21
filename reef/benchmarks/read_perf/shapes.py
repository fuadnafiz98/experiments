"""Latency of selected query shapes, and ingest throughput, against a real Uvicorn server.

Run from a checkout's ``reef/`` directory so that checkout's ``reef`` package is imported:

    python -m benchmarks.read_perf.shapes seed <db>
    python -m benchmarks.read_perf.shapes measure <db> <out.json> --port <port>
    python -m benchmarks.read_perf.shapes ingest <workdir> <out.json> --port <port>
    python -m benchmarks.read_perf.shapes summary <results dir>

``seed`` writes one namespace ``big`` of 50,000 documents (Zipf text over 5,000 terms, five
categories, 500 tags, a 384-dimension f32 vector). ``measure`` starts Uvicorn on ``--port`` over
that database, sends warm-up requests and then sequential timed requests per shape on one
keep-alive connection, and writes client p50/p95 per shape plus a digest of the response body
without its ``performance`` block. ``ingest`` posts 20,000 such documents in batches of 1,000
to an empty database and reports rows per second. Uncompressed responses are requested, so
gzip time is not part of the numbers. ``summary`` prints, from ``shapes/{base,candidate}-N.json``
and ``ingest/{base,candidate}-N.json`` of a results directory, the median over rounds of each
shape's p50 and p95 and of the ingest rate, and whether every round returned the same body.
"""

import argparse
import hashlib
import http.client
import json
import os
import random
import statistics
import subprocess
import sys
import time
from pathlib import Path

ADMIN = "local-shapes-benchmark-admin"
NAMESPACE = "big"
VOCABULARY = [f"t{i}" for i in range(5000)]
WEIGHTS = [1 / (i + 1) for i in range(5000)]
CATEGORIES = ["red", "green", "blue", "black", "white"]
SCHEMA = {
    "text": {"type": "string", "full_text_search": True},
    "vec": {"type": "[384]f32", "ann": True},
}
QUERY_VECTOR = [round(((i * 37) % 200 - 100) / 100, 2) for i in range(384)]
# Shapes named after the r7 read-path report: a = one common term (over the posting budget),
# b = common plus rare term, c = BM25 with a filter, g = ANN, h = ID lookup.
SHAPES = {
    "a_bm25_common": {"rank_by": ["text", "BM25", "t0"], "limit": 10},
    "a_bm25_common_offset": {"rank_by": ["text", "BM25", "t0"], "limit": 10, "offset": 90},
    "a_bm25_common_limit_1000": {"rank_by": ["text", "BM25", "t0"], "limit": 1000},
    "bm25_mid_term": {"rank_by": ["text", "BM25", "t20"], "limit": 10},
    "b_bm25_common_and_rare": {"rank_by": ["text", "BM25", "t0 t3000"], "limit": 10},
    "c_bm25_selective_filter": {
        "rank_by": ["text", "BM25", "t0"],
        "filters": ["tag", "Eq", "tag7"],
        "limit": 10,
    },
    "c_bm25_broad_filter": {
        "rank_by": ["text", "BM25", "t0"],
        "filters": ["cat", "Eq", "red"],
        "limit": 10,
    },
    "g_ann": {"rank_by": ["vec", "ANN", QUERY_VECTOR], "limit": 10},
    "h_id_lookup": {"filters": ["id", "In", [1, 2, 3]], "rank_by": ["id", "asc"], "limit": 10},
}


def documents(start, stop, rng):
    """Documents ``start`` to ``stop - 1`` drawn from ``rng``."""
    return [
        {
            "id": i,
            "text": " ".join(rng.choices(VOCABULARY, WEIGHTS, k=20)),
            "cat": CATEGORIES[i % 5],
            "tag": f"tag{i % 500}",
            "price": rng.randint(0, 100000),
            "vec": [round(rng.uniform(-1, 1), 4) for _ in range(384)],
        }
        for i in range(start, stop)
    ]


def write_body(rows, first):
    """An upsert request; the first one also sets the schema and the distance metric."""
    body = {"upsert_rows": rows, "distance_metric": "cosine_distance"}
    if first:
        body["schema"] = SCHEMA
    return body


def seed(db, count=50000):
    """Write ``count`` documents to namespace ``big`` of a new database through the store."""
    from reef.store import Store

    store = Store(db)
    rng = random.Random(7)
    for start in range(0, count, 2000):
        store.submit(NAMESPACE, write_body(documents(start, min(start + 2000, count), rng), start == 0))


def percentile(values, fraction):
    """Linear-interpolated percentile of ``values``."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    low = int(position)
    high = min(low + 1, len(ordered) - 1)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


class Server:
    """A Uvicorn process serving ``db`` on ``port``, stopped on exit."""

    def __init__(self, db, port, log):
        self.port = port
        env = {key: value for key, value in os.environ.items() if not key.startswith("REEF_")}
        env.update(REEF_DB=str(db), REEF_API_KEY=ADMIN)
        command = [sys.executable, "-m", "uvicorn", "reef.api:create_app", "--factory"]
        command += ["--host", "127.0.0.1", "--port", str(port), "--no-access-log"]
        self.process = subprocess.Popen(command, env=env, stderr=log)

    def __enter__(self):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            try:
                status, headers, _ = self.request("GET", "/healthz")
                if status == 200 and headers.get("x-reef-startup") == "done":
                    return self
            except OSError:
                pass
            time.sleep(0.1)
        raise RuntimeError("server did not become ready")

    def __exit__(self, *exc):
        self.process.terminate()
        self.process.wait(timeout=60)

    def request(self, method, path, body=None, connection=None):
        """(status, headers, text) of one request, on ``connection`` when given."""
        own = connection is None
        connection = connection or http.client.HTTPConnection("127.0.0.1", self.port, timeout=600)
        headers = {"Authorization": f"Bearer {ADMIN}", "Accept-Encoding": "identity"}
        payload = None
        if body is not None:
            payload = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        # http.client sends headers and body in one send(), avoiding a Nagle/delayed-ACK stall.
        connection.request(method, path, body=payload, headers=headers)
        response = connection.getresponse()
        text = response.read().decode()
        if own:
            connection.close()
        return response.status, dict(response.getheaders()), text


def digest(text):
    """Hash of a response body without its ``performance`` block (wall-clock timers)."""
    body = json.loads(text)
    if isinstance(body, dict):
        body.pop("performance", None)
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()[:16]


def measure(server, requests, warmup, only):
    """Client latency summary per shape."""
    result = {}
    path = f"/v2/namespaces/{NAMESPACE}/query"
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=600)
    for name, body in SHAPES.items():
        if only and name not in only:
            continue
        for _ in range(warmup):
            status, _, text = server.request("POST", path, body, connection)
            if status != 200:
                raise RuntimeError(f"{name}: {status} {text[:300]}")
        latencies = []
        for _ in range(requests):
            started = time.perf_counter()
            status, _, text = server.request("POST", path, body, connection)
            latencies.append((time.perf_counter() - started) * 1000)
            if status != 200:
                raise RuntimeError(f"{name}: {status} {text[:300]}")
        result[name] = {
            "p50": round(percentile(latencies, 0.5), 2),
            "p95": round(percentile(latencies, 0.95), 2),
            "mean": round(statistics.mean(latencies), 2),
            "n": len(latencies),
            "digest": digest(text),
        }
        print(name, result[name], flush=True)
    connection.close()
    return result


def ingest(server, count, batch):
    """Rows per second for ``count`` documents posted in batches of ``batch``."""
    rng = random.Random(11)
    bodies = [
        write_body(documents(start, min(start + batch, count), rng), start == 0)
        for start in range(0, count, batch)
    ]
    path = f"/v2/namespaces/{NAMESPACE}"
    connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=600)
    started = time.perf_counter()
    for body in bodies:
        status, _, text = server.request("POST", path, body, connection)
        if status != 200:
            raise RuntimeError(f"ingest: {status} {text[:300]}")
    elapsed = time.perf_counter() - started
    connection.close()
    return {
        "docs": count,
        "batch": batch,
        "seconds": round(elapsed, 3),
        "rows_per_second": round(count / elapsed, 1),
    }


def _rounds(directory, revision):
    """The JSON outputs of one revision, in round order."""
    return [json.loads(path.read_text()) for path in sorted(directory.glob(f"{revision}-*.json"))]


def summary(results):
    """Lines comparing base and candidate medians over rounds."""
    base, candidate = _rounds(results / "shapes", "base"), _rounds(results / "shapes", "candidate")
    lines = ["shape | base p50 | cand p50 | base p95 | cand p95 | same body"]
    for name in base[0]:
        cells = []
        for stat in ("p50", "p95"):
            for runs in (base, candidate):
                cells.append(f"{statistics.median(run[name][stat] for run in runs):.1f}")
        digests = {run[name]["digest"] for run in base + candidate}
        lines.append(" | ".join([name, cells[0], cells[1], cells[2], cells[3], str(len(digests) == 1)]))
    for revision in ("base", "candidate"):
        rates = [run["rows_per_second"] for run in _rounds(results / "ingest", revision)]
        lines.append(f"ingest {revision}: median {statistics.median(rates):.1f} rows/s of {rates}")
    return lines


def main():
    """Command-line entry point."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["seed", "measure", "ingest", "summary"])
    parser.add_argument(
        "path",
        type=Path,
        help="database (seed, measure), empty work directory (ingest) or results directory (summary)",
    )
    parser.add_argument("out", type=Path, nargs="?")
    parser.add_argument("--port", type=int, default=19580)
    parser.add_argument("--requests", type=int, default=30)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--docs", type=int, default=20000)
    parser.add_argument("--only", default="", help="comma-separated shape names")
    args = parser.parse_args()
    if args.command == "seed":
        seed(args.path)
        return
    if args.command == "summary":
        print("\n".join(summary(args.path)))
        return
    if args.out is None:
        parser.error("out is required")
    log_path = args.out.with_suffix(".server.log")
    with log_path.open("w") as log:
        if args.command == "measure":
            with Server(args.path, args.port, log) as server:
                only = set(filter(None, args.only.split(",")))
                result = measure(server, args.requests, args.warmup, only)
        else:
            args.path.mkdir(parents=True, exist_ok=True)
            with Server(args.path / "ingest.db", args.port, log) as server:
                result = ingest(server, args.docs, 1000)
            print(result, flush=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")


if __name__ == "__main__":
    main()
