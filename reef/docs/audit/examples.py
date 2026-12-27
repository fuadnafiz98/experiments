"""Measure server parts of extra examples, typed client handling and index behavior."""

import json

from direct import base, env, key, out, serve, turbopuffer

from compatibility import model_endpoint
from compatibility.sdk import json_value


def emit(test, **args):
    print(json.dumps(dict(test=test, **args)), file=f, flush=True)


def query(label, name, q):
    r = c.post("/v2/namespaces/" + name + "/query", json=q)
    ns = api.namespace(name)
    try:
        s = json_value((ns.multi_query if "queries" in q else ns.query)(**q))
    except turbopuffer.APIStatusError as ex:
        s = ex.body
    emit(label, query=q, status=r.status_code, plan=r.headers.get("x-reef-plan"), raw=r.json(), typed=s)


def exercise(configured):
    name = "models"
    model = "nvidia/nemotron-3-embed-8b"
    ns = api.namespace(name)
    seed = {
        "schema": {"content": {"type": "string", "embed": model, "full_text_search": True}},
        "distance_metric": "cosine_distance",
        "upsert_rows": [dict(id=1, content="foxes that jump"), dict(id=2, content="red turtle")],
    }
    w = c.post("/v2/namespaces/" + name, json=seed)
    emit("model write", configured=configured, status=w.status_code, body=w.json())
    if not configured:
        ns.write(distance_metric="cosine_distance", upsert_rows=[dict(id=1, vector=[1, 0])])
    q = ["Embed", "foxes that jump"]
    vec = "embed_content" if configured else "vector"
    query("query model", name, dict(rank_by=[vec, "ANN", [*q, {"model": model}]], limit=1))
    if not configured:
        return
    q1 = dict(rank_by=["content", "kNN", q], filters=["id", "Eq", 1], limit=1)
    query("kNN model", name, q1)
    query(
        "hybrid",
        name,
        dict(
            queries=[
                dict(rank_by=["content", "ANN", q], limit=1),
                dict(rank_by=["content", "BM25", "foxes"], limit=1),
            ]
        ),
    )
    for model in ["cohere/rerank-v3.5", "voyage/rerank-3"]:
        query(
            "concurrent model names",
            name,
            dict(
                rank_by=["id", "asc"],
                limit=2,
                rerank_by={"model": model, "attribute": "content", "query": "foxes"},
            ),
        )


def api_examples():
    ns = api.namespace("adapter")
    ns.write(
        distance_metric="cosine_distance",
        upsert_rows=[
            dict(
                id="reset-en",
                vector=[1, 0, 0],
                language="en",
                content="Support",
                edition=1,
                _meta_id="code",
            ),
            dict(
                id="reset-es",
                vector=[0.8, 0.6, 0],
                language="es",
                content="Ayuda",
                edition=2,
                _meta_id="codigo",
            ),
        ],
    )
    for filt in [
        None,
        ["language", "Eq", "es"],
        ["edition", "Eq", 1],
        ["id", "Eq", "code"],
        ["_meta_id", "Eq", "code"],
    ]:
        query(
            "adapter",
            "adapter",
            dict(
                rank_by=["vector", "ANN", [1, 0, 0]],
                limit=1,
                include_attributes=["content", "edition", "language", "_meta_id"],
                **({"filters": filt} if filt else {}),
            ),
        )
    ns = api.namespace("late")
    for n in [100, 10000]:
        for start in range(0, n, 500):
            ns.write(
                schema={"v": {"type": "[][2]f32", "ann": {"late_interaction": True}}},
                distance_metric="cosine_distance",
                upsert_rows=[
                    {"id": i, "v": [[1, 0], [0, 1]] if i == 3 else [[0, 1]]}
                    for i in range(start, min(n, start + 500))
                ],
            )
        for method in ["ANN", "kNN"]:
            query(
                "late " + str(n),
                "late",
                dict(rank_by=["v", method, [[1, 0], [0, 1]]], limit=2, filters=["id", "Gte", 0]),
            )
    ns = api.namespace("empty")
    ns.write(create_namespace=True, schema={"id": "uint"})
    q = dict(rank_by=["id", "asc"], limit=1)
    r = c.post("/v2/namespaces/empty/explain_query", json=q)
    try:
        s = json_value(ns.explain_query(**q))
    except turbopuffer.APIStatusError as ex:
        s = ex.body
    emit("explain empty", status=r.status_code, body=r.json(), typed=s)
    ns = api.namespace("shards")
    ns.write(sharding={"num_shards": 4}, upsert_rows=[{"id": 1}])
    for i in [1, 2, 8, 9]:
        try:
            reply = json_value(ns.update_metadata(pinning={"replicas": i})).get("pinning")
        except turbopuffer.APIStatusError as ex:
            reply = ex.body
        emit(
            "pinning",
            requested=i,
            reply=reply,
            reported=c.get("/v2/namespaces/shards/metadata").json().get("pinning"),
        )
    for i in (0, 1):
        try:
            result = json_value(
                api.namespace("late").write(
                    upsert_rows=[dict(id=123, v=[[1, 0]] if i == 0 else [[1, 0, 1]])]
                )
            )
        except turbopuffer.APIStatusError as ex:
            result = ex.body
        emit("dimension check", dims=i + 2, body=result)
    for path in ["/openapi.json", "/"]:
        r = c.get(path)
        emit(
            "surface",
            path=path,
            status=r.status_code,
            type=r.headers.get("content-type"),
            excerpt=r.text[:100],
        )
    # Measure bulk branching without using the database's internal schema.
    from pathlib import Path

    def size():
        return sum(p.stat().st_size for p in Path(env["REEF_DB"]).parent.glob("data.db*"))

    ns = api.namespace("src")
    ns.write(upsert_rows=[dict(id=i, t=str(i) + "a" * 3000) for i in range(2000)])
    size0 = size()
    api.namespace("branch").branch_from(source_namespace="src")
    size1 = size()
    api.namespace("copy").copy_from(source_namespace="src")
    size2 = size()
    emit(
        "footprint",
        before=size0,
        branch=size1,
        copy=size2,
        readback=[api.namespace(n).metadata().approx_row_count for n in ["src", "branch", "copy"]],
    )


with (out / "examples.jsonl").open("w") as f, model_endpoint.running() as (url, received):
    for configured in [False, True]:
        if configured:
            env.update(
                REEF_EMBED_URL=url,
                REEF_EMBED_MODELS=json.dumps({"nvidia/nemotron-3-embed-8b": {}}),
                REEF_RERANK_URL=url,
                REEF_RERANK_MODEL="cohere/rerank-v3.5",
            )
        with serve() as c, turbopuffer.Turbopuffer(api_key=key, base_url=base, max_retries=0) as api:
            exercise(configured)
            if not configured:
                api_examples()
