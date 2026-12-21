"""Run the Reef benchmark suite against a freshly spawned server and write a JSON report."""

import argparse
import json
import os
import platform
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from .generate import CORPORA, Corpus
from .harness import ROOT, BlowfishServer, Server
from .workloads import WORKLOADS

BLOWFISH_WORKLOADS = (
    "ingest",
    "ann",
    "ann_filter_cat",
    "ann_filter_tenant",
    "ann_filter_score",
    "bm25",
    "bm25_filter",
    "hybrid",
    "concurrency",
    "restart",
)


def host():
    cpu = next(
        (
            line.split(":", 1)[1].strip()
            for line in Path("/proc/cpuinfo").read_text().splitlines()
            if line.startswith("model name")
        ),
        platform.processor(),
    )
    memory = next(
        (
            int(line.split()[1]) * 1024
            for line in Path("/proc/meminfo").read_text().splitlines()
            if line.startswith("MemTotal")
        ),
        None,
    )
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.strip()
        dirty = bool(
            subprocess.run(
                ["git", "status", "--porcelain", "--", "reef"], cwd=ROOT, capture_output=True, text=True
            ).stdout.strip()
        )
    except (OSError, subprocess.CalledProcessError):
        commit, dirty = None, None
    secret = ("KEY", "TOKEN", "SECRET")
    return {
        "cpu": cpu,
        "cores": os.cpu_count(),
        "ram_gb": round(memory / 2**30, 2) if memory else None,
        "python": platform.python_version(),
        "numpy": np.__version__,
        "sqlite": sqlite3.sqlite_version,
        "platform": platform.platform(),
        "git_commit": commit,
        "reef_dirty": dirty,
        "reef_env": {
            k: "<set>" if any(s in k for s in secret) else v
            for k, v in sorted(os.environ.items())
            if k.startswith("REEF_")
        },
    }


def parse(argv):
    parser = argparse.ArgumentParser(prog="python -m benchmarks.run", description=__doc__)
    parser.add_argument("--docs", type=int, default=10_000)
    parser.add_argument("--dims", type=int, default=384)
    parser.add_argument("--queries", type=int, default=50, help="queries per workload")
    parser.add_argument("--counts", default="", help="per-workload query overrides, e.g. bm25=10,knn=5")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument(
        "--corpus",
        choices=CORPORA,
        default="clustered",
        help="vector distribution: planted clusters (easy for IVF) or independent Gaussian vectors",
    )
    parser.add_argument("--batch", type=int, default=1000, help="ingest batch size")
    parser.add_argument("--threads", type=int, default=4, help="concurrency reader threads")
    parser.add_argument("--duration", type=float, default=10.0, help="concurrency seconds")
    parser.add_argument("--writer-batch", type=int, default=10, help="concurrency writer batch size")
    parser.add_argument("--workdir", default=None, help="parent for a fresh per-run directory")
    parser.add_argument("--out", default="results.json")
    parser.add_argument("--only", default="", help="comma-separated workloads (ingest always runs)")
    parser.add_argument("--keep", action="store_true", help="keep the run directory and database")
    parser.add_argument(
        "--server-env",
        action="append",
        default=[],
        metavar="REEF_NAME=VALUE",
        help="REEF_* setting for the spawned Reef server (repeatable), e.g. REEF_ANN_PROBES=all",
    )
    parser.add_argument("--blowfish", type=Path, help="absolute path to an executable Blowfish binary")
    args = parser.parse_args(argv)
    server_env = {}
    for item in args.server_env:
        name, sep, value = item.partition("=")
        if not sep or not name.startswith("REEF_") or name in ("REEF_DB", "REEF_API_KEY"):
            parser.error("--server-env takes REEF_NAME=VALUE (not REEF_DB or REEF_API_KEY)")
        server_env[name] = value
    args.server_env = server_env
    names = [n for n in args.only.split(",") if n]
    counts = dict(item.split("=") for item in args.counts.split(",") if item)
    if unknown := (set(names) | set(counts)) - set(WORKLOADS):
        parser.error(f"unknown workloads: {', '.join(sorted(unknown))}")
    if args.blowfish is not None:
        if server_env:
            parser.error("--server-env applies to Reef only")
        if not (
            args.blowfish.is_absolute() and args.blowfish.is_file() and os.access(args.blowfish, os.X_OK)
        ):
            parser.error("--blowfish requires an absolute path to an executable file")
        args.blowfish = args.blowfish.resolve()
        if "backup" in names or "backup" in counts:
            parser.error("the backup workload requires a Reef SQLite server")
        if not names:
            names = BLOWFISH_WORKLOADS
    args.only = ["ingest", *[n for n in WORKLOADS if n in names and n != "ingest"]] if names else None
    args.counts = {k: int(v) for k, v in counts.items()}
    return args


def run(args, log=print):
    names = args.only or list(WORKLOADS)
    parent = Path(args.workdir) if args.workdir else None
    if parent:
        parent.mkdir(parents=True, exist_ok=True)
    workdir = Path(tempfile.mkdtemp(prefix="reef-bench-", dir=parent))
    config = {
        k: v
        for k, v in vars(args).items()
        if k not in ("out", "keep", "workdir", "only", "blowfish", "server_env")
    } | {
        "server_env": {
            k: "<set>" if any(s in k for s in ("KEY", "TOKEN", "SECRET")) else v
            for k, v in sorted(args.server_env.items())
        },
        "workloads": names,
        "workdir": str(workdir),
    }
    report = {
        "started_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "host": host(),
        "config": config,
        "results": {},
    }
    start = time.perf_counter()
    corpus = Corpus(args.docs, args.dims, args.seed, args.corpus)
    report["config"]["clusters"] = corpus.clusters
    report["config"]["generate_s"] = round(time.perf_counter() - start, 2)
    if args.blowfish is None:
        server = Server(workdir, args.server_env)
        config["engine"] = "reef"
    else:
        server = BlowfishServer(workdir, args.blowfish)
        config.update(
            engine="blowfish", blowfish_binary=str(args.blowfish), blowfish_sha256=server.binary_sha256()
        )
    ctx = SimpleNamespace(
        server=server,
        corpus=corpus,
        root=ROOT,
        seed=args.seed,
        batch=args.batch,
        threads=args.threads,
        duration=args.duration,
        writer_batch=args.writer_batch,
        count=lambda name: args.counts.get(name, args.queries),
    )
    try:
        report["results"]["startup"] = {"healthz_s": round(server.start(), 3)} | server.memory()
        for name in names:
            t = time.perf_counter()
            log(f"{name} ...", flush=True)
            report["results"][name] = WORKLOADS[name](ctx) | {
                "workload_s": round(time.perf_counter() - t, 2)
            }
            log(f"{name} done in {time.perf_counter() - t:.1f}s", flush=True)
    finally:
        server.stop()
        if not args.keep:
            shutil.rmtree(workdir, ignore_errors=True)
    report["total_s"] = round(time.perf_counter() - start, 2)
    return report


def main(argv=None):
    args = parse(argv)
    report = run(args, log=lambda *a, **k: print(*a, file=sys.stderr, **k))
    Path(args.out).write_text(json.dumps(report, indent=2) + "\n")
    print(args.out)
    return report


if __name__ == "__main__":
    main()
