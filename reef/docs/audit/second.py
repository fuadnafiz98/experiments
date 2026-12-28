"""Challenge the weakest done links with a named-method replay and a structural comparison."""

import csv
import re
from collections import Counter

from docs.audit.report import cases, http, out, replay, write

method = replay("method")


def reduce(value):
    """A response without what varies: timings, counters of a build, random recall queries."""
    if isinstance(value, dict):
        omit = {
            "start_time",
            "finish_time",
            "last_write_at",
            "last_included_write_at",
            "created_at",
            "updated_at",
            "unindexed_rows",
            "unindexed_bytes",
            "ground_truth",
            "client_total_ms",
            "client_response_ms",
            "client_body_read_ms",
            "client_deserialize_ms",
            "client_compress_ms",
        }
        return {k: reduce(v) for k, v in value.items() if not k.endswith("_ms") and k not in omit}
    if isinstance(value, list):
        return [reduce(v) for v in value]
    if isinstance(value, str):
        return re.sub(r"\d{4}-\d\d-\d\dT[0-9:.]+Z", "{timestamp}", value)
    return value


def normalized(step):
    body = step["body"]
    if isinstance(body, dict) and body.get("status") == "finished" and "result" in body:
        obj = body["result"]
        if "error" in obj:
            return obj["error"].get("status_code"), reduce(obj["error"].get("detail"))
        return 200, reduce(obj["success"])
    return step["status"], reduce(body)


def diff(k):
    first = http[k]["steps"]
    last = method[k]["steps"]
    return [i for i, (a, b) in enumerate(zip(first, last), 1) if normalized(a) != normalized(b)] + list(
        range(min(len(first), len(last)) + 1, max(len(first), len(last)) + 1)
    )


review = []
with (out / "ledger.tsv").open() as f:
    rows = list(csv.DictReader(f, delimiter="\t"))
for row in rows:
    cid = row["case"]
    if not cid:
        continue
    result = method[cid]
    via = sorted(set(x["via"] for x in result["steps"]))
    st = cases[cid][1]["steps"]
    checks = sum(len(x.get("expect", {}).get("body", [])) for x in st)
    density = round(checks / len([r for r in rows if r["case"] == cid]), 3)
    review.append(
        (
            row["id"],
            cid,
            row["audit"],
            density,
            result["result"],
            ",".join(map(str, diff(cid))),
            ", ".join(via),
        )
    )
cols = "row case audit body_assertions_per_link method_outcome differing_steps transports"
write("second.tsv", cols, review)
selected = []
for letter in "WQFTVSDAK":
    choices = sorted(
        [
            x
            for x in review
            if x[0][0] == letter and x[2] == "done" and re.search(r"(typed|namespace|client)\.", x[-1])
        ],
        key=lambda x: x[3],
    )
    unique = {x[1] for x in choices}
    first = list({x[1]: x for x in choices[::-1]}.values())[::-1]
    pool = sorted(first, key=lambda x: x[3])
    thin = (pool + [x for x in choices if x not in pool])[:20]
    assert len(thin) == 20
    print(letter, len(unique), len(thin), sum(not x[5] for x in thin))
    selected += thin
write("thin.tsv", cols, selected)
print(Counter(a["result"] for a in method.values()))
print("mismatches", [(k, diff(k)[:6]) for k in method if diff(k)][:55])
print("changed", [k for k in method if method[k]["result"] == "changed"])
print(Counter(x["via"].split(".")[0] for a in method.values() for x in a["steps"]))
