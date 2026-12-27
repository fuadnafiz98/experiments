"""Fresh loopback process, independent expected results and concurrent clients."""

import json
import subprocess
import sys
import tempfile
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from direct import base, env, httpx, key, out, turbopuffer

from compatibility.sdk import json_value

clock = time.monotonic


def emit(test, **values):
    print(json.dumps(dict(test=test, **values)), file=log, flush=True)


def start():
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "reef.api:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            "8900",
        ],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    for _ in range(300):
        if proc.poll() is not None:
            raise RuntimeError("startup")
        try:
            if c.get("/healthz").is_success:
                return proc
        except httpx.TransportError:
            pass
        time.sleep(0.05)
    proc.terminate()
    raise RuntimeError("startup timeout")


def test():
    p = "/v2/namespaces/sh"
    ids = list(range(1, 81))

    def write(i):
        return c.post(
            p, json={"sharding": {"num_shards": 4}, "upsert_rows": [{"id": k, "batch": i} for k in ids]}
        )

    assert write(0).json()["rows_upserted"] == 80

    def read(_):
        sub = {"aggregate_by": {"lo": ["Min", "batch"], "hi": ["Max", "batch"], "n": ["Count"]}}
        res = c.post(p + "/query", json={"queries": [sub, sub]})
        assert res.status_code == 200
        a, b = [r["aggregations"] for r in res.json()["results"]]
        assert a == b and a["lo"] == a["hi"] and a["n"] == 80, (a, b)
        return a["lo"]

    with ThreadPoolExecutor(6) as pool:
        w = pool.submit(lambda: [write(i).status_code for i in range(1, 51)])
        emit(
            "shard snapshots",
            observations=Counter(pool.map(read, range(100))),
            writes=Counter(w.result()),
        )

    def cas(i):
        ans = c.post(
            p, json={"patch_rows": [{"id": 1, "batch": 100 + i}], "patch_condition": ["batch", "Eq", 50]}
        )
        return ans.status_code, ans.json().get("rows_patched")

    with ThreadPoolExecutor(8) as pool:
        emit("conditional writers", results=list(pool.map(cas, range(8))))
    q = {"rank_by": ["id", "asc"], "limit": 80, "include_attributes": True}
    rows = c.post(p + "/query", json=q).json()["rows"]
    emit("post CAS", first=rows[0], others=Counter(r["batch"] for r in rows[1:]))
    for n in [10, 10000, 50000]:
        name = "source" + str(n)
        src = "/v2/namespaces/" + name
        for offset in range(0, n, 5000):
            res = c.post(
                src,
                json={
                    "upsert_rows": [
                        {"id": i, "s": "crashcheck-reef-0123", "v": i}
                        for i in range(offset, min(n, offset + 5000))
                    ]
                },
            )
            assert res.status_code == 200, res.text[:100]
        times = []
        for i in range(3):
            begin = clock()
            b = c.post(src + "-branch" + str(i), json={"branch_from_namespace": name})
            times.append(round(1000 * (clock() - begin), 1))
            assert b.json()["status"] == "OK"
        emit(
            "branch",
            n=n,
            ms=times,
            copy_count=c.get(src + "-branch0/metadata").json()["approx_row_count"],
        )
    r = c.post(
        "/v2/namespaces/dest/async", json={"copy_from_namespace": name, "sharding": {"num_shards": 2}}
    )
    emit(
        "async extra",
        status=r.status_code,
        has_location="location" in r.headers,
        token=bool(r.json().get("token")),
    )
    if r.status_code == 202:
        path = r.headers["location"]
        assert path.startswith("/v1/")
        for i in range(500):
            s = c.get(path).json()
            if i == 0 or s.get("status") == "finished":
                emit("poll", body=s)
            if s.get("status") == "finished":
                break
            time.sleep(0.02)
    for _ in range(2):
        warm = c.get("/v1/namespaces/" + name + "/hint_cache_warm")
        emit("warm", status=warm.status_code, body=warm.json())

    def search(i):
        begin = clock()
        r = c.post(
            src + "/query",
            json={"rank_by": ["id", "asc"], "filters": ["s", "Glob", "*0123"], "limit": 50},
        )
        return [
            r.status_code,
            round((clock() - begin) * 1000),
            r.headers.get("retry-after"),
            len(r.json().get("rows", [])),
            r.json().get("error"),
        ]

    with ThreadPoolExecutor(30) as pool:
        emit("admission", results=list(pool.map(search, range(30))))
    emit(
        "durability before",
        **c.post(src + "/query", json={"aggregate_by": {"n": ["Count"], "s": ["Sum", "v"]}}).json()[
            "aggregations"
        ],
    )
    marker = b"crashcheck-reef-0123"
    emit(
        "cleartext marker",
        visible=any(marker in f.read_bytes() for f in Path(env["REEF_DB"]).parent.glob("db*")),
    )
    return src


def recall():
    n = 100001
    data = np.random.default_rng(108).standard_normal((n, 64), dtype=np.float32)
    data /= np.linalg.norm(data, axis=1)[:, None]
    p = "/v2/namespaces/random"
    for i in range(0, n, 2500):
        r = c.post(
            p,
            json={
                "upsert_columns": {
                    "id": list(range(i, min(n, i + 2500))),
                    "vector": data[i : i + 2500].tolist(),
                },
                "distance_metric": "cosine_distance",
            },
        )
        if r.status_code != 200:
            emit("ingest failed", i=i, status=r.status_code, message=r.text[:130])
            return
    emit("vector metadata", body=c.get(p + "/metadata").json())
    scores = []
    ns = api.namespace("random")
    for i in range(20):
        target = data[i * 4001]
        expect = np.argsort(-(data @ target))[:10].tolist()
        q = {"rank_by": ["vector", "ANN", target.tolist()], "top_k": 10}
        r = c.post(p + "/query", json=q)
        actual = [x["id"] for x in r.json()["rows"]]
        other = [x.id for x in ns.query(**q).rows]
        score = len(set(expect) & set(actual)) / 10
        scores.append(score)
        emit(
            "ANN",
            query_id=i * 4001,
            expected=expect,
            actual=actual,
            sdk=other,
            score=score,
            examined=r.json()["performance"]["exhaustive_search_count"],
        )
    emit("recall", mean=sum(scores) / len(scores))


with (
    tempfile.TemporaryDirectory() as d,
    httpx.Client(
        base_url=base, headers={"authorization": "Bearer " + key}, trust_env=False, timeout=120
    ) as c,
    turbopuffer.Turbopuffer(api_key=key, base_url=base, max_retries=0) as api,
    (out / "stress.jsonl").open("w") as log,
):
    env["REEF_DB"] = str(Path(d) / "db")
    proc = start()
    try:
        src = test()
    finally:
        proc.kill()
        proc.wait()
    proc = start()
    try:
        emit(
            "durability after",
            **json_value(
                api.namespace("source50000").query(aggregate_by={"n": ["Count"], "s": ["Sum", "v"]})
            )["aggregations"],
        )
        answer = json_value(api.namespace("source50000").hint_cache_warm())
        emit("warm sdk", body=answer)
        recall()
    finally:
        proc.terminate()
        proc.wait()
