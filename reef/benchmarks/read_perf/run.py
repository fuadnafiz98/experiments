"""Run k6 only against a disposable, loopback-only Reef process."""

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

HERE = Path(__file__).resolve().parent
LOCK = HERE / "responses.json"
ADMIN = "local-read-benchmark-admin"
READER = "local-read-benchmark-reader"
NAMES = [f"catalog-{i:02}" for i in range(12)]
KINDS = ["count", "ann", "bm25", "metadata"]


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
    with store.transaction(write=True) as db:
        db.execute(
            "UPDATE namespaces SET created=?1,updated=?1,last_write_at=?1", ("2026-01-01T00:00:00Z",)
        )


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


def snapshot(client, case):
    body = case["body"]
    headers = {"Content-Type": "application/json", "Accept-Encoding": "identity"}
    if case["key"]:
        headers["Authorization"] = "Bearer " + case["key"]
    response = client.request(
        "GET" if body is None else "POST", case["path"], headers=headers, content=body
    )
    expected = {"admin": 200, "reader": 200, "anonymous": 401, "bad": 404 if body is None else 400}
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


def run(args, work):
    db = work / "data.db"
    seed(db)
    env = {k: v for k, v in os.environ.items() if not k.startswith("REEF_")}
    env.update(REEF_DB=str(db), REEF_API_KEY=ADMIN, REEF_READ_KEY=READER)
    with socket.socket() as sock:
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
            requests = list(cases())
            actual = [snapshot(client, c) for c in requests]
            locked = json.loads(LOCK.read_text())
            for i, (case, got, want) in enumerate(zip(requests, actual, locked, strict=True)):
                if got != want:
                    raise AssertionError((i, case["kind"], case["role"], got, want))
                case["expected"] = want
            print(f"{len(locked)} contract cases passed", flush=True)
            (work / "requests.json").write_text(json.dumps(requests))
            for n in range(args.runs):
                if proc.poll() is not None:
                    raise RuntimeError("Reef stopped before load")
                completed = subprocess.run(
                    ["k6", "run", "--quiet", "--no-usage-report", str(HERE / "reads.js")],
                    env={**env, "PORT": str(port), "WORK": str(work), "DURATION": "36"},
                    check=False,
                )
                result = json.loads((work / "summary.json").read_text())
                (args.out / f"run-{n}.json").write_text(json.dumps(result, indent=2) + "\n")
                completed.check_returncode()
    finally:
        proc.terminate()
        proc.wait(timeout=30)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", action="store_true")
    parser.add_argument("--runs", type=int, choices=(1, 2), default=1)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    options.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        run(options, Path(temp))
