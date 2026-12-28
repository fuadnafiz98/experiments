"""Validate saved evidence independently of rerunning servers. No network or SDK required."""

import csv
import json
from pathlib import Path
from statistics import mean

out = Path(__file__).parent


def read(file):
    return [json.loads(s) for s in (out / file).read_text().splitlines()]


def records(file):
    with (out / file).open() as f:
        return list(csv.DictReader(f, delimiter="\t"))


ledger = records("ledger.tsv")
assert len(ledger) == len(set(x["id"] for x in ledger)) == 1730
assert {x["id"] for x in ledger if x["audit"] != x["map"] and x["audit"] != "unresolved"} == {
    x["row"] for x in records("differences.tsv")
}
assert len(records("thin.tsv")) == 180
assert len(records("declarations.tsv")) == 2392
assert len(records("pages.tsv")) == 57
assert all(x["case"] or x["source"] for x in ledger if x["audit"] == "done")
for prefix in ["http", "sdk", "method"]:
    logged = [row for file in sorted(out.glob(prefix + "-?.jsonl")) for row in read(file)]
    assert len(logged) == len({r["id"] for r in logged}) == 489
    assert all(r["steps"] and r["result"] != "failed" for r in logged)
measurements = read("monitor.jsonl")
for ratio in (1, 10, 50, 100):
    eligible = [r for r in measurements if r.get("ratio") == ratio]
    assert len(eligible) == 20
    for r in eligible:
        assert r["raw"] == r["typed"] and len(set(r["raw"])) == 10
        assert all(i % 100 < ratio for i in r["raw"])
        assert r["recall"] == len(set(r["raw"]) & set(r["expected"])) / 10
    print("filter", ratio, "percent", mean(r["recall"] for r in eligible))
stress = read("stress.jsonl")
ann = [r for r in stress if r["test"] == "ANN"]
assert len(ann) == 20
assert all(
    r["actual"] == r["sdk"] and r["score"] == len(set(r["expected"]) & set(r["actual"])) / 10
    for r in ann
)
print("unfiltered", mean(r["score"] for r in ann))
for s in stress:
    if s["test"] == "shard snapshots":
        assert sum(s["observations"].values()) == 100 and s["writes"] == {"200": 50}
    if s["test"] == "conditional writers":
        assert sorted(s["results"]) == [[200, 0]] * 7 + [[200, 1]]
    if s["test"].startswith("durability"):
        assert s["s"] == sum(range(50000)) and s["n"] == 50000
checks = read("challenge.jsonl")
arithmetic = [r for r in checks if "expr" in r]
assert len(arithmetic) == 130 and all(r["http"] == r["typed"] == r["expected"] for r in arithmetic)
for r in checks:
    if "target" in r:
        assert r["typed"] == r["http"]
        assert all(abs(r["http"][k] / v - 1) <= r["bound"] for k, v in r["target"].items())
for mode in ["wire", "typed"]:
    data = {s["test"]: s for s in read("mutation.jsonl") if s.get("mode") == mode}
    assert data["before"]["rows"] == data["after invalid"]["rows"] == data["branch"]["rows"]
    assert data["drop"]["answer"]["rows_affected"] == 0
    assert (
        data["after drop"]["rows"]
        == data["after re-adding type"]["rows"]
        == [{"id": 1, "b": 1}, {"id": 2, "b": 2}]
    )
    assert data["after drop"]["typed"] == data["after drop"]["rows"]
assert [r["code"] for r in read("limits.jsonl")[:7]] == [200] + [400] * 6
assert len(read("providers.jsonl")) == 576
assert len(records("model-options.tsv")) == 288
print("Saved evidence checks passed")
