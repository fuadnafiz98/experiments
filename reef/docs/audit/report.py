"""Reconcile evidence against the pinned map. Run as python -m docs.audit.report."""

import csv
import json
import re
from collections import Counter
from pathlib import Path

from compatibility import record

out = Path(__file__).parent


def read(name):
    return [json.loads(s) for s in (out / name).read_text().splitlines()]


def write(name, columns, rows):
    with (out / name).open("w") as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(columns.split())
        writer.writerows(rows)


areas = dict(
    zip(
        "WQFTVSDAK",
        [
            "Writes",
            "Queries",
            "Filters",
            "Full text",
            "Vector",
            "Schema",
            "Models and copies",
            "Service",
            "SDKs",
        ],
    )
)
rows = {}
for line_no, line in enumerate(record.API_MAP.read_text().splitlines(), 1):
    cells = [s.strip() for s in record._CELL_BORDER.split(line)[1:-1]]
    if len(cells) == 5 and re.fullmatch(r"[A-Z]\d+", cells[0]):
        rows[cells[0]] = [line_no, *cells[1:4]]
assert len(rows) == 1730
cases = {}
for path in json.loads(record.MANIFEST.read_text())["case_files"]:
    for case in json.loads((record.FOLDER / path).read_text()):
        for k in record.rows_of(case):
            assert k not in cases
            cases[k] = (path, case)


def replay(prefix):
    combined = [x for area in areas if area != "*" for x in read(f"{prefix}-{area}.jsonl")]
    assert len(combined) == 489
    return {x["id"]: x for x in combined}


http, sdk = replay("http"), replay("sdk")
assert len(cases) == 1372 and len(http) == len(sdk) == 489
assert all(x["result"] == cases[k][1]["classification"] for k, x in http.items())
assert {k for k, x in sdk.items() if x["result"] != http[k]["result"]} == {"A31", "W87", "W172", "V41"}
reasons = {}
for line in (record.FOLDER / "README.md").read_text().split("## Skipped rows")[1].splitlines():
    if m := re.match(r"^\| ([A-Z]\d+(?:, [A-Z]\d+)*) \| (.*) \|", line):
        for k in m[1].split(", "):
            reasons[k] = m[2]
assert set(rows) == set(cases) | set(reasons) | {k for k, v in rows.items() if v[-1] == "not applicable"}
supplement = {}


def add(keys, status, source, reason):
    for k in keys.split():
        assert k in rows
        supplement[k] = (status, source, reason)


ts = json.loads((out / "typescript.json").read_text())
for i in range(65, 81):
    k = f"K{i}"
    assert k in ts and "error" not in ts[k]
    add(k, "done", "typescript.json " + k, "TypeScript method and returned value recorded under this id")
