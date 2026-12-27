# Reef HTTP compatibility audit at b0f1ad8

## Data loss and wrong answers

* **S137 is destructive.** After writing two rows with values `red` and `blue`, `POST /v2/namespaces/fields` with `{"schema":{"a":{"drop":true}}}` returned 200 and `rows_affected: 0`. Both values disappeared from reads, even after re-adding the string type. The earlier branch retained both. An invalid two-row upsert left the source unchanged. See [both HTTP and typed runs](mutation.jsonl). This required an explicit drop request. The [schema guide](https://turbopuffer.com/docs/schema.md) says “You can't change other index settings or attribute types, or delete attributes, in place.” Both SDKs declare a drop parameter. Treat a schema drop as destructive regardless of the count. I found no evidence of spontaneous loss.
* **V5, F106 and A114 miss true nearest neighbors.** The default index returned 112 of 200 reference positions for 20 top-10 queries. With the filter `["bucket","Lt",10]` it returned 106 of 200. Both clients agreed on the IDs. This is a quality risk in approximate search. It does not show that exact kNN gave the wrong answer. See [unfiltered](stress.jsonl) and [filtered](monitor.jsonl) results.
* **T77 can return a hit with no highlight.** On “raise max_tokens first”, a BM25 search for `max_tokens` returned id 1 and score 0.28768 with an empty word-fragment array. T98, T99, T135 and T137 returned no hits for 人民 in 中华人民共和国, 空港 in 関西国際空港, German drei and folded bar in ƀar respectively. These are reproducible retrieval risks. The pages do not supply a complete dictionary or language-specific expected output for those words. See [HTTP](http-T.jsonl) and [named methods](method-T.jsonl).
* **A152 has matching permission-filtered IDs and different scores.** The example returns 3 and 4 with 0.9686553 and 0.6209813. Reef returned 3 and 4 with 0.3767798 and 0.3074574. Changing corpus state could affect scores. No permission leak was observed in this case.
* **V38 gives a misleading error.** Sampling with a vector column named `other` returned 400 “No vectors to sample”. With an explicit rank expression the same data was searchable. See [the two-column-name control](boundaries.jsonl).

The [prioritized work list](priorities.tsv) groups all 166 measured partial and missing rows by cause and effort. The destructive schema discrepancy is separate because the references disagree. High-value work includes monitoring and improving recall on customer-shaped data, testing language-specific retrieval, protecting storage, and fixing retry signals. Effort estimates are relative and assume one instance.

## How much evidence exists

This is a **partial independent audit** of the pinned checklist. The [counts by area](counts.md) include provisional shared cases. There are 1,495 rows linked to a live exchange or measurement and 235 with document or scope review only. They are overlapping claims, not 1,495 independent tests. Of the 1,307 provisional done rows, 416 are primary cases, 42 have additional evidence and 849 rely on another case. A fixture verdict may cover only one part of a shared claim. In particular a returned ID does not establish a physical query plan, and a sampled successful response does not establish a universal guarantee.

The 82.8% figure is 1,307 divided by 1,578 on the existing checklist only. It includes all 92 unresolved rows and 13 conflicts in the denominator. It cannot certify coverage of the entire current API. No row was credited solely from reading server code. The older 1,313/1,587 report was for an earlier revision. At this commit the [map](../API-MAP.md) itself says 1,349/1,587.

* [Ledger](ledger.tsv) contains all 1,730 IDs, original line and verdict, provisional audit status, source, transport, fixture and reason. A case file is relative to [compatibility](../../compatibility). Join the case ID and step to that file for exact input, setup and assertions. `also_shows` links are weaker than a row-specific assertion. Unresolved means no defensible verdict. It is not a finding of product failure.
* [Differences](differences.tsv) lists all 36 affirmative changes with the request, response, and documentation extracts. Fourteen are partial, 13 are documentation conflicts and nine are exclusions. References such as `query:406` are one-based Markdown line numbers at the [captured URLs](pages.tsv). Error samples are compared literally at the user's request. The errors page also says “Don't parse it”. Wording differences have lower priority than wrong statuses, wrong results or missing headers.
* [Additional clauses](additions.tsv) separates 64 extra or previously grouped points, including adapter examples. Only the server parts of those examples were called. [Model options](model-options.tsv) expands named-model rows into individual default or dimension and precision combinations. These tables overlap the map. Adding their counts together would inflate coverage.
* [Pages](pages.tsv) lists every Markdown URL fetched from [llms.txt](https://turbopuffer.com/llms.txt), hashes, line counts and links from map rows. Twenty pages lack a direct map link. All 57 pages, including code blocks, were processed across 35,141 lines. [Locations](locations.tsv) indexes source lines and candidate names. A dash means no name extracted. It includes snippets from non-target languages and does not by itself identify requirements. I did not finish a human semantic review of every line or establish that all new or obsolete items have been identified.
* [SDK declarations](declarations.tsv) includes 2,392 source declarations across Python 3.5.1 and TypeScript 2.16.0, including parameters, aliases, fields, option literals, overloads and support classes. This syntax inventory does not guarantee every re-export, inherited member or nested union was resolved. Some client utilities have no HTTP counterpart. [TypeScript results](typescript.json) cover K65–K80 and helpers. Python has wider replay coverage. I did not call every parameter through both SDKs.

## Second pass

The pinned Python 3.12 environment used the development requirements including SDK 3.5.0. Its runner printed **489 cases, 0 not as recorded, 0 pending**. Known gaps count as recorded. Replays ran with Python SDK 3.5.1 against fresh SQLite files and Uvicorn, with the settings of each fixture. Some fixtures use a configured rate, model double or deadline. Independent experiments used the documented application factory on loopback port 8900 without legacy schema mode. No hosted account, paid key or real inference endpoint was used.

1. `http-*.jsonl` contains 489 Uvicorn cases. All matched their recorded behavior, including 57 partial and six missing. Existing SDK steps called the SDK. Captured bodies are abbreviated. Sensitive headers, cursors and operation identifiers are omitted. The full response was available to the assertion runner.
2. `sdk-*.jsonl` used the Python SDK request interface for JSON, preserving the existing typed cases. Four cases (A31, W87, W172, V41) changed because the SDK polled an async operation automatically. Invalid or pre-serialized requests stayed on HTTP.
3. `method-*.jsonl` ran all cases again, preferring named SDK methods. There were 1,863 converted typed steps, 178 original client or namespace calls, 60 generic SDK requests, seven HTTP fallbacks, seven stand-in inspections and a vector helper. These are recorded steps, not physical request counts. The harness captures the final wire response for converted steps. The typed return value may have unwrapped it. Fifteen cases differed from their fixture checks. See [the comparison](second.tsv) and [the thin sample](thin.tsv). The sample selects 20 done links per area by fewest body assertions per associated row, favoring different cases. The script compares abbreviated bodies, skipping timing and random ground truth. This challenges transport differences but cannot independently establish every documented meaning.

The changed method cases involve async copy or recall envelopes. A5, F106, V38, V52, V53, V37, V49 and V4 put the recall fields or error inside a finished operation. S142, W72 and W73 also end in a copy operation response. A31, W87, W172 and V41 lost the intermediate 202. The secondary comparison additionally flags variable metrics text, missing copy performance fields and different standalone-copy validation wording. These are retained in the logs. They do not represent 15 new independent defects.

## Other measurements

* The vector corpus uses 100,001 normalized Gaussian float32 vectors of 64 dimensions with seed 108. Twenty in-corpus queries use indices spaced 4,001 apart. NumPy sorts exact dot products over the eligible IDs. When 1%, 10%, 50% and 100% were eligible, recall@10 averaged 100%, 53%, 64% and 56%. The corpus is synthetic and small in query count. On a separate 4,000-vector index forced to probe two clusters, default monitoring measured nine of 10,000 eligible queries with zero drops or failures. [Concepts](https://turbopuffer.com/docs/concepts.md) says 1%.
* The [arithmetic challenge](challenge.jsonl) matched 130 reference results on both transports, including signed limits, overflow, integer division and nulls. The percentile error check held for three distributions. Responses cannot establish histogram internals. [Boundary cases](boundaries.jsonl) also cover 64-bit comparisons, empty arrays through copy, branching and patch, cast ties, and repeated sharding. The earlier empty-array loss did not reproduce here.
* [Concurrency](stress.jsonl) measured 100 consistent paired reads during 50 batch writes across four shards. One of eight conditional writers won. A forced process kill and restart preserved 50,000 rows and sum 1,249,975,000. These observations cover one schedule and one process crash. They give no guarantee against disk failure. Of 30 simultaneous unpinned scans, eight succeeded in each load run. The others got 429. Pinning one local replica still gave 20 of 30 requests a 429.
* Branch medians for three runs each at 10, 10,000 and 50,000 rows were 8.9, 228.2 and 1,019 ms. [File growth](examples.jsonl) on another 2,000-row corpus was smaller for branch than copy. File sizes include SQLite journaling and cannot establish how each block is shared.
* [Storage](storage.jsonl) used ephemeral local keys. Removing the key while running left reads available. After a restart, the affected namespace returned 503 and its neighbor stayed readable. Restoring the original key restored reads. The same selective filter took median 6.25 ms in plain storage and 33.09 or 48.27 ms with local keys, over five requests per setting. The default scratch database contained a readable marker. TLS termination and volume encryption supplied by an operator were outside the deployment tested.
* [Provider tests](providers.jsonl) used all 26 named embedding models and six rerankers as aliases. Each unconfigured name was refused. Configured doubles passed 230 embedding selections and six ranking selections on each transport. All 52 i8 selections were refused. The double verifies forwarding and response handling only. It cannot certify quality, model-specific prompt correctness, token counts, provider limits or cloud availability.
* [Batch limits](limits.jsonl) accepted an exactly 512,000,000-byte padded valid request and rejected 512,000,001 and 536,870,912 bytes with 400. The typed oversized requests used extra padding and recorded actual Content-Length. [Timeout experiment](retries.jsonl) shows a 503 with `x-should-retry: false` and one SDK attempt. The provider 502 lacks Retry-After.
* The four settled decisions stand. Rankless non-aggregate refusal and float32 base64 remain documented conflicts only. Conditional and filter write restrictions are excluded from the permission gap. W5 and A6 still cover returned IDs. Cross-region copy, multi-region hosting and distributed replication are excluded. Local pinning settings and response shapes are measured separately.

## Unresolved and stale claims

Filter the ledger on `unresolved` for reasons per row, including 19 previously done claims. V60 infers a successful empty-namespace response from billing language. S196 infers a v1 GET contract from a PATCH page. A38 describes a GitHub specification without requiring the server to serve it. Q168 measures schema availability without testing the connector's choices. V4 names SPFresh while Reef documents IVF. S140 and S141 describe a possible 409, so observing successful reads during reindexing does not establish a defect. A232–A234 are roadmap plans. No blanket absence claim is justified by a page not linking to an existing row.

Remaining checks include the five-million-row cutoff, hour-long expiry, large indexing backlogs, storage outages, production-scale throughput, some concurrent write interleavings, actual cloud key and inference services, dashboard and audit integrations, and unpublished beta syntax. These either exceeded the scratch workload, lacked a public request contract, or depended on excluded infrastructure. An SDK retry or shared fixture is not a replacement for independently deriving an expected response for each of the 849 shared done links.

## Reproduction

Run from `reef/`. To verify saved evidence and regenerate tables without network access, use Python 3.12.

```sh
python -m docs.audit.verify
python -m docs.audit.second
python -m docs.audit.additions
python -m docs.audit.priorities
```

For fresh measurements use a disposable checkout, with loopback ports 8900 and 8901 free. The following commands overwrite local audit logs. The stress script terminates its own scratch server. The batch-size experiment needs several GiB of free RAM. Storage tests require Linux. Start in an environment without production credentials.

```sh
python3.12 -m venv .venv-audit
. .venv-audit/bin/activate
pip install -r requirements-dev.txt
python -m compatibility.runner
scratch=$(mktemp -d)
pip install --target "$scratch/current" --no-deps turbopuffer==3.5.1
npm install --prefix "$scratch/sdk" @turbopuffer/turbopuffer@2.16.0 typescript@5.9.3
export NODE_PATH="$scratch/sdk/node_modules" PYTHONPATH="$scratch/current:."
export DOCS="$scratch/docs" LLMS="$scratch/llms" OPENBLAS_NUM_THREADS=1
python docs/audit/sources.py --fetch
python docs/audit/inventory.py
for pass in http sdk method
do
  python docs/audit/replay.py "$pass"
done
for experiment in direct boundary providers examples stress challenge limits storage monitor mutation retries
do
  python "docs/audit/$experiment.py"
done
python docs/audit/sources.py
python -m docs.audit.second
python -m docs.audit.additions
python -m docs.audit.priorities
python -m docs.audit.verify
```

The report and comparison scripts include judgments and numbers for this snapshot. Review them before interpreting results on another version or after a source hash changes. Exact latency, sampling, concurrency and operation progress can vary on rerun.
