"""Recall and latency of vector searches on a column that is too large for the exact scan.

    python -m benchmarks.vector_recall build recall.db --docs 200000 --dims 128
    python -m benchmarks.vector_recall measure recall.db result.json --queries 200

The vectors imitate embeddings: topics of very unequal size that overlap, with most of the variance in
the first few directions. The attribute `bucket` is independent of the vector. `region` groups
topics, and the `far` cases ask for a region that the query vector does not belong to. The searches
run in this process, one at a time, and the truth is a brute-force ranking in NumPy.
"""

import argparse
import gc
import json
import math
import time
from pathlib import Path

import numpy as np

from benchmarks.read_perf.shapes import percentile
from reef import ivf
from reef.models import search
from reef.source import IndexedSource
from reef.store import Store
from reef.worker import MAINTAIN, Worker

NAMESPACE = "vectors"
BUCKETS = 1000
REGIONS = 10
BATCH = 2000
MAINTENANCE_SECONDS = 900
SCHEMA = {"id": "uint", "bucket": "uint", "region": "uint"}
CASES = {
    "unfiltered": None,
    "bucket_30_percent": ["bucket", "Lt", 300],
    "bucket_10_percent": ["bucket", "Lt", 100],
    "bucket_1_percent": ["bucket", "Lt", 10],
    "far_10_percent": "region",
    "far_30_percent": "regions",
}


class Embeddings:
    """Seeded vectors, their topics and queries from the same distribution."""

    def __init__(self, docs, dims, seed=0):
        rng = np.random.default_rng(seed)
        spread = (1 + np.arange(dims)) ** -0.5
        topics = max(REGIONS, round(math.sqrt(docs)))
        weights = 1 / np.arange(1, topics + 1) ** 0.7
        weights /= weights.sum()
        centres = rng.standard_normal((topics, dims)) * spread

        def draw(count):
            topic = rng.choice(topics, count, p=weights)
            vectors = centres[topic] + 0.7 * rng.standard_normal((count, dims)) * spread
            return topic, vectors.astype(np.float32)

        self.topic, self.vectors = draw(docs)
        self.bucket = rng.integers(0, BUCKETS, docs)
        self.region = self.topic % REGIONS
        self.query_topic, self.queries = draw(1000)

    def rows(self, start, stop):
        """The documents `start` to `stop - 1`."""
        columns = zip(
            range(start, stop),
            self.bucket[start:stop].tolist(),
            self.region[start:stop].tolist(),
            self.vectors[start:stop].tolist(),
        )
        return [{"id": i, "bucket": b, "region": r, "vector": v} for i, b, r, v in columns]

    def case(self, name, query):
        """(filter, mask of the matching documents) of a case for one query."""
        expr = CASES[name]
        if expr is None:
            return None, np.ones(len(self.vectors), dtype=bool)
        if isinstance(expr, list):
            return expr, self.bucket < expr[2]
        home = int(self.query_topic[query]) % REGIONS
        wanted = [(home + step) % REGIONS for step in ((5,) if expr == "region" else (3, 5, 7))]
        return ["region", "In", wanted], np.isin(self.region, wanted)


def build(path, docs, dims, seed):
    """Write the corpus to a new database and train its vector index."""
    data = Embeddings(docs, dims, seed)
    schema = SCHEMA | {"vector": {"type": f"[{dims}]f32", "ann": True}}
    store = Store(path)
    worker = Worker(store, {MAINTAIN: lambda name, stop: ivf.run_maintenance(store, name, stop)})
    worker.start()
    started = time.perf_counter()
    for start in range(0, docs, BATCH):
        rows = data.rows(start, min(start + BATCH, docs))
        store.submit(
            NAMESPACE, {"upsert_rows": rows, "schema": schema, "distance_metric": "cosine_distance"}
        )
    if not worker.wait_idle(MAINTENANCE_SECONDS):
        raise TimeoutError("the vector index is still being trained")
    worker.stop(10)
    print(f"built in {time.perf_counter() - started:.0f} s")


def memory_peak():
    """Peak resident memory of this process in MB since the last reset."""
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmHWM"):
            return int(line.split()[1]) / 1024


def measure(path, docs, dims, seed, queries, cases, limit=10, operator="ANN"):
    """Recall, latency and work of each case, as {case: numbers}."""
    data = Embeddings(docs, dims, seed)
    unit = data.vectors / np.linalg.norm(data.vectors, axis=1, keepdims=True)
    store = Store(path)
    results = {}
    with store.transaction() as db:
        info = store.info(db, NAMESPACE)

        def run(vector, expr):
            source = IndexedSource(store, db, info)
            body = {"rank_by": ["vector", operator, vector], "limit": limit}
            if expr is not None:
                body["filters"] = expr
            rows = search(source, body, info["schema"], info["metric"])[0]["rows"]
            return [row["id"] for row in rows], source.vectors, source.plans[-1].path

        for name in cases:
            hits, times, loaded, plans = [], [], [], set()
            for query in range(5):
                run(data.queries[-1 - query].tolist(), data.case(name, 999 - query)[0])
            gc.collect()
            Path("/proc/self/clear_refs").write_text("5")
            before = memory_peak()
            for query in range(queries):
                vector = data.queries[query]
                expr, matching = data.case(name, query)
                scores = np.where(matching, unit @ vector, -np.inf)
                truth = set(np.argpartition(-scores, limit)[:limit].tolist())
                body = vector.tolist()
                started = time.perf_counter()
                found, vectors, plan = run(body, expr)
                times.append((time.perf_counter() - started) * 1000)
                hits.append(len(truth & set(found)) / limit)
                loaded.append(vectors)
                plans.add(plan)
            results[name] = {
                "recall": round(float(np.mean(hits)), 4),
                "queries_below_0.9": round(float(np.mean(np.array(hits) < 0.9)), 3),
                "p50_ms": round(percentile(times, 0.5), 1),
                "p99_ms": round(percentile(times, 0.99), 1),
                "vectors_compared": round(float(np.mean(loaded))),
                "memory_growth_mb": round(memory_peak() - before, 1),
                "plans": sorted(plans),
            }
            print(name, json.dumps(results[name]), flush=True)
    return results


def main():
    """Build a database or measure one."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("action", choices=("build", "measure"))
    parser.add_argument("database")
    parser.add_argument("out", nargs="?")
    parser.add_argument("--docs", type=int, default=200_000)
    parser.add_argument("--dims", type=int, default=128)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--queries", type=int, default=200)
    parser.add_argument("--cases", default=",".join(CASES))
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--operator", choices=("ANN", "kNN"), default="ANN")
    options = parser.parse_args()
    corpus = options.database, options.docs, options.dims, options.seed
    if options.action == "build":
        build(*corpus)
        return
    cases = options.cases.split(",")
    results = measure(*corpus, options.queries, cases, options.limit, options.operator)
    if options.out:
        report = {"docs": options.docs, "dims": options.dims, "seed": options.seed}
        report |= {"limit": options.limit, "operator": options.operator, "cases": results}
        Path(options.out).write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