assert ts["K65.yes"]["response"] and not ts["K65.no"]["response"]
assert [x["id"] for x in ts["K67"]["response"]["rows"]] == [1, 2, 3]
assert ts["K70"]["response"]["avg_recall"] == 1 and ts["K79"]["response"]["status"] == "finished"
add("K74", "partial", "typescript.json K74", "updateMetadata succeeds but encryption.sse is false")
add("Q192", "done", "challenge.jsonl keep_alive", "Two requests on one TCP connection")
add("Q202", "done", "challenge.jsonl warm", "Warm hint caused measured cache growth before first query")
add("S249 A67", "done", "challenge.jsonl pinned", "Concurrent queries hit 429 with Retry-After 1")
add(
    "Q95 A112",
    "partial",
    "stress.jsonl admission + challenge.jsonl pinned=false",
    "Eight successful scans out of 30 per pass. Global cap reached.",
)
add("W10 A132", "done", "stress.jsonl durability", "One SIGKILL and restart preserved count and sum")
add(
    "W169 W170 A29 A32 A33",
    "done",
    "stress.jsonl poll",
    "running with progress and progress_percent 0, later finished",
)
add(
    "Q150 V76 A138 A139",
    "done",
    "stress.jsonl shard snapshots",
    "100 consistent read pairs across four shards during writes",
)
add(
    "A136 A147",
    "done",
    "stress.jsonl conditional writers",
    "One winner among eight matching preconditions",
)
add("A163", "missing", "stress.jsonl cleartext marker", "Marker visible on default storage")
add(
    "A184",
    "partial",
    "stress.jsonl cleartext marker + storage.jsonl",
    "Default storage exposed marker. Explicit customer key supported.",
)
add(
    "A183",
    "missing",
    "wire.ndjson seed",
    "Direct HTTP listener accepts unencrypted requests. No TLS proxy in scope.",
)
add(
    "W89 Q206 V95 D3",
    "partial",
    "stress.jsonl branch + challenge.jsonl branch_ms",
    "Branch median went from 8.9 ms to 1019 ms with size",
)
add(
    "V5 A114",
    "partial",
    "stress.jsonl ANN",
    "112 of 200 reference neighbors recovered. Both clients agreed.",
)
add("A19", "partial", "wire.ndjson gzip and deflate", "Gzip returns rows, deflate rejected with 400")
add(
    "F98",
    "partial",
    "limits.jsonl ContainsTokenSequence",
    "Right id, candidates plan reports 5001 examined for 1 match. Counter alone does not establish physical reads.",
)
add(
    "W113 W114 D26 K11 A165",
    "partial",
    "storage.jsonl create and copy",
    "Local aliases matching both documented names work. No cloud integration tested.",
)
add(
    "A171",
    "partial",
    "storage.jsonl timing",
    "Same selective equality uses scan with local keys and candidates without",
)
add(
    "A172",
    "partial",
    "storage.jsonl removed while running",
    "Reads continue until restart, then 503. Restoration succeeds.",
)
add(
    "A173",
    "missing",
    "storage.jsonl write after local replacement",
    "New write still readable with original key following local replacement",
)
add(
    "A79",
    "done",
    "storage.jsonl restart without first alias",
    "Local unavailable key yielded 503 Namespace key unavailable",
)
assert len(read("providers.jsonl")) == 576
modelids = [f"D{i}" for i in [*range(94, 120), *range(156, 162)]]
add(
    " ".join(modelids) + " W106 Q18 Q98 Q99 Q217 T156 V8 S90 K41 D55 D142 A243 A245 A251 A258",
    "partial",
    "model-options.tsv + providers.jsonl",
    "Unknown model without configuration. Forwards to local double when configured. Quality untested.",
)
add(
    "D127",
    "partial",
    "providers.jsonl upstream",
    "Provider receives red and blue unchanged without input_type or prefix",
)
add("D58", "partial", "model-options.tsv", "Supports f16 and f32, rejects all listed i8 configurations")
add("K26", "partial", "http-S.jsonl S171", "Metadata works but updated_at absent in pinning.status")
add(
    "Q19 Q20 T157",
    "partial",
    "examples.jsonl kNN model, query model and hybrid",
    "Embedded queries and hybrid results with a configured model double. Default server rejects the name.",
)
add(
    "D155",
    "partial",
    "examples.jsonl concurrent model names",
    "Same server accepts cohere/rerank-v3.5 but rejects voyage/rerank-3",
)
add(
    "Q187",
    "partial",
    "examples.jsonl explain empty",
    "Empty schema-only namespace returns an ordered-walk plan",
)
add(
    "S49 V26",
    "partial",
    "examples.jsonl late",
    "Scan for late ANN at both 100 and 10000 rows. Scores 0 and 1 match exact kNN.",
)
add(
    "V27 V29 V30 V31 V32",
    "done",
    "examples.jsonl dimension check and late",
    "Two query vectors give distances 0 then 1 for both exact and approximate methods. Invalid dimensionality refused.",
)
add(
    "V2 V11 V12 V13",
    "done",
    "examples.jsonl adapter + V1",
    "Filtered cosine search swaps reset-en for reset-es, projects fields and limits results to one. See also replay.",
)
add(
    "K29",
    "partial",
    "examples.jsonl pinning",
    "Reports replicas up through 8, 9 refused. Local API cap only, no distributed requirement.",
)
add(
    "D5",
    "partial",
    "examples.jsonl footprint",
    "Database family grew by 1490944 bytes for branch vs 9637888 for copy. File growth is indirect evidence only.",
)
add(
    "S165",
    "done",
    "http-S.jsonl S142 steps 6-9",
    "Updating before and after read. Returned ids 19998 through 20000 while 19880 rows remained unindexed.",
)
add(
    "A69",
    "partial",
    "stress.jsonl admission",
    "429 in the concurrent run. Elapsed includes transport and scheduling, not a pure queue timer.",
)
add(
    "A71",
    "partial",
    "challenge.jsonl pinned",
    "20 of 30 pinned requests received 429 from the server limit",
)
add(
    "A38",
    "unresolved",
    "examples.jsonl surface",
    "GET /openapi.json returned 404 but api-overview:257 points to GitHub. It specifies no server route.",
)
add(
    "S140 S141",
    "unresolved",
    "http-S.jsonl S142 steps 6-9",
    "Queries during updating succeeded. schema:1120 says can return HTTP 409, so this cannot establish absence.",
)
add(
    "Q193",
    "unresolved",
    "examples.jsonl query model",
    "embedding_ms observed. Real provider latency outside scope.",
)
add(
    "Q168",
    "unresolved",
    "http-S.jsonl S147",
    "Schema readable. Cannot observe what Parallel selects from it.",
)
add(
    "V4",
    "unresolved",
    "http-V.jsonl V4 + monitor.jsonl",
    "An incremental query and vector-probe plan cannot prove SPFresh. Reef documents IVF.",
)

