"""Scale test for Ask the experts: many small minds plus one large index, on LanceDB.

Recreates the shape from Delphi's turbopuffer case study at a size one machine can
hold: thousands of person tables whose sizes follow a long tail (most hold under ten
documents, a few hold thousands) next to one large, always-warm company-wide index.

It measures what the case study is about:
  * storage cost of a mostly idle table (what each extra person costs at rest),
  * cold search: open a table nobody has touched and run its first hybrid query,
  * warm search: the same table again,
  * the large index under repeated hybrid queries,
  * fan-out: eight minds searched in parallel.

Vectors are random and text is drawn from a small vocabulary, so this measures storage
and speed, not answer quality. No model is needed.

    uv run python devtools/mind_scale_test.py --minds 10000 --meta-rows 200000 --out .brain/minds-scale.json
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import lancedb
import numpy as np
import pyarrow as pa
from lancedb.index import FTS
from lancedb.rerankers import RRFReranker

VOCAB = (
    "alloy aluminium scandium porosity hydrogen degassing fatigue casting rolling plate batch furnace argon "
    "coating zirconia yttria gadolinium bond thermal cycling erosion supplier contract penalty audit quality "
    "nonconformance customer quarantine shipment order forecast budget margin patent filing licence export "
    "safety incident powder extraction shift log specification heat treatment tensile hardness grain"
).split()
# Share of minds and the document range for each size band. Long tail, like the case study.
BANDS = [(0.75, 1, 10), (0.20, 11, 100), (0.045, 101, 1000), (0.005, 1001, 5000)]


def schema(dims: int) -> pa.Schema:
    return pa.schema([
        pa.field("text", pa.string()),
        pa.field("vector", pa.list_(pa.float32(), dims)),
        pa.field("mind", pa.string()),
        pa.field("dataset", pa.string()),
    ])


def rows(rng: np.random.Generator, n: int, dims: int, mind: str) -> pa.Table:
    vec = rng.standard_normal((n, dims)).astype(np.float32)
    vec /= np.linalg.norm(vec, axis=1, keepdims=True)
    words = rng.integers(0, len(VOCAB), size=(n, 24))
    text = [" ".join(VOCAB[w] for w in row) for row in words]
    datasets = rng.choice(["research", "quality", "manufacturing", "sales", "finance"], size=n)
    return pa.table({
        "text": text,
        "vector": pa.FixedSizeListArray.from_arrays(pa.array(vec.reshape(-1)), dims),
        "mind": [mind] * n,
        "dataset": datasets.tolist(),
    })


def size_of(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def pct(values: list[float], q: float) -> float:
    values = sorted(values)
    return round(values[min(len(values) - 1, int(q * len(values)))], 2)


def summary(values: list[float]) -> dict:
    return {"p50": pct(values, 0.5), "p95": pct(values, 0.95), "p99": pct(values, 0.99), "n": len(values)}


def query(table, rng, dims, readable=None, limit=5):
    v = rng.standard_normal(dims).astype(np.float32)
    v /= np.linalg.norm(v)
    text = " ".join(random.sample(VOCAB, 3))
    q = table.search(query_type="hybrid").vector(v.tolist()).text(text)
    if readable:
        q = q.where("dataset IN (" + ", ".join(f"'{d}'" for d in readable) + ")", prefilter=True)
    return q.rerank(RRFReranker()).limit(limit).to_list()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minds", type=int, default=10_000)
    ap.add_argument("--meta-rows", type=int, default=200_000)
    ap.add_argument("--dims", type=int, default=256)
    ap.add_argument("--dir", default="/tmp/minds-scale")
    ap.add_argument("--out", default="")
    ap.add_argument("--samples", type=int, default=200)
    args = ap.parse_args()

    rng = np.random.default_rng(7)
    random.seed(7)
    root = Path(args.dir)
    if root.exists():
        shutil.rmtree(root)
    db = lancedb.connect(str(root))

    # Sizes: a long tail.
    sizes: list[int] = []
    for share, lo, hi in BANDS:
        count = round(share * args.minds)
        sizes += [int(x) for x in np.exp(rng.uniform(np.log(lo), np.log(hi + 1), count)).clip(lo, hi)]
    sizes = sizes[: args.minds] + [1] * max(0, args.minds - len(sizes))
    random.shuffle(sizes)

    print(f"Creating {len(sizes)} minds, {sum(sizes):,} documents…", flush=True)
    t0 = time.perf_counter()
    create_ms = []
    for i, n in enumerate(sizes):
        t = time.perf_counter()
        table = db.create_table(f"mind__{i:06d}", data=rows(rng, n, args.dims, f"m{i}"), schema=schema(args.dims))
        table.create_index("text", config=FTS())
        create_ms.append((time.perf_counter() - t) * 1000)
        if (i + 1) % 1000 == 0:
            print(f"  {i + 1} minds, {time.perf_counter() - t0:.0f}s", flush=True)
    build_s = time.perf_counter() - t0

    print(f"Creating the large index, {args.meta_rows:,} rows…", flush=True)
    t = time.perf_counter()
    meta = db.create_table("meta__content", schema=schema(args.dims))
    for start in range(0, args.meta_rows, 50_000):
        meta.add(rows(rng, min(50_000, args.meta_rows - start), args.dims, "meta"))
    meta.create_index(metric="cosine", vector_column_name="vector", index_type="IVF_PQ",
                      num_partitions=max(16, int(args.meta_rows ** 0.5) // 2), num_sub_vectors=args.dims // 8)
    meta.create_index("text", config=FTS())
    meta_build_s = time.perf_counter() - t

    # Storage.
    mind_bytes = [size_of(root / f"mind__{i:06d}.lance") for i in range(len(sizes))]
    small = [b for b, n in zip(mind_bytes, sizes) if n <= 10]

    # Large index, kept warm: repeated hybrid queries on one handle.
    meta = db.open_table("meta__content")
    for _ in range(10):
        query(meta, rng, args.dims, ["research", "quality"])
    meta_ms = []
    for _ in range(args.samples):
        t = time.perf_counter()
        query(meta, rng, args.dims, ["research", "quality"], limit=24)
        meta_ms.append((time.perf_counter() - t) * 1000)

    # Cold then warm on minds nobody has touched since they were written. A new
    # connection per sample so no handle or metadata is reused.
    picks = random.sample(range(len(sizes)), min(args.samples, len(sizes)))
    cold_ms, warm_ms = [], []
    for i in picks:
        fresh = lancedb.connect(str(root))
        t = time.perf_counter()
        table = fresh.open_table(f"mind__{i:06d}")
        query(table, rng, args.dims, ["research", "quality", "sales"])
        cold_ms.append((time.perf_counter() - t) * 1000)
        t = time.perf_counter()
        query(table, rng, args.dims, ["research", "quality", "sales"])
        warm_ms.append((time.perf_counter() - t) * 1000)

    # Fan-out: eight cold minds in parallel, like stage two of a question.
    fan_ms = []
    with ThreadPoolExecutor(8) as pool:
        for _ in range(40):
            fresh = lancedb.connect(str(root))
            chosen = random.sample(range(len(sizes)), 8)

            def one(i):
                return query(fresh.open_table(f"mind__{i:06d}"), rng, args.dims, ["research", "quality"])

            t = time.perf_counter()
            list(pool.map(one, chosen))
            fan_ms.append((time.perf_counter() - t) * 1000)

    hist = []
    for lo, hi in [(1, 10), (11, 100), (101, 1000), (1001, 10_000)]:
        hist.append({"range": f"{lo:,}–{hi:,}", "count": sum(1 for n in sizes if lo <= n <= hi)})

    report = {
        "ran_at": time.strftime("%Y-%m-%d %H:%M"),
        "machine": "cloud container, local disk",
        "lancedb": lancedb.__version__,
        "dims": args.dims,
        "minds": len(sizes),
        "documents": sum(sizes),
        "median_documents": int(statistics.median(sizes)),
        "largest_mind": max(sizes),
        "histogram": hist,
        "meta_rows": args.meta_rows,
        "build_seconds": round(build_s, 1),
        "create_ms": summary(create_ms),
        "meta_build_seconds": round(meta_build_s, 1),
        "bytes_total": size_of(root),
        "bytes_small_mind_median": int(statistics.median(small)) if small else 0,
        "bytes_meta": size_of(root / "meta__content.lance"),
        "meta_hybrid_ms": summary(meta_ms),
        "mind_cold_ms": summary(cold_ms),
        "mind_warm_ms": summary(warm_ms),
        "fanout8_ms": summary(fan_ms),
        "note": "Random vectors and text from a small vocabulary: this measures storage and speed, not answer quality.",
    }
    print(json.dumps(report, indent=1))
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=1))
    sys.exit(0)


if __name__ == "__main__":
    main()
