"""Scale check: one namespace of 50,000 docs with one text field; time Count and BM25.

Run from inside a checkout's reef/ directory so that checkout's `reef` package is imported.
usage: python scale.py <workdir> <label>
"""

import hashlib
import json
import os
import random
import re
import socket
import statistics
import subprocess
import sys
import time
from pathlib import Path

import httpx

ADMIN = "local-scale-benchmark-admin"
N = int(os.environ.get("SCALE_N", "50000"))
WORDS = [f"w{i}" for i in range(1000)]
QUERIES = {
    "count": {"aggregate_by": {"n": ["Count"]}},
    "bm25": {"rank_by": ["text", "BM25", "w17 w523"], "top_k": 10},
    # extra: a term present in every document -> 50k postings, above the 20k posting budget
    # extra: term in 36% of docs (18,000 postings), inside the 20,000 posting budget -> heap path in CANDIDATE
    "bm25_mid": {"rank_by": ["text", "BM25", "mid"], "top_k": 10},
    "bm25_common": {"rank_by": ["text", "BM25", "common w17"], "top_k": 10},
}


def seed(path):
    from reef.store import Store

    store = Store(path)
    rng = random.Random(5)
    for start in range(0, N, min(5000, N)):
        rows = [
            {
                "id": i,
                "text": "common "
                + ("mid " if i % 50 < 18 else "")
                + " ".join(rng.choice(WORDS) for _ in range(10)),
            }
            for i in range(start, min(start + 5000, N))
        ]
        body = {"upsert_rows": rows}
        if start == 0:
            body["schema"] = {"text": {"type": "string", "full_text_search": True}}
        store.submit("big", body)


def pct(xs, p):
    xs = sorted(xs)
    k = (len(xs) - 1) * p
    lo = int(k)
    hi = min(lo + 1, len(xs) - 1)
    return xs[lo] + (xs[hi] - xs[lo]) * (k - lo)


def main():
    work = Path(sys.argv[1])
    label = sys.argv[2]
    work.mkdir(parents=True, exist_ok=True)
    db = work / "data.db"
    if db.exists():
        for f in work.glob("data.db*"):
            f.unlink()
    t = time.time()
    seed(db)
    print(f"[{label}] seeded {N} docs in {time.time() - t:.1f}s", flush=True)
    env = {k: v for k, v in os.environ.items() if not k.startswith("REEF_")}
    env.update(REEF_DB=str(db), REEF_API_KEY=ADMIN)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.listen()
    # --port instead of --fd: with --fd, keep-alive Python clients saw a constant ~44 ms extra per request
    cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "reef.api:create_app",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--no-access-log",
    ]
    log = (work / "server.log").open("w")
    proc = subprocess.Popen(cmd, env=env, stderr=log)
    out = {"label": label}
    try:
        headers = {"Authorization": "Bearer " + ADMIN, "Accept-Encoding": "identity"}
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=60) as c:
            for _ in range(300):
                try:
                    if c.get("/healthz").headers.get("x-reef-startup") == "done":
                        break
                except httpx.TransportError:
                    pass
                time.sleep(0.1)
            else:
                raise RuntimeError("not ready")
            for name, q in QUERIES.items():
                url = "/v2/namespaces/big/query"
                for _ in range(5):  # warm-up
                    r = c.post(url, json=q, headers=headers)
                    assert r.status_code == 200, r.text[:300]
                norm = re.sub(
                    r'("(?:server_total_ms|query_execution_ms)":)[0-9.eE+-]+', r"\g<1>0", r.text
                )
                # timed loop: http.client sends headers+body in one send() (avoids the
                # Nagle/delayed-ACK ~40 ms stall seen with httpx in the first attempt)
                import http.client

                hc = http.client.HTTPConnection("127.0.0.1", port)
                payload = json.dumps(q).encode()
                hdrs = {**headers, "Content-Type": "application/json"}
                lat, srv = [], []
                for _ in range(30):
                    s = time.perf_counter()
                    hc.request("POST", url, body=payload, headers=hdrs)
                    resp = hc.getresponse()
                    text = resp.read().decode()
                    lat.append((time.perf_counter() - s) * 1000)
                    assert resp.status == 200
                    srv.append(json.loads(text)["performance"]["server_total_ms"])
                hc.close()
                out[name + "_server_total_ms"] = {"p50": pct(srv, 0.5), "p95": round(pct(srv, 0.95), 2)}
                out[name] = {
                    "p50": round(pct(lat, 0.5), 2),
                    "p95": round(pct(lat, 0.95), 2),
                    "mean": round(statistics.mean(lat), 2),
                    "max": round(max(lat), 2),
                    "n": len(lat),
                    "digest": hashlib.sha256(norm.encode()).hexdigest()[:16],
                    "sample": json.loads(r.text)
                    if name == "count"
                    else [row.get("id") for row in json.loads(r.text).get("rows", [])],
                }
                print(f"[{label}] {name}: {out[name]}", flush=True)
    finally:
        proc.terminate()
        proc.wait(timeout=30)
    (work / "result.json").write_text(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