changes = []


def amend(keys, status, ref, request, answer, quote):
    """Change verdicts, with a concrete source and a reason separate from the old verdict."""
    for k in keys.split():
        assert rows[k][-1] != status
        changes.append((k, rows[k][-1], status, request, answer, quote, ref))
        add(k, status, supplement.get(k, ("", ref))[1], answer)


conflict = "documentation conflict"
amend(
    "W6 W196 Q207 A101",
    conflict,
    "write:19, ingestion:30, performance:120, limits:29, errors:167",
    "POST write padded to 512000000, 512000001, 536870912 and 536870913 bytes",
    "limits.jsonl 200, then three 400 Request exceeds 512000000 bytes",
    "“up to 512 MB” and “maximum of 512MB” vs “Max upsert batch request size | 512 MiB”",
)
amend(
    "S100 A121",
    conflict,
    "schema:545, limits:44",
    "upsert attribute named é repeated 64 or 65 times",
    "boundaries.jsonl 128 bytes accepted, 130 rejected",
    "“can be up to 128 characters long” vs “Max attribute name length[^limits-note-21] | 128 bytes”",
)
amend(
    "W117 K12",
    conflict,
    "write:536, encryption:79",
    "POST existing default namespace with customer-managed encryption and one row",
    "storage.jsonl 400 Set layout on creation or copy into a new namespace. Unchanged settings accepted.",
    "“data written prior to this upsert will be unaffected” vs “cannot be changed after the first upsert”",
)
amend(
    "W152",
    conflict,
    "write:2032, query:44",
    "POST query limit 10 include_attributes true",
    "400 Specify exactly one of rank_by and aggregate_by. Settled refusal.",
    "“results = ns.query(limit=10, include_attributes=True)” vs “required unless aggregate_by is set”",
)
amend(
    "S175",
    conflict,
    "metadata:5,25,36,78,200,222-227",
    "GET v2 metadata after writing two rows",
    "S175 step 3 approx_row_count 2, approx_logical_bytes 36, mode default. v1 uses old names.",
    '“approx_logical_bytes”, “approx_row_count”, “"mode": "default"” vs “"approx_size_bytes": 4398046511104”, “"approx_num_rows": 720”, “"sse": true”',
)
amend(
    "S226",
    conflict,
    "warm-cache:40,45",
    "GET hint_cache_warm twice",
    "stress.jsonl both 202 cache warm hint accepted",
    "“Says whether turbopuffer started warming the cache or it was already warming.” vs “cache warm hint accepted”",
)
amend(
    "K38",
    conflict,
    "query:564-565, TypeScript internal/custom/vectors.d.ts",
    "POST query vector_encoding base64 for f16 and i8",
    "wire.ndjson f16-read and i8-read return four bytes per component. Settled wire encoding.",
    "“little-endian float32 binary format, regardless of the schema’s element type” vs “in the vector’s own type”",
)
amend(
    "W160",
    "partial",
    "write:3642",
    "POST /v2/namespaces/dest/async copy_from_namespace plus sharding.num_shards=2 or encryption.mode=default",
    "boundaries.jsonl 202 with token for both. stress.jsonl 50000 rows copied with sharding.",
    "“request body contains only `copy_from_namespace`”",
)
amend(
    "K74",
    "partial",
    "update-metadata:85",
    "updateMetadata({read_only:false,pinning:null})",
    "typescript.json K74 returned encryption.sse=false",
    '“Default server-side encryption: `{"sse": true}`”',
)
for k, line, req, res, quote in [
    (
        "A45",
        52,
        "Q142 step 2 ANN 3 dimensions vs 2",
        "400 query vector dimension does not match schema",
        "Invalid query dimensions! Query has dimensions=768, but index has dimensions=1536",
    ),
    (
        "A51",
        85,
        "A1 step 1 GET with invalid key",
        "401 Invalid API key",
        "You are not authorized to perform this action; is your API key correct and active?",
    ),
    (
        "A54",
        111,
        "A10 step 9 write as reader",
        "403 write permission required",
        "Your API key does not have permission to perform this action.",
    ),
    (
        "A55",
        119,
        "A10 step 8 list as reader",
        "403 List permission required",
        "Your API key does not have permission to list namespaces.",
    ),
    (
        "A56",
        129,
        "POST query on docs-example",
        "404 Namespace docs-example not found",
        "namespace 'docs-example' was not found",
    ),
    (
        "A58",
        129,
        "GET metadata on docs-example",
        "404 Namespace docs-example not found",
        "namespace 'docs-example' was not found",
    ),
    (
        "A76",
        274,
        "A76 embed with provider returning 500",
        "502 Model request failed: the embedding provider answered 500",
        "Internal network error, please retry. If this keeps happening, please contact support",
    ),
    (
        "A42",
        277,
        "A77 provider failure, A42 throttled write",
        "502 no Retry-After, 429 Retry-After 1",
        "Provider errors include a `Retry-After` header.",
    ),
]:
    amend(k, "partial", f"errors:{line}", req, res, quote)
