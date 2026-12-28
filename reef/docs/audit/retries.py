"""Measure header-driven retry suppression using the official client and built-in deadline."""

import json

import httpx2
from direct import base, env, key, out, serve, turbopuffer

from compatibility import record, runner

case = next(x for x in record.load_manifest()[0] if x["id"] == "A60")
env.update(case["environment"])
path = "/v2/namespaces/ns"


def observe(r):
    print(
        json.dumps(
            {
                "test": "A43",
                "status": r.status_code,
                "retry-after": r.headers.get("retry-after"),
                "x-should-retry": r.headers.get("x-should-retry"),
            }
        ),
        file=f,
        flush=True,
    )


with (
    (out / "retries.jsonl").open("w") as f,
    serve() as c,
    httpx2.Client(trust_env=False, event_hooks={"response": [observe]}) as transport,
):
    assert c.post(path, json=runner.expanded(case["steps"][0]["body"])).json()["rows_upserted"] == 3000
    q = case["steps"][1]["body"]
    r = c.post(path + "/query", json=q)
    print(
        json.dumps(
            {
                "test": "A60",
                "query": q,
                "status": r.status_code,
                "body": r.json(),
                "x-should-retry": r.headers.get("x-should-retry"),
            }
        ),
        file=f,
    )
    api = turbopuffer.Turbopuffer(api_key=key, base_url=base, http_client=transport)
    try:
        api.namespace("ns").query(**q)
    except turbopuffer.APIStatusError as ex:
        print(json.dumps({"raised": type(ex).__name__, "status": ex.status_code}), file=f)
