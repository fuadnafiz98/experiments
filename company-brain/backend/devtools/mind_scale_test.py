"""Scale test for Ask the experts: many small personal indexes plus one large company-wide index.

Recreates the shape from Delphi's turbopuffer case study at a size one machine can hold:
thousands of person tables whose sizes follow a long tail (most hold under ten
documents, a few hold thousands) next to one large, always-loaded company-wide index.

It uses the app's own table schema and search code (app.minds.hybrid: a vector search
and a keyword search through LanceDB's async API, fused by rank), and measures:

  * storage of a small table: what each extra person costs at rest,
  * first search: open a table on a new connection and run its first query,
  * next search: the same table again,
  * the large index under repeated searches with a department filter,
  * fan-out: eight personal indexes searched at once, as stage two of a question does.

With --drop-caches (needs root on Linux) the operating system's file cache is emptied
before every first search, so those numbers include reading from the disk itself.
Without it the files may still be in memory from being written, and "first search"
measures opening the table, not the disk.

Vectors are random and the text comes from a small vocabulary, so this measures storage
and speed, not answer quality. No model is needed.

    uv run python devtools/mind_scale_test.py --minds 10000 --drop-caches --out ../docs/minds-scale.json
"""

from __future__ import annotations

import argparse
import asyncio
import json
import random
import shutil
import statistics
import sys
import time
from pathlib import Path

import lancedb
import numpy as np
import pyarrow as pa
from lancedb.index import FTS, IvfPq

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.minds import _schema, hybrid  # noqa: E402

VOCAB = (
    "alloy aluminium scandium porosity hydrogen degassing fatigue casting rolling plate batch furnace argon "
    "coating zirconia yttria gadolinium bond thermal cycling erosion supplier contract penalty audit quality "
    "nonconformance customer quarantine shipment order forecast budget margin patent filing licence export "
    "safety incident powder extraction shift log specification heat treatment tensile hardness grain"
).split()
DATASETS = ["research", "quality", "manufacturing", "sales", "finance"]
# Share of people and the document range for each size band. A long tail, like the case study.
BANDS = [(0.75, 1, 10), (0.20, 11, 100), (0.045, 101, 1000), (0.005, 1001, 5000)]


def rows(rng: np.random.Generator, n: int, dims: int, mind: str) -> pa.Table:
    vec = rng.standard_normal((n, dims)).astype(np.float32)
    vec /= np.linalg.norm(vec, axis=1, keepdims=True)
    words = rng.integers(0, len(VOCAB), size=(n, 60))
    return pa.Table.from_pydict({
        "text": [" ".join(VOCAB[w] for w in row) for row in words],
        "vector": pa.FixedSizeListArray.from_arrays(pa.array(vec.reshape(-1)), dims),
        "mind": [mind] * n,
        "dataset": rng.choice(DATASETS, size=n).tolist(),
        "doc": [f"doc-{mind}-{i}" for i in range(n)],
        "title": ["Section"] * n,
        "kind": ["document"] * n,
    }, schema=_schema(dims))


def size_of(path: Path) -> int:
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def summary(values: list[float]) -> dict:
    values = sorted(values)
    at = lambda q: round(values[min(len(values) - 1, int(q * len(values)))], 2)  # noqa: E731
    return {"p50": at(0.5), "p95": at(0.95), "p99": at(0.99), "n": len(values)}


def drop_caches() -> bool:
    try:
        Path("/proc/sys/vm/drop_caches").write_text("3\n")
        return True
    except OSError:
        return False


def probe(rng: np.random.Generator, dims: int) -> tuple[list[float], str]:
    v = rng.standard_normal(dims).astype(np.float32)
    v /= np.linalg.norm(v)
    return v.tolist(), " ".join(random.sample(VOCAB, 3))


def where(readable: list[str]) -> str:
    return "dataset IN (" + ", ".join(f"'{d}'" for d in readable) + ")"