na = "not applicable"
for keys, ref, req, res, quote in [
    (
        "Q3",
        "query:9-10",
        "None, hosted timing",
        "Outside single instance scope",
        "warm (10M docs): p50=14ms, p90=17ms, p99=27ms",
    ),
    (
        "Q4",
        "query:13-14",
        "None, hosted timing",
        "Outside single instance scope",
        "warm (1M docs): p50=13ms, p90=18ms, p99=29ms",
    ),
    (
        "D19",
        "backups:3-7",
        "D19 copy source_region aws-us-east-1",
        "400 Copy source region must match the configured local region. Cross-region excluded.",
        "Cross-region backups",
    ),
    (
        "D27",
        "backups:46-47",
        "None, cross-region copy",
        "Excluded by scope. Local encrypted copy measured separately in D26.",
        "Specifying an encryption key is mandatory if the source namespace has CMEK encryption enabled.",
    ),
    (
        "S184 A113",
        "update-metadata:25, limits:38",
        "None, replica fleet",
        "No replicated nodes in scope. Pinning syntax retained separately.",
        "Each replica runs on its own reserved node",
    ),
    (
        "A232",
        "roadmap:17",
        "None, future feature",
        "Unreleased roadmap item",
        "manual resharding, automatic resharding",
    ),
    (
        "A233",
        "roadmap:19",
        "None, future feature",
        "Unreleased roadmap item",
        "Easy embedding model migrations",
    ),
    ("A234", "roadmap:20", "None, future feature", "Unreleased roadmap item", "Nested attributes"),
]:
    amend(keys, na, ref, req, res, quote)
