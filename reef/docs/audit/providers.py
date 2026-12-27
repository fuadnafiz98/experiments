"""Measure request/response transport using only the local provider double."""

import json
import re

from direct import base, docs, env, key, out, serve, turbopuffer

from compatibility import model_endpoint
from compatibility.sdk import json_value

spec = {}
for m, d, t in re.findall(
    r"^\*\*`([^`]+/[^`]+)`\*\*\n(?:(?!^\*\*).)*?^- Dimensions: (.+?)\n- Data types: (.+?)\n",
    (docs / "embedding.md").read_text(),
    re.M | re.S,
):
    spec[m] = (
        list(map(int, re.findall(r"\d+", d))),
        t.split(", "),
        int(re.search(r"(\d+) \(default\)", d)[1]),
    )
assert len(spec) == 26
rankers = list(
    dict.fromkeys(re.findall(r"^\| `([^ `]+/[^ `]+)`", (docs / "reranking.md").read_text(), re.M))
)
with model_endpoint.running() as (url, received), (out / "providers.jsonl").open("w") as log:
    env.update(
        REEF_EMBED_URL=url,
        REEF_EMBED_MODELS=json.dumps({m: {} for m in spec}),
        REEF_EMBED_CACHE_BYTES="0",
        REEF_RERANK_URL=url,
    )

    def save(**fields):
        print(json.dumps(fields), file=log, flush=True)

    for ranker in rankers:
        env["REEF_RERANK_MODEL"] = ranker
        with serve() as http, turbopuffer.Turbopuffer(api_key=key, base_url=base, max_retries=0) as api:
            ns = api.namespace("rank")
            ns.write(upsert_rows=[{"id": 1, "t": "blue"}, {"id": 2, "t": "red"}])
            args = dict(
                rank_by=["id", "asc"],
                limit=2,
                include_attributes=["t"],
                rerank_by={"model": ranker, "query": "red", "attribute": "t"},
            )
            for via in ["http", "typed"]:
                if via == "http":
                    res = http.post("/v2/namespaces/rank/query", json=args).json()
                else:
                    res = json_value(ns.query(**args))
                save(model=ranker, via=via, answer=res, upstream=received[-1] if received else None)
            if ranker != rankers[0]:
                continue
            for i, (m, (dims, types, default)) in enumerate(spec.items()):
                for j, conf in enumerate(
                    [m] + [dict(model=m, dims=n, dtype=t) for n in dims for t in types]
                ):
                    for via in ["http", "typed"]:
                        name = f"embed-{i}-{j}-{via}"
                        ns = api.namespace(name)
                        args = {
                            "upsert_rows": [{"id": 1, "text": "red"}],
                            "distance_metric": "cosine_distance",
                            "schema": {"text": {"type": "string", "embed": conf}},
                        }
                        query = {"rank_by": ["text", "ANN", ["Embed", "blue"]], "limit": 1}
                        pos = len(received)
                        try:
                            if via == "typed":
                                w = json_value(ns.write(**args))
                                schema = json_value(ns.schema())
                                answer = json_value(ns.query(**query))
                            else:
                                path = "/v2/namespaces/" + name
                                w = http.post(path, json=args).json()
                                if "error" in w:
                                    save(model=m, via=via, config=conf, error=w["error"])
                                    continue
                                schema = http.get("/v1/namespaces/" + name + "/schema").json()
                                answer = http.post(path + "/query", json=query).json()
                            save(
                                model=m,
                                via=via,
                                config=conf,
                                upserted=w.get("rows_upserted"),
                                type=schema.get("embed_text", {}).get("type"),
                                rows=answer.get("rows"),
                                error=answer.get("error"),
                                upstream=received[pos:],
                            )
                        except turbopuffer.APIStatusError as exc:
                            save(model=m, via=via, config=conf, error=exc.body)
