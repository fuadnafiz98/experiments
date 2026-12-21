"""Run k6 only against a disposable, loopback-only Reef process.

Each k6 run writes run-N.json to --out. A run with dropped arrivals or response
errors is printed as an invalid run and measured again once; the process exits 3
when fewer than --runs valid runs were collected.
"""

import argparse
import hashlib
import json
import os
import random
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

from benchmarks.read_perf.compare import invalid

HERE = Path(__file__).resolve().parent
LOCK = HERE / "responses.json"
ADMIN = "local-read-benchmark-admin"
READER = "local-read-benchmark-reader"
NAMES = [f"catalog-{i:02}" for i in range(12)]
EDITED = "catalog-edits"
KINDS = ["count", "ann", "bm25", "metadata"]
K6_THRESHOLDS_FAILED = 99
# One invalid run (a stall with dropped arrivals or HTTP 429) is measured again once.
RETRIES = 1
INVALID_RUNS = 3


def vector(rng):
    return [rng.randint(-1000, 1000) / 1000 for _ in range(64)]


def seed(path):
    from reef.store import Store

    store = Store(path)
    rng = random.Random(173)
    for name in NAMES:
        rows = [
            {
                "id": i,
                "title": f"Guide to coastal habitat {i % 23} and species {rng.randrange(90)}",
                "region": rng.choice(["north", "south", "east", "west"]),
                "vector": vector(rng),
            }
            for i in range(1400)
        ]
        store.submit(
            name,
            {
                "upsert_rows": rows,
                "distance_metric": "cosine_distance",
                "schema": {"title": {"type": "string", "full_text_search": True}},
            },
        )
    edit(store)
    with store.transaction(write=True) as db:
        db.execute(
            "UPDATE namespaces SET created=?,updated=?,last_write_at=?",
            ("2026-01-01T00:00:00Z",) * 3,
        )


def edit(store):
    """Seed a namespace with deleted and patched rows; k6 never reads it."""
    rng = random.Random(311)
    rows = [
        {
            "id": i,
            "title": f"Survey of reef {i % 17} and species {rng.randrange(40)}",
            "region": rng.choice(["north", "south"]),
            "vector": vector(rng),
        }
        for i in range(300)
    ]
    schema = {"title": {"type": "string", "full_text_search": True}}
    store.submit(EDITED, {"upsert_rows": rows, "distance_metric": "cosine_distance", "schema": schema})
    store.submit(EDITED, {"deletes": list(range(0, 300, 7))})
    store.submit(EDITED, {"patch_rows": [{"id": i, "region": "east"} for i in range(1, 300, 9)]})


def contract_cases():
    """Request shapes checked once before load and never sent by k6."""
    rng = random.Random(91)
    count = {"aggregate_by": {"n": ["Count"]}}
    mixed = ["title", "BM25", "species 21 habitat 2"]
    bodies = {
        "catalog-02": [
            {**count, "filters": ["region", "Eq", "north"]},
            {**count, "filters": ["region", "In", ["east", "west"]]},
            {"queries": [count, {"rank_by": ["title", "BM25", "habitat 2"], "top_k": 3}]},
            {"queries": [{"rank_by": ["vector", "ANN", vector(rng)], "top_k": 2}, count]},
            {"rank_by": ["title", "BM25", "habitat 2"], "top_k": 5, "offset": 5},
            {"rank_by": mixed, "top_k": 10, "include_attributes": ["title"]},
            {"rank_by": mixed, "top_k": 5, "offset": 20},
            {"rank_by": mixed, "top_k": 5, "filters": ["region", "Eq", "south"]},
            {"rank_by": ["id", "asc"], "top_k": 3, "offset": 100},
        ],
        EDITED: [
            count,
            {**count, "filters": ["region", "Eq", "east"]},
            {"rank_by": ["title", "BM25", "species 3 reef 4"], "top_k": 10},
            {"rank_by": ["vector", "ANN", vector(rng)], "top_k": 5},
            {"rank_by": ["id", "asc"], "top_k": 10, "include_attributes": ["region"]},
            None,
        ],
    }
    for name, items in bodies.items():
        for body in items:
            root = "/v2/namespaces/" + name
            yield {
                "kind": "contract",
                "path": root + ("/metadata" if body is None else "/query"),
                "role": "admin",
                "key": ADMIN,
                "body": json.dumps(body) if body is not None else None,
            }


def cases():
    rng = random.Random(77)
    for i, name in enumerate(NAMES):
        root = "/v2/namespaces/" + name
        queries = [
            {"aggregate_by": {f"total_{i}": ["Count"]}},
            {"rank_by": ["vector", "ANN", vector(rng)], "top_k": 5, "include_attributes": ["title"]},
            {"rank_by": ["title", "BM25", f"habitat {i}"], "top_k": 5, "include_attributes": ["title"]},
            None,
        ]
        for kind, body in zip(KINDS, queries, strict=True):
            path = root + ("/metadata" if body is None else "/query")
            for role, key in [("admin", ADMIN), ("reader", READER), ("anonymous", None), ("bad", ADMIN)]:
                route, payload = path, body
                if role == "bad":
                    if body is None:
                        route = "/v2/namespaces/missing-" + name + "/metadata"
                    else:
                        payload = {**body, "top_k": -1}
                yield {
                    "kind": kind,
                    "path": route,
                    "role": role,
                    "key": key,
                    "body": json.dumps(payload) if payload is not None else None,
                }


