"""python compare.py base.json cand.json -> prints mismatches.

Comparisons:
 X  BASE v vs CAND v for v in idx1, idx0, idx1_b3: full response, masking server_total_ms,
    query_execution_ms, last_included_write_at, created_at/updated_at timestamps.
 I  within CAND: idx1 vs idx0 (and idx1_b3 vs idx0): status + result payload (rows/aggregations/
    results/aggregation_groups/error). For count requests also billing.queried, exhaustive_search_count,
    approx_namespace_size.
"""

import json
import sys

MASK_PERF = {"server_total_ms", "query_execution_ms", "last_included_write_at"}


def mask(resp):
    resp = json.loads(json.dumps(resp))
    b = resp.get("body")
    if isinstance(b, dict):
        for k in MASK_PERF:
            b.get("performance", {}).pop(k, None)
        for k in ("created_at", "updated_at", "last_write_at"):
            b.pop(k, None)
    return resp


def payload(resp):
    b = resp["body"]
    if not isinstance(b, dict):
        return resp["status"], b
    return resp["status"], {k: v for k, v in b.items() if k not in ("billing", "performance")}


def is_count(req):
    return (
        isinstance(req, dict)
        and set(req) - {"consistency", "vector_encoding"} == {"aggregate_by"}
        and isinstance(req["aggregate_by"], dict)
        and all(isinstance(v, list) and len(v) == 1 for v in req["aggregate_by"].values())
    )


def acct(resp):
    b = resp["body"]
    if not isinstance(b, dict) or "billing" not in b:
        return None
    p = b["performance"]
    return (
        b["billing"]["billable_logical_bytes_queried"],
        b["billing"]["billable_logical_bytes_returned"],
        p["exhaustive_search_count"],
        p["approx_namespace_size"],
    )


base = json.load(open(sys.argv[1]))["results"]
cand = json.load(open(sys.argv[2]))["results"]
assert len(base) == len(cand), (len(base), len(cand))
x = i = 0
stats = {"queries": 0, "count_fast": 0, "bm25_page": 0}
for b, c in zip(base, cand):
    assert b["id"] == c["id"], (b["id"], c["id"])
    if "resp" in b:
        if mask(b["resp"]) != mask(c["resp"]):
            x += 1
            print(
                "X-WRITE/META",
                c["id"],
                json.dumps(mask(b["resp"]))[:400],
                "||",
                json.dumps(mask(c["resp"]))[:400],
            )
        continue
    stats["queries"] += 1
    stats["count_fast"] += c["idx1_hits"].get("count_all", 0) > 0
    stats["bm25_page"] += c["idx1_hits"].get("bm25_page", 0) > 0
    variants = [k for k in c if k.startswith("idx") and not k.endswith("_hits")]
    for v in variants:
        if mask(b[v]) != mask(c[v]):
            x += 1
            print("X", v, c["id"], json.dumps(c["req"])[:200])
            print("   base:", json.dumps(mask(b[v]), ensure_ascii=False)[:600])
            print("   cand:", json.dumps(mask(c[v]), ensure_ascii=False)[:600])
    for run, label in ((b, "BASE"), (c, "CAND")):
        for v in [k for k in variants if k != "idx0"]:
            if payload(run[v]) != payload(run["idx0"]):
                i += 1
                print(
                    "I",
                    label,
                    v,
                    "vs idx0",
                    c["id"],
                    json.dumps(c["req"], ensure_ascii=False)[:200],
                    "hits",
                    c[v + "_hits"],
                )
                print("   idx:", json.dumps(payload(run[v]), ensure_ascii=False)[:600])
                print("   ex :", json.dumps(payload(run["idx0"]), ensure_ascii=False)[:600])
            elif (
                is_count(c["req"])
                and run[v]["status"] == 200
                and (acct(run[v]) or ())[0::2] != (acct(run["idx0"]) or ())[0::2]
            ):
                i += 1
                print("I-ACCT", label, v, c["id"], acct(run[v]), acct(run["idx0"]))
print("SUMMARY cross-mismatch", x, "internal-mismatch", i, stats)
