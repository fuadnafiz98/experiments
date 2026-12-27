"""Measure field removal, omission, and rollback on synthetic scratch rows only."""

import json

from direct import base, key, out, serve, turbopuffer

from compatibility.sdk import json_value


def record(label, **event):
    print(json.dumps(dict(test=label, **event)), file=f, flush=True)


def write(label, **args):
    if mode == "wire":
        r = c.post("/v2/namespaces/fields", json=args)
        code, answer = r.status_code, r.json()
    else:
        try:
            answer = json_value(ns.write(**args))
            code = 200
        except turbopuffer.APIStatusError as ex:
            code, answer = ex.status_code, ex.body
    record(label, mode=mode, args=args, code=code, answer=answer)


def inspect(label):
    q = {"rank_by": ["id", "asc"], "limit": 5, "include_attributes": True}
    wire = c.post("/v2/namespaces/fields/query", json=q).json()
    typed = json_value(ns.query(**q))
    record(
        label, mode=mode, rows=wire.get("rows"), typed=typed.get("rows"), schema=json_value(ns.schema())
    )


def check():
    write("seed", upsert_rows=[dict(id=1, a="red", b=1), dict(id=2, a="blue", b=2)])
    api.namespace("backup").branch_from(source_namespace="fields")
    inspect("before")
    write("invalid second row", upsert_rows=[dict(id=1, a="other", b=9), dict(id=2, a=42)])
    inspect("after invalid")
    write("drop", schema={"a": {"drop": True}})
    inspect("after drop")
    write("restore schema", schema={"a": "string"})
    inspect("after re-adding type")
    record(
        "branch",
        mode=mode,
        rows=json_value(
            api.namespace("backup").query(order_by=["id", "asc"], limit=5, include_attributes=True)
        )["rows"],
    )
    write("partial upsert", upsert_rows=[dict(id=2, a="replacement")])
    inspect("after omission")
    for page in [1, 2]:
        answer = c.get("/v1/namespaces", params={"page_size": page}).json()
        record(
            "list",
            page=page,
            present="next_cursor" in answer,
            is_null=answer.get("next_cursor") is None,
            ids=[i["id"] for i in answer["namespaces"]],
        )


with (out / "mutation.jsonl").open("w") as f:
    for mode in ("wire", "typed"):
        with serve() as c, turbopuffer.Turbopuffer(api_key=key, base_url=base, max_retries=0) as api:
            ns = api.namespace("fields")
            check()
