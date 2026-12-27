"""Small independent boundary tests, generated without reading expectation fixtures."""

import json
import math

from direct import base, key, out, serve, turbopuffer

from compatibility.sdk import json_value


def record(label, request, status, value):
    print(json.dumps([mode, label, request, status, value], ensure_ascii=False), file=f, flush=True)


def send(label, name, method, **args):
    ns = api.namespace(name)
    if mode == "wire":
        v, path, verb = {
            "query": (2, "/query", "POST"),
            "write": (2, "", "POST"),
            "metadata": (2, "/metadata", "GET"),
            "schema": (1, "/schema", "GET"),
            "update_metadata": (1, "/metadata", "PATCH"),
            "explain_query": (2, "/explain_query", "POST"),
            "recall": (1, "/_debug/recall", "POST"),
        }[method]
        res = c.request(verb, f"/v{v}/namespaces/{name}" + path, json=args if args else None)
        status, value = res.status_code, res.json()
    else:
        try:
            value = json_value(getattr(ns, method)(**args))
            status = 200
        except turbopuffer.APIStatusError as ex:
            status, value = ex.status_code, ex.body
    for field in ["billing", "performance"]:
        value.pop(field, None)
    record(label, [name, method, args], status, value)
    return value


def examine():
    nums = [0.49999999999999994, 0.5, -0.49999999999999994, -0.5, 1.5, -1.5, 4503599627370497.0]
    rows = [dict(id=i, f=n, s=str(i), a=[str(i), "x"]) for i, n in enumerate(nums)]
    send("seed", "numbers", "write", schema={"f": "float"}, upsert_rows=rows)
    for i, n in enumerate(nums):
        expected = int(n) if abs(n - int(n)) < 0.5 else int(n) + int(math.copysign(1, n))
        send(
            "Cast expected " + str(expected),
            "numbers",
            "query",
            aggregate_by={"v": ["Sum", ["Cast", "int", "f"]]},
            filters=["id", "Eq", i],
        )
    for name in ["é" * 64, "é" * 65]:
        send(
            "attribute bytes " + str(len(name.encode())),
            "numbers",
            "write",
            upsert_rows=[{"id": 9, name: True}],
        )
    for field, values in [
        ("n", [2**53, 2**53 + 1, 2**63 - 1, -(2**63)]),
        ("u", [2**63, 2**63 + 1, 2**64 - 1, 0]),
    ]:
        send(
            "int seed",
            field,
            "write",
            schema={field: "int" if field == "n" else "uint"},
            upsert_rows=[{"id": i, field: n} for i, n in enumerate(values)],
        )
        for i, n in enumerate(values):
            for op in ["Eq", "Lt", "Gte"]:
                send(
                    "int " + op + " " + str(i),
                    field,
                    "query",
                    filters=[field, op, n],
                    rank_by=[field, "asc"],
                    limit=4,
                    include_attributes=True,
                )
        for op in ["Min", "Max", "Distinct", "CountDistinct"]:
            send("int " + op, field, "query", aggregate_by={"a": [op, field]})
    for i, attr in enumerate(["vector", "other"]):
        name = "recall" + str(i)
        send(
            "recall seed",
            name,
            "write",
            distance_metric="cosine_distance",
            schema={attr: {"type": "[2]f32", "ann": True}},
            upsert_rows=[{"id": 1, attr: [1, 0]}],
        )
        send("recall default", name, "recall", top_k=1, num=1, include_ground_truth=True)
        send(
            "recall named",
            name,
            "recall",
            top_k=1,
            rank_by=[attr, "ANN", [1, 0]],
            include_ground_truth=True,
        )
    for i, rows in enumerate([["red coral", "blue whale"], ["red coral", "blue fish"]]):
        name = "fts" + str(i)
        send(
            "fts seed",
            name,
            "write",
            schema={
                "t": {
                    "type": "string",
                    "full_text_search": True,
                    "glob": True,
                    "fuzzy": True,
                    "regex": True,
                }
            },
            upsert_rows=[{"id": j, "t": v} for j, v in enumerate(rows)],
        )
        for op in [
            "ContainsAllTokens",
            "ContainsAnyToken",
            "ContainsTokenSequence",
            "Regex",
            "Glob",
            "IGlob",
            "Fuzzy",
        ]:
            value = {"Glob": "*coral*", "Regex": "co.al", "IGlob": "*CORAL*", "Fuzzy": "cooral"}.get(
                op, "red coral"
            )
            filt = ["t", op, value]
            if op == "Fuzzy":
                filt.append({"max_edit_distance": [{"min_query_chars": 6, "distance": 1}]})
            send("fts " + op, name, "query", rank_by=["id", "asc"], limit=3, filters=filt)
        for term in ["red cor", "cor", "blue wh"]:
            send(
                "prefix " + term,
                name,
                "query",
                rank_by=["t", "BM25", term, {"last_as_prefix": True}],
                limit=3,
            )
    for i in [1, 3]:
        name = "same" + str(i)
        for j in [1, 2]:
            send("shards again", name, "write", sharding={"num_shards": i}, upsert_rows=[{"id": j}])
        send("branch shards", "branch" + str(i), "write", branch_from_namespace=name)
        send("explain shards", name, "explain_query", rank_by=["id", "asc"], limit=1)
    for opt in [{"sharding": {"num_shards": 2}}, {"encryption": {"mode": "default"}}]:
        name = "async" + next(iter(opt))
        if mode == "wire":
            res = c.post(
                "/v2/namespaces/" + name + "/async", json={"copy_from_namespace": "numbers", **opt}
            )
            record(
                "extra async",
                opt,
                res.status_code,
                {"token": bool(res.json().get("token")), "location": bool(res.headers.get("location"))},
            )
        else:
            result = api.namespace(name).start_copy_from(source_namespace="numbers", extra_body=opt)
            record("extra async", opt, 202 if result.token else None, {"token": bool(result.token)})
    for opt in [
        dict(
            schema={
                "t": {
                    "type": "string",
                    "embed": {"model": "local/hash-v1", "dims": 8, "attribute": "newvec"},
                }
            },
            distance_metric="cosine_distance",
            upsert_rows=[{"id": 1, "t": "blue"}],
        )
    ]:
        send("new target", "embedded", "write", **opt)
        send("new target schema", "embedded", "schema")
    for n in [0, 1, 2]:
        opts = {"max_edit_distance": [{"min_query_chars": 3 * (n + 1), "distance": n}]}
        send(
            "distance " + str(n),
            "fts0",
            "query",
            rank_by=["id", "asc"],
            limit=2,
            filters=["t", "Fuzzy", "red coral", opts],
        )
    send("empty first", "a", "write", upsert_rows=[{"id": 1, "x": []}])
    send("infer", "a", "write", upsert_rows=[{"id": 2, "x": [1]}])
    send("branch", "b", "write", branch_from_namespace="a")
    send("copy", "c", "write", copy_from_namespace="a")
    send("update", "a", "write", patch_rows=[{"id": 1, "x": [2]}, {"id": 2, "x": []}])
    for name in ["a", "b", "c"]:
        send(
            "empty followup",
            name,
            "query",
            rank_by=["id", "asc"],
            limit=3,
            include_attributes=True,
            filters=["x", "Eq", []],
        )


with (out / "boundaries.jsonl").open("w") as f:
    for mode in ["wire", "typed"]:
        with serve() as c, turbopuffer.Turbopuffer(base_url=base, api_key=key, max_retries=0) as api:
            examine()
