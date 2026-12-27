"""Independent requests. Requires local SDKs, NODE_PATH, and fetched documentation."""

import gzip
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx
import httpx2
import turbopuffer
from turbopuffer._models import FinalRequestOptions

out = Path(__file__).parent
docs = Path(os.environ["DOCS"])
base = "http://127.0.0.1:8900"
key = secrets.token_hex(24)
env = {k: v for k, v in os.environ.items() if not k.startswith(("REEF_", "TURBOPUFFER_"))}
env["REEF_API_KEY"] = key


@contextmanager
def serve():
    with tempfile.TemporaryDirectory() as d:
        env["REEF_DB"] = str(Path(d) / "data.db")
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
        try:
            with httpx.Client(
                base_url=base, headers={"authorization": "Bearer " + key}, trust_env=False, timeout=60
            ) as client:
                for _ in range(200):
                    if proc.poll() is not None:
                        raise RuntimeError("startup")
                    try:
                        if client.get("/healthz").is_success:
                            break
                    except httpx.TransportError:
                        pass
                    time.sleep(0.05)
                else:
                    raise RuntimeError("startup timeout")
                yield client
        finally:
            proc.terminate()
            proc.wait(timeout=45)


def record(label, data):
    print(json.dumps([label, data], ensure_ascii=False), file=log, flush=True)


def request(label, path, body=None, method=None):
    method = method or ("GET" if body is None else "POST")
    if mode == "wire":
        r = client.request(method, path, json=body)
    else:
        try:
            r = api.request(
                httpx2.Response,
                FinalRequestOptions.construct(method=method.lower(), url=path, json_data=body),
            )
        except turbopuffer.APIStatusError as err:
            r = err.response
    answer = r.json()
    record(label, [method, path, body, r.status_code, answer, r.headers.get("x-reef-plan")])
    return answer


