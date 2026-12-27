"""Independent aggregation oracles and a second SDK check of operational observations."""

import json
import math
import random
import time
from concurrent.futures import ThreadPoolExecutor

from direct import base, key, out, serve, turbopuffer

from compatibility.sdk import json_value


def emit(**event):
    print(json.dumps(event), file=f, flush=True)


def aggtest():
    ns = api.namespace("math")
    rows = [
        dict(id=i, n=n, u=i, x=x)
        for i, (n, x) in enumerate(
            [(2**63 - 1, 0.5), (-(2**63), -0.5), (-7, 1.5), (7, -1.5), (0, 1e28), (None, None)]
        )
    ]
    ns.write(schema={"n": "int", "u": "uint", "x": "float"}, upsert_rows=rows)

    def check(i, expr, expected):
        query = dict(aggregate_by={"v": ["Sum", expr]}, filters=["id", "Eq", i])
        res = c.post("/v2/namespaces/math/query", json=query)
        try:
            typed = json_value(ns.query(**query)).get("aggregations", {}).get("v")
        except turbopuffer.APIStatusError as ex:
            typed = ex.status_code
        raw = res.json().get("aggregations", {}).get("v", res.status_code)
        emit(id=i, expr=expr, expected=expected, http=raw, typed=typed, error=res.json().get("error"))

    emit(math_rows=rows)
    for i, r in enumerate(rows):
        if i == 5:
            continue
        n = r["n"]
        for op, fn in [
            ("Div", lambda a, b: abs(a) // abs(b) * (-1 if a * b < 0 else 1)),
            ("Add", lambda a, b: a + b),
            ("Sub", lambda a, b: a - b),
            ("Mul", lambda a, b: a * b),
            ("Least", min),
            ("Greatest", max),
        ]:
            for a, b in [("n", 3), ("n", -1), (-1, "n"), ("n", 0)]:
                try:
                    v = fn(n if a == "n" else a, n if b == "n" else b)
                except ZeroDivisionError:
                    v = 400
                check(i, [op, a, b], v if -(2**63) <= v < 2**63 else 400)
    for expr, expected in [
        (["Cast", "int", "x"], 400),
        (["Sub", "u", 7], 400),
        (["Add", "n", "x"], 400),
        (["Cast", "uint", 1], 400),
    ]:
        check(4, expr, expected)
    for op in ("Add", "Sub", "Div", "Mul", "Least", "Greatest"):
        check(5, [op, "n", 1], 0)
    rng = random.Random(243)
    for label, values in [
        ("linear", [10 + i / 10 for i in range(9901)]),
        ("narrow", [100 + rng.random() / 10000 for i in range(1000)]),
        ("repeats", [1] * 500 + [1000] * 501),
    ]:
        ns = api.namespace(label)
        ns.write(upsert_columns={"id": list(range(len(values))), "v": values}, schema={"v": "float"})
        q = dict(
            aggregate_by={
                "p" + str(p): ["ApproxPercentile", "v", p / 100] for p in (0, 1, 25, 50, 75, 90, 99, 100)
            }
        )
        raw = c.post("/v2/namespaces/" + label + "/query", json=q).json()["aggregations"]
        typed = json_value(ns.query(**q))["aggregations"]
        target = {k: sorted(values)[round(int(k[1:]) * (len(values) - 1) / 100)] for k in raw}
        emit(
            dataset=label,
            query=q,
            target=target,
            http=raw,
            typed=typed,
            bound=math.log(max(values) / min(values)) / 160,
        )


def ops():
    ns = api.namespace("live")
    ns.write(
        upsert_rows=[
            {"id": i, "s": "reef-turtle" + str(i), "vector": [1, i / 50000]} for i in range(20000)
        ],
        distance_metric="cosine_distance",
    )

    def mem():
        return [
            s for s in c.get("/metrics").text.splitlines() if s.startswith("reef_vector_cache_bytes")
        ]

    start = mem()
    reply = json_value(ns.hint_cache_warm())
    time.sleep(1)
    emit(warm=reply, before=start, after=mem())
    for i in range(3):
        t = time.monotonic()
        api.namespace("new" + str(i)).branch_from(source_namespace="live")
        emit(
            branch_ms=round(1000 * (time.monotonic() - t), 2),
            rows=api.namespace("new" + str(i)).metadata().approx_row_count,
        )

    def ask(i):
        try:
            rows = ns.query(rank_by=["id", "asc"], limit=50, filters=["s", "Glob", "*999"]).rows
            return [200, len(rows), rows[0].id]
        except turbopuffer.APIStatusError as ex:
            return [ex.status_code, ex.response.headers.get("retry-after"), ex.body.get("error")]

    for pin in [False, True]:
        if pin:
            ns.update_metadata(pinning={"replicas": 1})
        with ThreadPoolExecutor(30) as pool:
            emit(pinned=pin, results=list(pool.map(ask, range(30))))
    a = c.get("/healthz")
    b = c.get("/healthz")
    emit(
        keep_alive=a.extensions.get("network_stream") is b.extensions.get("network_stream")
        and a.extensions.get("network_stream") is not None,
        codes=[a.status_code, b.status_code],
    )


with (
    (out / "challenge.jsonl").open("w") as f,
    serve() as c,
    turbopuffer.Turbopuffer(api_key=key, base_url=base, max_retries=0, timeout=120) as api,
):
    aggtest()
    ops()