def snapshot(client, case, strict=True):
    body = case["body"]
    headers = {"Content-Type": "application/json", "Accept-Encoding": "identity"}
    if case["key"]:
        headers["Authorization"] = "Bearer " + case["key"]
    response = client.request(
        "GET" if body is None else "POST", case["path"], headers=headers, content=body
    )
    expected = {"admin": 200, "reader": 200, "anonymous": 401, "bad": 404 if body is None else 400}
    if strict:
        assert response.status_code == expected[case["role"]], (case, response.text[:300])
    normalized = re.sub(
        r'("(?:server_total_ms|query_execution_ms)":)[0-9.eE+-]+', r"\g<1>0", response.text
    )
    return [
        response.status_code,
        response.headers["content-type"],
        response.headers.get("retry-after", ""),
        hashlib.sha256(normalized.encode()).hexdigest(),
    ]


def check_lock(requests, actual, strict):
    """Attach expected responses; fail on a lock difference unless only reporting."""
    locked = json.loads(LOCK.read_text())
    differ = []
    for i, (case, got, want) in enumerate(zip(requests, actual, locked, strict=True)):
        if got != want:
            differ.append(f"case {i}: {case['kind']} {case['role']} {case['path']} {want} -> {got}")
        case["expected"] = want if strict else got
    if differ and strict:
        raise AssertionError("locked responses differ:\n" + "\n".join(differ))
    for line in differ:
        print("response differs from responses.json:", line)
    if differ:
        print(f"{len(differ)} of {len(locked)} contract cases differ (reported only)", flush=True)
    else:
        print(f"{len(locked)} contract cases passed", flush=True)


def measure(args, env, work, n):
    """Run k6 once, save run-N.json and return why the run is invalid, or None."""
    summary = work / "summary.json"
    summary.unlink(missing_ok=True)
    completed = subprocess.run(
        ["k6", "run", "--quiet", "--no-usage-report", str(HERE / "reads.js")],
        env={**env, "WORK": str(work), "DURATION": "36"},
        check=False,
    )
    # k6 exits 99 when a threshold fails: dropped arrivals or wrong responses.
    if completed.returncode not in (0, K6_THRESHOLDS_FAILED) or not summary.exists():
        completed.check_returncode()
        raise RuntimeError("k6 wrote no summary")
    result = json.loads(summary.read_text())
    (args.out / f"run-{n}.json").write_text(json.dumps(result, indent=2) + "\n")
    reason = invalid(result) or ("k6 thresholds failed" if completed.returncode else None)
    print(f"invalid run {n}: {reason}" if reason else f"run {n}: valid", flush=True)
    return reason


def load(args, env, work, proc):
    """Collect args.runs valid runs, measuring RETRIES invalid ones again; return the valid count."""
    valid = failed = n = 0
    while valid < args.runs and failed <= RETRIES:
        if proc.poll() is not None:
            raise RuntimeError("Reef stopped before load")
        if measure(args, env, work, n):
            failed += 1
        else:
            valid += 1
        n += 1
    return valid


def run(args, work):
    db = work / "data.db"
    seed(db)
    env = {k: v for k, v in os.environ.items() if not k.startswith("REEF_")}
    env.update(REEF_DB=str(db), REEF_API_KEY=ADMIN, REEF_READ_KEY=READER)
    with socket.socket() as sock:
        # uvicorn wraps --fd as a Unix socket, so asyncio never sets TCP_NODELAY on
        # accepted connections; without it keep-alive clients wait ~40 ms for ACKs.
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.listen()
        if args.trace:
            env["TRACE"] = str(args.out.resolve() / "trace.jsonl")
        cmd = [
            sys.executable,
            "-m",
            "uvicorn",
            "benchmarks.read_perf.trace:create_app" if args.trace else "reef.api:create_app",
            "--factory",
            "--fd",
            str(sock.fileno()),
            "--limit-concurrency",
            "64",
            "--no-access-log",
            "--timeout-graceful-shutdown",
            "20",
        ]
        with (work / "server.log").open("w") as log:
            proc = subprocess.Popen(cmd, pass_fds=(sock.fileno(),), env=env, stderr=log)
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False) as client:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError((work / "server.log").read_text()[-1500:])
                try:
                    if client.get("/healthz").headers.get("x-reef-startup") == "done":
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("Reef did not become ready")
            requests, extra = list(cases()), list(contract_cases())
            strict = args.lock == "strict"
            checked = requests + extra
            check_lock(checked, [snapshot(client, c, strict) for c in checked], strict)
            (work / "requests.json").write_text(json.dumps(requests))
            for old in args.out.glob("run-*.json"):
                old.unlink()
            return load(args, {**env, "PORT": str(port)}, work, proc)
    finally:
        proc.terminate()
        proc.wait(timeout=30)


def positive(text):
    """Parse a run count of at least one."""
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--runs", type=positive, default=1, help="valid k6 runs to collect")
    parser.add_argument(
        "--lock",
        choices=("strict", "report"),
        default="strict",
        help="report: list response differences from responses.json instead of failing",
    )
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        collected = run(options, Path(temp))
    if collected < options.runs:
        print(f"invalid run: only {collected} of {options.runs} runs were valid", flush=True)
        sys.exit(INVALID_RUNS)