def run():
    p = "/v2/namespaces/catalog"
    data = [
        dict(id=i, vector=v, text=t, n=i - 2, groups=g, dt=d)
        for i, (v, t, g, d) in enumerate(
            [
                ([1, 0], "red coral", [], "1969-12-31T23:59:59.999Z"),
                ([0, 1], "blue coral", ["a"], "2025-01-02T03:04:05.001+01:00"),
                ([1, 1], "red turtle", ["b", "a"], "2025-01-02T02:04:05.001Z"),
                ([-1, 0], "turtle", None, None),
            ],
            1,
        )
    ]
    request(
        "seed",
        p,
        {
            "upsert_rows": data,
            "distance_metric": "cosine_distance",
            "schema": {
                "dt": "datetime",
                "text": {
                    "type": "string",
                    "full_text_search": True,
                    "glob": True,
                    "regex": True,
                    "fuzzy": True,
                    "filterable": True,
                },
            },
        },
    )
    q = {"rank_by": ["id", "asc"], "limit": 5, "include_attributes": True}

    def query(label, b):
        return request(label, p + "/query", b)

    query("all", q)
    for op, operand in [
        ("Eq", []),
        ("Eq", None),
        ("NotEq", None),
        ("In", ["a"]),
        ("Contains", "a"),
        ("ContainsAny", ["b"]),
        ("NotContainsAny", ["a"]),
        ("NotIn", ["a"]),
        ("AnyLt", "b"),
        ("AnyGte", "b"),
    ]:
        query("array " + op + str(operand), dict(q, filters=["groups", op, operand]))
    for op in ["Eq", "NotEq", "Gte", "Lt", "Lte", "Gt"]:
        query("time " + op, dict(q, filters=["dt", op, data[1]["dt"]]))
    for op, operand in [
        ("Glob", "red*"),
        ("IGlob", "RED*"),
        ("Regex", "^red.*"),
        ("ContainsAllTokens", "red coral"),
        ("ContainsTokenSequence", "red coral"),
    ]:
        query(op, dict(q, filters=["text", op, operand]))
    for op in ["ANN", "kNN"]:
        query(op, dict(q, rank_by=["vector", op, [1, 0]], filters=["id", "Gte", 1]))
    for op in ["DateTrunc", "DatePart"]:
        for unit in ["second", "minute", "hour", "day"]:
            query(
                op + unit,
                {"group_by": [{"key": [op, unit, "dt"]}], "aggregate_by": {"n": ["Count"]}, "limit": 5},
            )
    for op in ["Add", "Sub", "Mul", "Div", "Least", "Greatest"]:
        query(op, {"aggregate_by": {"s": ["Sum", [op, "n", 2]], "d": ["Distinct", [op, "n", 2]]}})
    for b in [
        {"limit": 10, "include_attributes": True},
        {"rank_by": ["vector", "ANN", [1, 1, 1]], "limit": 1},
        dict(q, order_by=["id", "asc"]),
        dict(q, offset=9995),
        {"aggregate_by": {"all": ["Count"]}, "group_by": ["n"]},
        dict(q, rank_by=["vector", "kNN", [1, 0]]),
    ]:
        query("boundary", b)
    for path, method, b in [("/query", "POST", q), ("/metadata", "GET", None), ("", "DELETE", None)]:
        request("missing " + method + path, "/v2/namespaces/docs-example" + path, b, method)
    for name in ["metadata", "schema"]:
        request(name, p + "/metadata" if name == "metadata" else "/v1/namespaces/catalog/schema")
    request("pin", "/v1/namespaces/catalog/metadata", {"read_only": True}, "PATCH")
    request("blocked", p, {"deletes": [1]})
    request("unpin", "/v1/namespaces/catalog/metadata", {"read_only": False}, "PATCH")
    request("explain multi", p + "/explain_query", {"queries": [q, q]})
    request(
        "recall",
        "/v1/namespaces/catalog/_debug/recall",
        {"top_k": 2, "num": 1, "include_ground_truth": True},
    )
    for typ in ["f16", "i8", "f32"]:
        n = "/v2/namespaces/" + typ
        request(
            typ,
            n,
            {
                "upsert_rows": [{"id": 1, "vector": [3, 4]}],
                "schema": {"vector": {"type": f"[2]{typ}", "ann": True}},
                "distance_metric": "cosine_distance",
            },
        )
        request(typ + "-read", n + "/query", dict(q, vector_encoding="base64"))
    for i, model in enumerate(
        dict.fromkeys(
            re.findall(r"^\*\*`([\w./-]+/[^ `]+)`\*\*", (docs / "embedding.md").read_text(), re.M)
        )
    ):
        request(
            "embed " + model,
            "/v2/namespaces/model" + str(i),
            {
                "upsert_rows": [{"id": 1, "text": "coral"}],
                "schema": {"text": {"type": "string", "embed": model}},
                "distance_metric": "cosine_distance",
            },
        )
    for model in dict.fromkeys(
        re.findall(r"^\| `([^ `]+/[^ `]+)`", (docs / "reranking.md").read_text(), re.M)
    ):
        query(
            "rerank " + model,
            dict(
                q,
                rank_by=["text", "BM25", "coral"],
                include_attributes=["text"],
                rerank_by={"model": model, "attribute": "text", "query": "coral"},
            ),
        )
    for body in [{"sharding": {"num_shards": 3}, "upsert_rows": [{"id": i}]} for i in [1, 2]]:
        request("shard", "/v2/namespaces/shards", body)
    for typ in ["string", "int", "uint", "float", "datetime", "bool"]:
        request(
            "empty " + typ,
            "/v2/namespaces/empty" + typ,
            {"schema": {"a": "[]" + typ}, "upsert_rows": [{"id": 1, "a": []}, {"id": 2}]},
        )
        request(
            "empty eq " + typ, "/v2/namespaces/empty" + typ + "/query", dict(q, filters=["a", "Eq", []])
        )
    for i, rows in enumerate([[[], ["a"]], [["a"], []], [[], []]]):
        n = "/v2/namespaces/order" + str(i)
        request("empty order", n, {"upsert_rows": [{"id": j, "groups": v} for j, v in enumerate(rows)]})
        request("empty match", n + "/query", dict(q, filters=["groups", "Eq", []]))
    if mode == "wire":
        for encoding in ["gzip", "deflate"]:
            import zlib

            body = json.dumps(q).encode()
            payload = gzip.compress(body) if encoding == "gzip" else zlib.compress(body)
            r = client.post(
                p + "/query",
                content=payload,
                headers={"content-encoding": encoding, "content-type": "application/json"},
            )
            record(encoding, [r.status_code, r.json()])
        subprocess.run(
            ["node", str(out / "typescript.cjs")],
            env=env,
            stdout=(out / "typescript.json").open("w"),
            check=True,
        )
    ns = api.namespace("catalog")
    for name, args in [
        ("metadata", {}),
        ("schema", {}),
        ("query", q),
        ("multi_query", {"queries": [q, q]}),
        ("explain_query", q),
        ("recall", {"num": 1, "top_k": 1}),
    ]:
        try:
            record(
                "typed " + name,
                __import__("compatibility.sdk", fromlist=["json_value"]).json_value(
                    getattr(ns, name)(**args)
                ),
            )
        except Exception as exc:
            record("typed " + name, type(exc).__name__)


if __name__ == "__main__":
    for mode in ["wire", "sdk"]:
        with (
            serve() as client,
            turbopuffer.Turbopuffer(base_url=base, api_key=key, max_retries=0) as api,
            (out / (mode + ".ndjson")).open("w") as log,
        ):
            run()