amend(
    "A67",
    "partial",
    "errors:206",
    "30 Glob scans on one namespace",
    "stress.jsonl 429 Server query concurrency limit reached, Retry-After 1",
    "Too many concurrent queries to a single namespace.",
)
amend(
    "A43",
    "partial",
    "errors:33-35",
    "A43 SDK write against throttled server plus A60 expiring query",
    "Write retries observed, 503 timeout carries a no-retry instruction in case A60",
    "They retry `408`, `409`, `429`, and `5xx` responses and connection errors",
)
amend(
    "S137",
    conflict,
    "schema:1105, Python types/attribute_schema_drop_param.py:16, TypeScript resources/namespaces.d.ts:211",
    "POST write schema={a:{drop:true}}, then restore type and read both ids",
    "mutation.jsonl HTTP and typed success rows_affected=0. Both values removed and absent after restoring type.",
    "“You can’t change other index settings or attribute types, or delete attributes, in place.” vs “drop: Required[bool]” and “drop: boolean”",
)
amend(
    "V6",
    "partial",
    "concepts:202, vector:14",
    "10000 ANN requests on a 4000-row namespace. REEF_ANN_PROBES=2. Sampling left at default.",
    "monitor.jsonl 9 measured, 0 dropped or failed, 0.09% sampled",
    "automatically measures recall on 1% of live query traffic",
)
amend(
    "F106",
    "partial",
    "filtering:570-574, concepts:202-203",
    "ANN top_k=10 and bucket Lt 1, 10, 50, 100 on 100001 normalized vectors",
    "monitor.jsonl 20 queries each, mean recall 100%, 53%, 64%, 56%. Both clients agreed.",
    "which keeps recall high. / aims for 90-95% recall@10 for all queries, including filtered queries.",
)
write("differences.tsv", "row map audit request observed quotation reference", changes)
ledger = []
stats = {a: Counter() for a in areas}
for k, (line, title, ref, original) in rows.items():
    path = cid = summary = second = source = ""
    live = False
    if k in cases:
        path, case = cases[k]
        cid = case["id"]
        status = http[cid]["result"]
        second = sdk[cid]["result"]
        summary = case.get("difference") or case["title"]
        live = True
        tier = "primary" if k == cid else "shared"
        source = f"http-{cid[0]}.jsonl + sdk-{cid[0]}.jsonl + method-{cid[0]}.jsonl"
    elif original == na:
        status = na
        tier = "scope"
        summary = "Existing scope exclusion. No hosted account."
    else:
        status = "unresolved"
        tier = "no case"
        summary = reasons[k]
    if k in supplement:
        status, src, summary = supplement[k]
        source = " + ".join(filter(None, [source, src]))
        if status != na:
            live = True
            tier = "additional"
    if k in ("S196", "V60"):
        status = "unresolved"
        summary = "Inference without a documented expected response. See review."
    if k == "S196":
        live = True
        source = "http-S.jsonl S175 step 2"
        tier = "shared"
    if k in ("W5", "A6"):
        summary = "Conditional and filter writes excluded by decision. return_affected_ids also denied to write-only role."
    if status not in [original, "unresolved"]:
        assert any(z[0] == k for z in changes), k
    if status == "done":
        assert live
    ledger.append((k, line, title, original, status, tier, source, cid, path, second, summary, ref))
    s = stats[k[0]]
    s[status] += 1
    s["live" if live else "read"] += 1
    s["shared"] += int(tier == "shared" and status == "done")
    s["direct_done"] += int(status == "done" and tier != "shared")
    s["sdk_again"] += int(
        status == "done"
        and second == "done"
        and any(step["via"].startswith(("sdk.", "namespace.", "client.")) for step in sdk[cid]["steps"])
    )
write(
    "ledger.tsv",
    "id map_line item map audit evidence source case case_file sdk_replay reason reference",
    ledger,
)
with (out / "counts.md").open("w") as f:

    def say(*fields):
        print("|", " | ".join(map(str, fields)), "|", file=f)

    print("# Pinned checklist evidence, including shared cases\n", file=f)
    print(
        "Shared cases give provisional classifications. The direct column excludes done rows supported only by another case. Percentages include unresolved and conflict rows in the denominator and exclude only N/A. No row without a live case or additional measurement earns done. See [method and exceptions](README.md).\n",
        file=f,
    )
    say(
        "Area",
        "Rows",
        "Done",
        "Partial",
        "Missing",
        "N/A",
        "Conflict",
        "Unresolved",
        "Done / applicable",
        "Direct done",
        "Live links",
        "Read only",
        "SDK replay done",
    )
    say(*(["---"] * 13))
    areas["*"] = "Total"
    stats["*"] = sum(stats.values(), Counter())
    for a, s in stats.items():
        n = s["live"] + s["read"]
        assert s["done"] + s["partial"] + s["missing"] + s[na] + s[conflict] + s["unresolved"] == n
        say(
            areas[a],
            n,
            s["done"],
            s["partial"],
            s["missing"],
            s[na],
            s[conflict],
            s["unresolved"],
            f"{100 * s['done'] / (n - s[na]):.1f}%",
            s["direct_done"],
            s["live"],
            s["read"],
            s["sdk_again"],
        )
print(stats["*"], len(changes), "changes")
