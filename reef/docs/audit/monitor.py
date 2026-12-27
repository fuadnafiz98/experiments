"""Measure the 1% sampling statement on a small forced IVF index and filtered recall on defaults."""

import json
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from direct import base, env, key, out, serve, turbopuffer


def emit(test, **event):
    print(json.dumps(dict(test=test, **event)), file=f, flush=True)


def metrics():
    return [
        s
        for s in c.get("/metrics").text.splitlines()
        if s.startswith(("reef_ann_recall_count", "reef_ann_recall_samples_total"))
    ]


def measure(n, forced):
    path = "/v2/namespaces/bench"
    data = np.random.default_rng(108).standard_normal((n, 64), dtype=np.float32)
    data /= np.linalg.norm(data, axis=1)[:, None]
    for i in range(0, n, 2000):
        ids = list(range(i, min(i + 2000, n)))
        r = c.post(
            path,
            json={
                "upsert_columns": {
                    "id": ids,
                    "vector": data[i : i + 2000].tolist(),
                    "bucket": [j % 100 for j in ids],
                },
                "distance_metric": "cosine_distance",
            },
        )
        assert r.json()["rows_upserted"] == len(ids)
    emit("start", n=n, forced=forced, metrics=metrics())

    def search(i):
        query = {"rank_by": ["vector", "ANN", data[i % n].tolist()], "limit": 10}
        reply = c.post(path + "/query", json=query)
        return reply.headers.get("x-reef-plan"), len(reply.json().get("rows", [])), reply.status_code

    if forced:
        from collections import Counter

        with ThreadPoolExecutor(max_workers=4) as pool:
            for i in range(5):
                counts = Counter(pool.map(search, range(i * 2000, (i + 1) * 2000)))
                emit("monitor", completed=(i + 1) * 2000, counts=list(counts.items()), metrics=metrics())
    else:
        ns = api.namespace("bench")
        for ratio in [1, 10, 50, 100]:
            eligible = np.nonzero(np.arange(n) % 100 < ratio)[0]
            for i in range(20):
                v = data[4001 * i]
                expected = eligible[np.argsort(-(data[eligible] @ v))[:10]].tolist()
                query = {
                    "rank_by": ["vector", "ANN", v.tolist()],
                    "top_k": 10,
                    "filters": ["bucket", "Lt", ratio],
                }
                r = c.post(path + "/query", json=query)
                raw = [x["id"] for x in r.json()["rows"]]
                typed = [x.id for x in ns.query(**query).rows]
                emit(
                    "filter",
                    ratio=ratio,
                    target=4001 * i,
                    expected=expected,
                    raw=raw,
                    typed=typed,
                    recall=len(set(expected) & set(raw)) / 10,
                    plan=r.headers.get("x-reef-plan"),
                )


with (out / "monitor.jsonl").open("w") as f:
    for n, forced in [(100001, False), (4000, True)]:
        if forced:
            env["REEF_ANN_PROBES"] = "2"
        with serve() as c, turbopuffer.Turbopuffer(api_key=key, base_url=base, max_retries=0) as api:
            measure(n, forced)