async def measure(root: Path, n_minds: int, dims: int, samples: int, cold_disk: bool, rng) -> dict:
    out: dict = {}
    readable = where(["research", "quality", "sales"])

    # The large index, kept loaded: repeated searches on one handle.
    db = await lancedb.connect_async(str(root))
    meta = await db.open_table("meta__content")
    for _ in range(10):
        v, t = probe(rng, dims)
        await hybrid(meta, t, v, readable, 12, 0.5)
    meta_ms = []
    for _ in range(samples):
        v, t = probe(rng, dims)
        t0 = time.perf_counter()
        await hybrid(meta, t, v, readable, 12, 0.5)
        meta_ms.append((time.perf_counter() - t0) * 1000)
    out["meta_hybrid_ms"] = summary(meta_ms)

    # First and next search on tables nobody has opened, each on a new connection.
    picks = random.sample(range(n_minds), min(samples, n_minds))
    first, again = [], []
    for i in picks:
        if cold_disk:
            drop_caches()
        fresh = await lancedb.connect_async(str(root))
        v, t = probe(rng, dims)
        t0 = time.perf_counter()
        table = await fresh.open_table(f"mind__{i:06d}")
        await hybrid(table, t, v, readable, 4, 0.5)
        first.append((time.perf_counter() - t0) * 1000)
        v, t = probe(rng, dims)
        t0 = time.perf_counter()
        await hybrid(table, t, v, readable, 4, 0.5)
        again.append((time.perf_counter() - t0) * 1000)
    out["mind_cold_ms"] = summary(first)
    out["mind_warm_ms"] = summary(again)

    # Fan-out: eight tables nobody has opened, searched at once.
    fan = []
    for _ in range(max(10, samples // 5)):
        if cold_disk:
            drop_caches()
        fresh = await lancedb.connect_async(str(root))
        chosen = random.sample(range(n_minds), 8)
        queries = [probe(rng, dims) for _ in chosen]

        async def one(i, q):
            table = await fresh.open_table(f"mind__{i:06d}")
            return await hybrid(table, q[1], q[0], readable, 4, 0.5)

        t0 = time.perf_counter()
        await asyncio.gather(*(one(i, q) for i, q in zip(chosen, queries)))
        fan.append((time.perf_counter() - t0) * 1000)
    out["fanout8_ms"] = summary(fan)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--minds", type=int, default=10_000)
    ap.add_argument("--meta-rows", type=int, default=200_000)
    ap.add_argument("--dims", type=int, default=768, help="768 matches nomic-embed-text")
    ap.add_argument("--dir", default="/tmp/minds-scale")
    ap.add_argument("--out", default="")
    ap.add_argument("--samples", type=int, default=200)
    ap.add_argument("--drop-caches", action="store_true", help="empty the OS file cache before each first search (root, Linux)")
    args = ap.parse_args()

    rng = np.random.default_rng(7)
    random.seed(7)
    root = Path(args.dir)
    if root.exists():
        shutil.rmtree(root)
    db = lancedb.connect(str(root))
    if args.drop_caches and not drop_caches():
        sys.exit("--drop-caches needs root on Linux")

    sizes: list[int] = []
    for share, lo, hi in BANDS:
        n = round(share * args.minds)
        sizes += [int(x) for x in np.exp(rng.uniform(np.log(lo), np.log(hi + 1), n)).clip(lo, hi)]
    sizes = sizes[: args.minds] + [1] * max(0, args.minds - len(sizes))
    random.shuffle(sizes)

    print(f"Creating {len(sizes)} personal indexes, {sum(sizes):,} documents, {args.dims} dimensions…", flush=True)
    t0 = time.perf_counter()
    create_ms = []
    for i, n in enumerate(sizes):
        t = time.perf_counter()
        table = db.create_table(f"mind__{i:06d}", data=rows(rng, n, args.dims, f"m{i}"))
        table.create_index("text", config=FTS())
        create_ms.append((time.perf_counter() - t) * 1000)
        if (i + 1) % 1000 == 0:
            print(f"  {i + 1} indexes, {time.perf_counter() - t0:.0f}s", flush=True)
    build_s = time.perf_counter() - t0

    print(f"Creating the company-wide index, {args.meta_rows:,} rows…", flush=True)
    t = time.perf_counter()
    meta = db.create_table("meta__content", schema=_schema(args.dims))
    for start in range(0, args.meta_rows, 50_000):
        meta.add(rows(rng, min(50_000, args.meta_rows - start), args.dims, "meta"))
    meta.create_index("vector", config=IvfPq(distance_type="cosine", num_partitions=max(16, int(args.meta_rows ** 0.5) // 2),
                                             num_sub_vectors=args.dims // 16))
    meta.create_index("text", config=FTS())
    meta_build_s = time.perf_counter() - t

    mind_bytes = [size_of(root / f"mind__{i:06d}.lance") for i in range(len(sizes))]
    small = [b for b, n in zip(mind_bytes, sizes) if n <= 10]
    one_row = [b for b, n in zip(mind_bytes, sizes) if n == 1]

    print("Searching…", flush=True)
    timings = asyncio.run(measure(root, len(sizes), args.dims, args.samples, args.drop_caches, rng))

    hist = [{"range": f"{lo:,}–{hi:,}", "count": sum(1 for n in sizes if lo <= n <= hi)}
            for lo, hi in [(1, 10), (11, 100), (101, 1000), (1001, 10_000)]]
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
        "bytes_one_row_mind": int(statistics.median(one_row)) if one_row else 0,
        "bytes_meta": size_of(root / "meta__content.lance"),
        "cold_disk": args.drop_caches,
        **timings,
        "note": ("Random vectors and text from a small vocabulary: this measures storage and speed, not answer quality. "
                 + ("The file cache was emptied before every first search, so those include reading from disk."
                    if args.drop_caches else
                    "The file cache was not emptied, so a first search measures opening the table, not reading the disk.")),
    }
    print(json.dumps(report, indent=1))
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
