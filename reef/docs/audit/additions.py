"""Additional documented clauses and example checks. These are outside the map denominator."""

import csv
from statistics import mean

from docs.audit.report import out, read, write

items = []


def add(ref, feature, status, evidence):
    items.append((f"X{len(items) + 1}", ref, feature, status, evidence))


samples = read("monitor.jsonl")
for ratio in (1, 10, 50, 100):
    values = [a for a in samples if a.get("ratio") == ratio]
    assert len(values) == 20 and all(
        a["raw"] == a["typed"] and all(i % 100 < ratio for i in a["raw"]) for a in values
    )
    print("eligible", ratio, mean(a["recall"] for a in values))
last = samples[-1]
assert last["completed"] == 10000
measured = next(s.split()[-1] for s in last["metrics"] if 'result="measured"' in s)
add(
    "concepts:202",
    "Automatic recall measurement on 1% of live traffic",
    "partial",
    f"monitor.jsonl measured {measured} of 10000 eligible ANN queries with probes forced and default sampling",
)
add(
    "concepts:202-203",
    "90–95% target specifically for filtered queries",
    "partial",
    "monitor.jsonl bucket Lt 10, mean top-10 overlap 53%. Also see F106.",
)
for feature in ["Exponential histogram", "At most 160 buckets", "Maximum scale 20"]:
    add(
        "query:406",
        "ApproxPercentile " + feature,
        "unresolved",
        "challenge.jsonl HTTP and typed estimates on 3 datasets. Algorithm cannot be determined from those values.",
    )
for feature in [
    "WAL grouping up to one second",
    "Concurrent writes automatically combined into one WAL entry",
]:
    add(
        "concepts:258-259",
        feature,
        "unresolved",
        "stress.jsonl measures consistency. WAL grouping is not observable in responses.",
    )
add(
    "concepts:261-262",
    "Acknowledged data in a new object storage file",
    "not applicable",
    "Hosted storage topology",
)
for limit, value in zip(("p50", "p90", "p99"), (46, 61, 185)):
    add(
        "quickstart:5-8",
        f"100B vector search {limit} {value} ms",
        "not applicable",
        "Hosted hardware and scale",
    )
for language, version in [
    ("Python", "3.5.0"),
    ("TypeScript", "2.16.0"),
    ("Go", "2.12.0"),
    ("Java", "2.16.0"),
    ("C#", "0.16.0"),
    ("Ruby", "2.13.0"),
    ("Rust", "0.3.0"),
]:
    add(
        "query:171",
        f"{language} order_by first supported in {version}",
        "not applicable",
        "Client release history. Current calls covered separately by W153, Q23 and K67.",
    )
add("query:171", "Python 3.5.0 requires Python 3.11+", "not applicable", "Client runtime requirement")
for feature in ["Python NumPy encoding since 3.4.0", "TypeScript typed array encoding since 2.15.0"]:
    add(
        "schema:578-581",
        feature,
        "not applicable",
        "SDK version history. See S113 and K66 for current calls.",
    )
adapter = [x for x in read("examples.jsonl") if x["test"] == "adapter"]
for x, ids in zip(adapter, [["reset-en"], ["reset-es"], ["reset-en"], [], ["reset-en"]], strict=True):
    assert [row["id"] for row in x["raw"]["rows"]] == ids == [row["id"] for row in x["typed"]["rows"]]
for i, feature in enumerate(
    [
        "Unfiltered closest id reset-en",
        "Filtered language es selects reset-es",
        "Metadata edition stored as top-level attribute",
        "Filtering id does not match metadata id",
        "Filtering _meta_id matches metadata id",
    ]
):
    x = adapter[i]
    add(
        "mastra:59-97" if i < 2 else "langchain:65-80",
        feature,
        "done",
        "examples.jsonl adapter " + str(i + 1) + " returns " + str(x["raw"]["rows"]),
    )
for i, feature in enumerate(["Cosine score 0", "Cosine score about 0.2"]):
    score = adapter[i]["raw"]["rows"][0]["$dist"]
    assert abs(score - 0.2 * i) < 1e-6
    add("mastra:95-97", feature, "done", f"examples.jsonl adapter {i + 1} distance {score}")
for feature in [
    "createIndex records settings on store instance",
    "createIndex does not create remote namespace",
    "Re-register settings on a new store instance",
    "cosine maps to cosine_distance",
    "euclidean maps to euclidean_squared",
    "dotproduct unsupported",
]:
    add("mastra:47-54", feature, "not applicable", "Third-party adapter behavior")
for key in ["id", "vector", "content", "$dist"]:
    add(
        "langchain:77-80",
        f"Adapter prefixes reserved metadata key {key} with _meta_",
        "not applicable",
        "Third-party transformation. Server side _meta_id tested separately.",
    )
for feature in [
    "Python page_content maps to content",
    "TypeScript pageContent maps to content",
    "Adapters may return empty text for body instead of content",
    "Document ID maps to id",
    "Embedding maps to vector",
]:
    add("langchain:65-75", feature, "not applicable", "Adapter transformation")
for method, limits in [
    ("Search", ["default 10", "max 100"]),
    ("List", ["default 10", "max 100", "limit + offset up to 10000", "up to 8 sort keys"]),
    (
        "Aggregate",
        [
            "default 100",
            "max 1000",
            "limit + offset up to 10000",
            "up to 8 functions",
            "up to 8 group keys",
        ],
    ),
]:
    for condition in limits:
        add(
            "parallel:157-159",
            method + " " + condition,
            "not applicable",
            "Parallel connector limit. Q167 combines several limits. No connector used.",
        )
for option in [
    "query-only native embeddings",
    "client-generated vectors",
    "reranking",
    "weighted BM25",
    "filter boosting",
    "custom rank_by",
    "pre_tokenized_array",
    "limit.per",
    "raw vectors",
    "bytes",
]:
    add(
        "parallel:168-179",
        "Connector excludes " + option,
        "not applicable",
        "Connector-only behavior grouped by Q177",
    )
write("additions.tsv", "id reference feature status evidence", items)
with (out / "model-options.tsv").open() as f:
    opts = list(csv.DictReader(f, delimiter="\t"))
assert len(opts) == 288 and sum(x["status"] == "missing" for x in opts) == 52
print("additional clauses", len(items))
