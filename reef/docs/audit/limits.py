"""Measure decimal and binary boundaries on a disposable process."""

import json

from direct import base, key, out, serve, turbopuffer

from compatibility.sdk import json_value

with (
    serve() as c,
    turbopuffer.Turbopuffer(api_key=key, base_url=base, max_retries=0) as api,
    (out / "limits.jsonl").open("w") as log,
):

    def emit(**kw):
        print(json.dumps(kw), file=log, flush=True)

    name = "size"
    p = "/v2/namespaces/" + name
    first = b'{"upsert_rows":[{"id":1}]}'
    for n in (512000000, 512000001, 536870912, 536870913):
        r = c.post(
            p, content=first + b" " * (n - len(first)), headers={"content-type": "application/json"}
        )
        emit(n=n, code=r.status_code, body=r.json())
    ns = api.namespace(name)
    for sz in (512000001, 536870912, 536870913):
        try:
            ans = ns.write(upsert_rows=[{"id": 2}], extra_body={"padding": "x" * (sz - 39)})
            emit(sdk_target=sz, body=json_value(ans))
        except turbopuffer.APIStatusError as err:
            emit(
                sdk_target=sz,
                sent=int(err.response.request.headers["content-length"]),
                code=err.status_code,
                body=err.body,
            )
    for i in range(10):
        b = {
            "schema": {"text": {"type": "string", "full_text_search": True}},
            "upsert_rows": [
                {"id": j, "text": "red turtle" if j == 504 else "coral fish"}
                for j in range(500 * i + 5, 500 * i + 505)
            ],
        }
        assert c.post(p, json=b).status_code == 200
    for op, term in [
        ("ContainsTokenSequence", "red turtle"),
        ("ContainsAllTokens", "red tur"),
        ("ContainsAnyToken", "tur"),
    ]:
        condition = ["text", op, term]
        if op != "ContainsTokenSequence":
            condition.append({"last_as_prefix": True})
        args = dict(rank_by=["id", "asc"], limit=5, filters=condition)
        res = c.post(p + "/query", json=args)
        emit(
            query=args,
            code=res.status_code,
            plan=res.headers.get("x-reef-plan"),
            answer=res.json(),
            typed=json_value(ns.query(**args)),
        )
    for term in ["red tur", "tur"]:
        args = dict(rank_by=["text", "BM25", term, {"last_as_prefix": True}], limit=5)
        res = c.post(p + "/query", json=args)
        emit(
            query=args,
            code=res.status_code,
            plan=res.headers.get("x-reef-plan"),
            answer=res.json(),
            typed=json_value(ns.query(**args)),
        )
