# Reef feature gaps against the current turbopuffer documentation

Status: research note, 2026-12-23. Nothing in the code was changed.

## How this was produced

- The documentation index (`https://turbopuffer.com/llms.txt`, 58 pages) was fetched and every page it lists was saved as plain text, together with the public OpenAPI file, the embedding changelog, the v3 devlog and nine engineering blog posts (ANN v3, FTS v2 and its two follow-ups, native filtering, continuous recall, rank by attribute, native embedding, dynamic vector rescoring). The roadmap page says "Last updated: December 7, 2026". To repeat the comparison, fetch the same list again and diff the text.
- Reef was read, not run: no server, suite or benchmark was started. The web framework is not installed in the research environment, so no in-process probe was possible either. Every "verified" below therefore means **verified by reading code**; nothing is "verified by snippet". Where reading could not settle a point it says **not verified**.
- `COMPATIBILITY.md` (263 features of an older pinned reference), `docs/IMPROVEMENT-PLAN.md` (packages P01 to P68) and the application team's findings were read first. A gap that those documents already list is marked "known".
- File references are relative to the repository root and were correct at the time of reading.

Headline: the API surface is closer to the current documentation than the compatibility matrix suggests. Most things added upstream in the last year (`Avg`, `ApproxPercentile`, `Distinct`, expressions, group paging, CJK tokenizers, `whitespace`, `bytes`, `create_namespace`, `max_staleness_seconds`, `read_only`, native reranking, RRF weights, highlighting, fuzzy, branching, copy progress, kNN slot weights) are already in the code. The real gaps are one request alias (`order_by`), status codes and roles, a handful of response fields, the query plan, and the index structures that upstream uses for phrases and patterns.

Sizes: S is up to 2 working days, M 3 to 6, L 7 to 12, as in the improvement plan.

---

## 1. Documented behaviour that Reef lacks, does differently, or that the matrix does not list

"New" in the last column of the first block means the matrix has no row for it.

### 1.1 Request and response surface

| # | Item and defining wording | Doc | Reef today | Sure? | How an application notices | Size |
| --- | --- | --- | --- | --- | --- | --- |
| G01 | **`order_by` request field.** "Alias of `rank_by` that reads more naturally when ordering by attributes. It accepts every value `rank_by` does, including in multi-queries. Set `rank_by` or `order_by`, not both. A query with both returns HTTP 422 with `duplicate field rank_by`." SDK support starts at Python 3.5.0, TypeScript 2.16.0, Go 2.12.0, Java 2.16.0, C# 0.16.0, Ruby 2.13.0, Rust 0.3.0. | `/docs/query#param-order_by` | Not accepted. `order_by` is not in `QUERY_FIELDS` (`reef/query.py:25-37`), so the request fails with `400 Unsupported query option 'order_by'` (`reef/query.py:409-410`). | Verified by reading code | The current docs use `order_by` in every ordering, lookup, pagination and export example. Any code written from today's docs or with a current SDK fails on its first ordered query. New. | S |
| G02 | **`explain_query` returns a plan.** "returns the plan as a text tree in `plan_text`"; "Multi-queries aren't supported and return a `400`"; "The namespace must have an index, or `explain_query` returns a `400` with `index does not exist, cannot explain`"; plan lines distinguish `prefilters` from `postfilters`. | `/docs/explain-query` | Returns one fixed sentence, `SQLite snapshot scan (N rows) -> Filter -> Exact ranking -> Project`, built from which keys are present. The body is not validated, a multi-query is accepted, and the text does not reflect the path the query takes (`reef/api.py:633-647`). | Verified by reading code | A developer (or an agent told to "read the plan") is told every query is a scan, including the indexed ones, and gets a plan for an invalid query. Known as finding 23; the matrix marks the endpoint verified. | M (inside P21) |
| G03 | **Role table.** "`write`: Write, delete namespace, update namespace metadata, warm cache." "`read`: Query, explain query, get namespace metadata, recall, warm cache, polling an asynchronous request." | `/docs/api-overview#roles` | `DELETE` of a namespace and `PATCH .../metadata` fall into the final branch and require `admin`; `GET .../hint_cache_warm` requires `read` (`reef/access.py:52-61`). | Verified by reading code | A service key with `write` only gets 403 when it deletes a test namespace, sets `read_only`, or sends a warm hint. New. | S |
| G04 | **408 Request Timeout.** "The request took too long on the server: `Request timed out.` Retry with backoff." | `/docs/errors#408-request-timeout` | A query over its time limit answers 503 (`reef/api.py:372-375`). | Verified by reading code | SDKs retry both, so behaviour is the same; dashboards and alerting that separate "slow query" (408) from "service down" (503) cannot. New. | S |
| G05 | **413 Content Too Large.** "The request body exceeds the batch size limit of 512 MiB." | `/docs/errors#413-content-too-large` | `400 Request exceeds N bytes` (`reef/api.py:107-110`). | Verified by reading code | Client code that splits a batch on 413 does not trigger. New. | S |
| G06 | **`help_url` in the error body.** "Some errors add fields, such as `help_url`, which links to the docs page that explains the error." | `/docs/errors#error-body` | The body is always `{"status","error"}` (`reef/api.py:56`). | Verified by reading code | Nothing breaks; messages cannot point at Reef's own documentation, which is what finding 22 asks for. New. | S |
| G07 | **Provider failures.** 502: "an embedding or reranking provider returned an error ... Provider errors include a `Retry-After` header." 504: "a call to an embedding or reranking provider timed out ... Provider timeouts include a `Retry-After` header." | `/docs/errors#502-bad-gateway`, `#504-gateway-timeout` | One class for every provider failure, answered 502 with the text `Model request failed`; only a provider 429 carries `Retry-After` (`reef/models.py:83-96`, `reef/api.py:342-347`, `378-380`). | Verified by reading code | A timeout is indistinguishable from a refused request; the SDK backs off from 250 ms instead of waiting for the hint. Known as finding 27c/27d. | S (inside P14) |
| G08 | **`index.unindexed_rows` in metadata.** "The number of rows in the write-ahead log that have not yet been indexed ... Only present when `status` is `updating`." | `/docs/metadata#responsefield-index` | Only `unindexed_bytes` is reported (`reef/api.py:126-130`). | Verified by reading code | Ingestion scripts that poll `unindexed_rows` (the write page tells them to) read a missing field. New. | S |
| G09 | **v1 encryption format on the metadata `PATCH`.** "it returns `encryption` in the v1 format: Default server-side encryption: `{"sse": true}`; CMEK: `{"cmek": {"key_name": "..."}}`." | `/docs/update-metadata#response` | The `PATCH` answers with the v2 form `{"mode": ...}` (`reef/api.py:548`). The v1 `GET` answers `{"sse": false}` and, with a key, the v2 object (`reef/api.py:140-148`). | Verified by reading code | An SDK model that types the patch response reads `sse` as absent or false. The v1 names are a known partial row; the `PATCH` format is new. | S |
| G10 | **`progress_percent` on an asynchronous operation.** "a best-effort estimation of the percentage of work completed, from 0 to 100. Only some operations report this." | `/docs/api-overview#asynchronous-requests`, `/docs/write#monitoring-copy-progress` | `progress` (text) is set; no percentage (`reef/operations.py:92`, `164-166`). | Verified by reading code | A progress bar for a long copy stays empty. New. | S |
| G11 | **Result retention of an operation.** "turbopuffer keeps the result for one hour after the copy finishes." | `/docs/write#monitoring-copy-progress` | The poll tests `created >= now - 3600` (`reef/api.py:491`). Whether `created` is reset when the operation finishes was not traced. | Not verified | A copy that runs for 50 minutes might be pollable for only 10 more. | S |
| G12 | **`limit: 0`.** OpenAPI: `limit` "anyOf: integer, minimum: 0"; `top_k` "minimum: 0". | OpenAPI `Query` | `limit` must be 1 or more (`reef/query.py:103`). | Reef verified; hosted behaviour not verified | A "does anything match" probe written with `limit: 0` gets 400. New. | S |
| G13 | **Warm hint returns at once.** "turbopuffer acknowledges the hint with `202 Accepted` and doesn't wait for the cache to warm." Published latency: p50 1 ms. | `/docs/warm-cache` | The handler reads every document body of the namespace inside the request, under query admission with the weight of a full scan, and answers afterwards (`reef/api.py:565-575`). | Verified by reading code | The documented pattern "send hints for all namespaces of a user when a session starts" turns into as many full scans, competes with real queries for the 16 slots, and can itself answer 429 or time out. New. | S to M |
| G14 | **409 while an index is built, and on a write conflict.** "A query that needs the new index can return HTTP 409"; "commit failed due to conflict with another write, please retry". | `/docs/schema#change-the-schema`, `/docs/errors#409-conflict` | Never 409: Reef answers from the scan, and writers queue on one lock. | Known (matrix: missing) | None in practice; an SDK retry loop is simply never used. | M, stays a documented difference (P42) |
| G15 | **Retry hints on 429.** "When a response includes a `Retry-After` header, wait that many seconds before retrying." | `/docs/errors#retries` | Write backpressure sends `Retry-After`, `retry-after-ms`, `x-should-retry` (`reef/api.py:354-365`); a busy query sends none (`reef/api.py:367-370`). | Verified by reading code | Known as finding 24. | S (inside P11) |

### 1.2 Index structures and engine behaviour

| # | Item and defining wording | Doc | Reef today | Sure? | How an application notices | Size |
| --- | --- | --- | --- | --- | --- | --- |
| G16 | **Positional full-text index.** "A positional full-text index is in private beta. It supports exact phrase matching and proximity filters, which match tokens within a given distance of each other." Changelog, November 2026: "Match tokens within a given distance using the positional full-text index [opt-in, beta]". The request syntax is not public. | `/docs/fts#phrase-matching`, `/docs/roadmap` | Postings hold no positions; `ContainsTokenSequence` reads its candidate documents (plan section 1, "Phrase search reads its candidate documents"). No proximity operator. | Reef verified by the plan's own statement; upstream syntax not verified | Quoted-phrase search over a large channel is slow; "these two words near each other" cannot be asked. New. | L |
| G17 | **Trigram index and prefix range scan for patterns.** "A start-anchored pattern (`turbo*`, `foo*bar`) narrows to a range scan on the `filterable` attribute index"; "`Regex`, `Fuzzy`, `IGlob`, and `Glob` patterns with a leading wildcard narrow candidates with a trigram index when `glob`, `regex`, or `fuzzy` is on." | `/docs/filtering#how-it-works`, `/docs/schema#param-glob` | The three schema flags are accepted and checked, but matching reads every text (`reef/filters.py:234-238`, `414-416`, cited by the plan). | Known (finding 8) | Results are the same; latency grows with the namespace. | L (P68) for the trigram index; S for the prefix range scan alone |
| G18 | **Memory bound per query.** Limits table: "Max allocated bytes per query: 64 MiB". | `/docs/limits` | No per-query allocation bound was found in `reef/config.py`, `reef/query.py` or `reef/source.py`; finding 26 reports 1 GB peaks. | Verified by reading code (absence) | One wide query can push the process into swap for everybody. New as a limit. | M (the guard of P32, extended to all paths) |
| G19 | **Automatic recall monitoring.** "We automatically monitor recall for production queries." Blog: "turbopuffer automatically samples 1% of all queries to measure the accuracy of the vector index in production". | `/docs/vector`, blog "continuous recall" | Recall is measured only on request through `_debug/recall`; no sampling, no recall metric (`reef/metrics.py`, metric names read). | Verified by reading code | A drop in ANN quality after a large write or a threshold change is seen by users, not by the operator. New. | S to M |
| G20 | **Write backpressure by backlog.** "backpressure on writes when unindexed data exceeds 2 GB or 1 million rows, whichever comes first"; with it disabled "strongly consistent queries return errors above these thresholds". | `/docs/write#param-disable_backpressure` | A bytes-per-second window, off by default (`reef/store.py:586`). The 1 million rows condition is new in the docs. | Known (matrix: partial) | None unless a client relies on 429 to pace a bulk load. | M, not worth doing |
| G21 | **Eventual consistency.** "Searches at most 128MiB of unindexed writes"; cached view "for up to 60 seconds". | `/docs/query#param-consistency` | Same snapshot as strong. | Known (matrix: partial) | None: Reef is stricter. | not worth doing |
| G22 | **Filter writes in two phases.** "`patch_by_filter` and `delete_by_filter` ... behave as if run under Read Committed isolation." | `/docs/guarantees` | One transaction under the write lock (finding 7). P15 moves the search before the lock, which is exactly the documented model. | Known | Today: every other write waits. After P15: same guarantee as the docs. | in P15 |

### 1.3 Hosted-only items the matrix already excludes or marks partial

| # | Item | Doc | Reef today | Size and verdict |
| --- | --- | --- | --- | --- |
| G23 | Model catalogue: 22 embedding model names (`baai/bge-m3`, `qwen/...`, `nvidia/...`, `voyage/voyage-4*`, `openai/text-embedding-3-*`, `cohere/embed-v4.0`, ...) and 6 reranking model names (`zeroentropy/zerank-2`, `voyage/rerank-3`, `cohere/rerank-v3.5`, ...) with allowed dimensions and data types per model | `/docs/embedding#models`, `/docs/reranking#models` | Unknown names answer 400 unless the operator configures them (`reef/models.py:33-66`); an alias per model exists (`reef/models.py:179`). | S: ship a table that maps the documented names, their default and allowed dimensions and data types to the operator's endpoint, so that code written against the hosted names runs unchanged. Inside P14. |
| G24 | Input longer than the model's context "truncated by default" (in tokens) | `/docs/embedding#models` | Cut at a byte count (`reef/models.py:173`) | S, keep; document the difference |
| G25 | Cross-region and cross-organisation copy; KMS-backed keys; `encryption_context` | `/docs/write#param-copy_from_namespace`, `/docs/encryption` | Known partial or missing | L, makes no sense for one instance |
| G26 | Pinning with real replicas and `status.utilization` | `/docs/pinning`, `/docs/metadata#responsefield-pinning` | Worker slots; status object present (`reef/api.py:154-158`) | M, known partial; P43 |
| G27 | Client coverage. Seven official clients are listed (Python, TypeScript, Go, Java, Ruby, C#, Rust beta). | `/docs/schema#vectors`, `/docs/roadmap` | The compatibility harness drives the Python client at one pinned version. Wire behaviour of the others (for example the Go client always sending the object form of `limit`, C# and Rust base64 rules) is untested. | M: a small conformance run per client, at current versions |

Count for section 1: 27 items. By size (taking the larger where a range is given, and leaving out the three marked "not worth doing" or "in P15"): **S 14, M 7, L 3** (G26 counted as M).

---

## 2. Roadmap and changelog, December 2025 to November 2026

"Has" was checked in the code unless a note says otherwise.

| Month | Item | Reef |
| --- | --- | --- |
| Nov 2026 | Managed BYOC | not applicable |
| Nov 2026 | Positional full-text index, proximity [beta] | **no** (G16) |
| Nov 2026 | `ApproxPercentile` | has (`reef/query.py:147`, `169-170`); whether the estimate follows the documented 160-bucket exponential histogram was not verified |
| Nov 2026 | `Avg`, `Min`, `Max` | has (`reef/query.py:142-146`) |
| Nov 2026 | Page through grouped aggregations with `offset` | has (`reef/query.py:252-284`); offset without `group_by` rejected as documented (`:372-373`) |
| Nov 2026 | Typo-tolerant highlighting on `fuzzy` | has (matrix row "Highlight ... for Fuzzy") |
| Nov 2026 | `google/embeddinggemma-2` | model name only through operator configuration (G23) |
| Nov 2026 | `whitespace` tokenizer | has |
| Oct 2026 | Native reranking generally available | has, with an operator endpoint |
| Oct 2026 | CJK tokenizers | has, approximate dictionaries (matrix: partial) |
| Oct 2026 | Rust client [beta] | untested (G27) |
| Oct 2026 | `create_namespace` | has, including the `id` type rule (`reef/store.py:738-740`) |
| Oct 2026 | `max_staleness_seconds` | accepted and validated; no effect |
| Oct 2026 | New embedding models, Singapore region, BYOC pinning, marketplace | not applicable |
| Sep 2026 | v3 storage engine (columnar; grouped counts about 50 times faster) | not applicable as such; the plan's P22 covers grouped counts |
| Sep 2026 | Sharding generally available | has (partition column; one file) |
| Sep 2026 | `offset` | has |
| Sep 2026 | Monitor a long-running copy | has, without `progress_percent` (G10) |
| Aug 2026 | Native embedding generally available, 4 new models | has, with an operator endpoint |
| Aug 2026 | Dashboard: browse documents, run queries | **no** (section 4) |
| Aug 2026 | `bytes` type | has |
| Aug 2026 | `read_only` namespaces | has |
| Aug 2026 | Order by up to 8 attributes | has |
| Aug 2026 | `limit.per` for full-text search | has (scans; P44) |
| Aug 2026 | Multiple aggregations in one query | has |
| Jul 2026 | Native embedding [beta], sharding [beta], highlighting [beta] | has |
| Jul 2026 | RRF `weights` | has |
| Jul 2026 | `compute_attributes` on results | has |
| Jun 2026 | `i8` vectors | has |
| Jun 2026 | Late interaction [private beta] | has (exact rescoring; the candidate index differs) |
| Jun 2026 | IP allowlisting | **no** (section 4) |
| Jun 2026 | Server-side `rerank_by` for multi-queries | has |
| Jun 2026 | `limit.per` on ANN and kNN | has |
| Jun 2026 | Case-insensitive fuzzy | has |
| May 2026 | Branching | has |
| May 2026 | `Fuzzy` filter | has (scan) |
| May 2026 | `word_v4` | has |
| May 2026 | Asynchronous requests for copy and recall | has |
| May 2026 | `list` permission | has |
| May 2026 | Dashboard namespace metadata, C# client | no dashboard; client untested |
| Apr 2026 | Pinning | partial (workers) |
| Apr 2026 | Sparse vector search | has |
| Apr 2026 | Cross-cloud copies | not applicable |
| Apr 2026 | Full-text query limit 8,192; 1,024 attribute names | has |
| Mar 2026 | Multiple vector columns for everyone | has |
| Mar 2026 | Audit logs with SIEM integration [beta] | **no** (section 4) |
| Mar 2026 | `k3` | has |
| Feb 2026 | Regex index (trigram) for `Regex`, `Glob`, `IGlob` | **no index** (G17) |
| Feb 2026 | Rank by attribute, rank by distance | has |
| Feb 2026 | Faster filtered full-text search | plan P31 |
| Jan 2026 | FTS v2 (block-max postings, MAXSCORE) | no; P67 on evidence |
| Jan 2026 | `ContainsAnyToken` | has |
| Jan 2026 | Permissions guide (filter on `[]uuid` groups, `is_public` flag) | the recipe works; `In`/`ContainsAny` with BM25 is the plan's finding 2 |
| Jan 2026 | `remove_stopwords` default false; group limit 10k | has |
| Dec 2025 | New postings layout; indexing queue on object storage | not applicable |
| Dec 2025 | `kNN` exact search | has |
| Dec 2025 | `limit.per` | has |
| Dec 2025 | Cross-region backups guide | local backup tool instead (`reef/backup.py`) |

Open roadmap items upstream, none of which exist anywhere yet: nested attributes, easy embedding model migrations, manual and automatic resharding, a `distinct` listed as still open although `Distinct` and `CountDistinct` are documented, faster cache warming, dashboard improvements. Reef has none of the first three. "Easy embedding model migrations" is the one worth watching: it will probably arrive as a schema operation, and Reef's `embed` handling (`reef/schema.py:144-186`) would need the same verb.

---

## 3. Where Reef is stricter or looser than the docs

SDK users meet these first, because they show up as a different status or as an accepted request that the hosted service refuses.

### Stricter

| Behaviour | Docs | Reef | Reference |
| --- | --- | --- | --- |
| `order_by` | accepted | 400 | G01 |
| Delete namespace, patch metadata with a `write` key | allowed | 403, needs `admin` | G03 |
| Warm hint with a `write`-only key | allowed ("`read` or `write`") | 403 | G03 |
| `limit: 0` | schema minimum 0 | 400 | G12 |
| Body of a query, recall or metadata request | only the 512 MiB write limit is documented | separate, much smaller limit and a limit on the number of JSON containers (`REEF_MAX_QUERY_BODY_BYTES`, `REEF_MAX_QUERY_JSON_CONTAINERS`) | a query with a 10,000-value `In` list of long strings can be refused; say so in the message |
| Filter writes | read committed, two phases | serialisable, one lock | G22 |
| Eventual consistency | may be stale | never stale | G21 |
| Content type | not documented | 415 unless `application/json` (`reef/api.py:326-331`) | a hand-written `curl` without the header fails |

### Looser

| Behaviour | Docs | Reef |
| --- | --- | --- |
| `kNN` without `filters` | "Requires filters" | accepted unless `REEF_REQUIRE_KNN_FILTERS=1` |
| `sharding.num_shards` | "between 1 and 8 by default. Contact us to go higher (up to 256)" | 1 to 256 (`reef/layout.py:18`) |
| Branching a sharded namespace | "Branching is not yet supported on sharded namespaces" | not verified; no rejection was found by searching for it |
| `{"drop": true}` in a schema | the schema page says attributes cannot be deleted in place; the OpenAPI file still has `AttributeSchemaDrop` | accepted |
| `explain_query` on a multi-query, or on an invalid body | 400 | 200 (G02) |
| Metadata `branching` | `parent` only | `parent` and `depth` |
| Extra routes | none | `/healthz`, `/metrics`, `DELETE .../index`, legacy v1 export |

### Different status or text for the same condition

| Condition | Docs | Reef |
| --- | --- | --- |
| Query over its time limit | 408 `Request timed out.` | 503 (G04) |
| Body too large | 413 | 400 (G05) |
| Provider timeout | 504 with `Retry-After` | 502 without (G07) |
| Unknown namespace | 404 `namespace 'docs-example' was not found` | 404 `Namespace docs-example not found` (`reef/store.py:428`) |
| Bad key | 401 `You are not authorized to perform this action; is your API key correct and active?` | 401 `Invalid API key` (`reef/api.py:321`) |
| Missing role | 403 `Your API key does not have permission to perform this action.` | 403 `<role> permission required` (`reef/access.py:61`) |
| Type change | 400 `invalid schema update for attribute 'num': cannot change attribute type from int to string` | 400, own wording |
| Wrong vector length | 400 `Invalid query dimensions! Query has dimensions=768, but index has dimensions=1536` | 400, own wording (and the misleading case N1 of finding 22) |
| Read-only namespace | 400 `Writes not permitted. This namespace is read-only.` | own wording |
| Patch of an embedding source | 400 `patching embedded attributes is currently unsupported` | 400, own wording |
| Index not ready | 409 | never (G14) |
| Disk full | not documented | 507 |

The docs say of the message "Don't parse it: branch on the status code instead", so the wording matters less than the four status differences. Tests ported from an application that asserts on hosted message text will still fail; a compatibility option that emits the documented wording for these ten messages is an S.

Same as the docs, checked because they looked like candidates: 16 slots per namespace, 2 for `kNN`, 800 ms wait, 400 when a multi-query asks for more than 16 (`reef/admission.py:9-44`); expression size 16 (`reef/aggregate_expr.py:75-81`); `DateTrunc` and `DatePart` units `second`, `minute`, `hour`, `day` only (upstream has no month either, so P52's `date-units` is an extension, not parity); `disable_backpressure` only with upserts and deletes by ID (`reef/store.py:493-499`); datetime output with nine fractional digits (`reef/schema.py:455`); `max_token_length` default 39; `Dist` midpoints in `s`, `m`, `h`, `d`, `w` (`reef/ranking.py:330`); list `page_size` default 100; `embed` with `model`, `attribute`, `dims`, `dtype`.

---

## 4. Operational features of the hosted service

| Hosted feature | Doc | Reef today | For one self-hosted instance |
| --- | --- | --- | --- |
| Metrics (shared dashboard; `stats_export` to statsd; OTLP traces in BYOC) | `/docs/byoc/operations` | Prometheus text at `/metrics`: request counts and durations, admitted, rejected and timed-out queries, storage-full, index rebuilds and maintenance runs | **Worth extending**: per-namespace rows, bytes, last write, index state; writer-lock wait; provider latency and failures; cache hits; memory. Traces: an optional OTLP exporter is an M and only pays off with several services |
| Dashboard: browse documents, run queries, namespace metadata, time series | changelog May and August 2026 | none | **Worth it** as one static page served by the process (section 5, idea 15) |
| API keys: named, created and expired in the dashboard; roles `admin`, `write`, `read`, `list`; key format `tpuf_` + 32 characters; stored as a SHA-256 hash in BYOC | `/docs/api-overview`, `/docs/byoc/operations` | Environment key, read key, and an access file with prefix-scoped grants, read at start | **Worth it**: reload of the access file without a restart, expiry dates, hashed storage, a command to mint a key. S to M |
| Audit log (key created, key expired, sessions; 30 days; streaming) | `/docs/audit-logs` | none | **Reasonable in a small form**: an append-only log of administrative actions (namespace deleted, schema changed, metadata patched, key reloaded) with key name and source address. S |
| IP allowlisting ("Your organization cannot be accessed from this source IP", 401) | `/docs/errors`, `/docs/security` | none | Leave to the reverse proxy or firewall; document it |
| Export | `/docs/export`: page by ID with `order_by` and `Gt`; branch first for a consistent snapshot | Works once G01 is fixed (today with `rank_by`); legacy v1 export also exists | **Worth a helper**: a command that streams a namespace to newline-delimited JSON from one snapshot, and reads it back |
| Backups | `/docs/backups`: scheduled `copy_from_namespace` to another region | Whole-file snapshot tool (`reef/backup.py`) | **Worth extending** to incremental (idea 14). Cross-region copy makes no sense |
| Cache warm hints | `/docs/warm-cache` | Synchronous full read (G13) | **Worth fixing**: answer at once, warm in the background, and warm what matters (vector column, index pages) |
| Recall monitoring | blog, `/docs/recall` | on request only (G19) | **Worth it**: sample a small share of ANN queries in the background worker, export the result as a gauge |
| Consistency options | `/docs/query#param-consistency` | accepted, no effect | Nothing to gain on one file; keep |
| Per-namespace limits (size limit error "Namespace size limit exceeded. Current size: 512 GB, Limit: 500 GB"; 16 concurrent queries; pinned capacity) | `/docs/errors`, `/docs/limits` | 16 slots per namespace, process-wide caps; no size or rate limit per namespace or per key | **Worth it**: optional quota per key prefix (bytes, documents, requests per second) so one tenant cannot fill the disk; reuse the documented error text. M |
| Pinning with replicas, read replicas, autoscaling | `/docs/pinning` | worker slots | No sense beyond P43 and the reader pool (P45) |
| Regions, private networking, single-tenant clusters, BYOC, marketplace billing, SOC 2 | several | none | No sense |
| Customer-managed keys in a cloud KMS, key rotation by copy | `/docs/encryption` | local key file; copy with a different key works | KMS makes no sense; "rotate by copy" is already available and should be documented as the rotation procedure |
| Billing fields | `/docs/query#billing`, `/docs/write#billing` | reported | Keep as a usage meter; they are a ready-made input for the quotas above |
| Embedding rate limits per organisation (1,024 requests and 2M tokens per minute per model) | `/docs/embedding#rate-limits` | provider's own limits passed through as 429 | A configurable token budget per key is an S on top of P14, useful when the provider bills per token |

---

## 5. Improvement ideas beyond parity

"Conflict" answers whether the idea changes what a compatible client sees. Anything that adds a request field must be opt-in through `REEF_EXTENSIONS` (the mechanism of P52), because unknown fields are rejected today and upstream may later use the same name.

| # | Idea | User problem | Sketch | Risk | Conflict with compatibility | In the plan? |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Query-vector and text-embedding cache | The same search text is embedded on every keystroke-settled query and for each of BM25/ANN/rerank; the provider adds 100 ms or more and bills per token | Bounded LRU keyed by (model, dims, role prefix, text digest) for queries; the same store answers equal texts on write | Stale vectors if the operator changes what a model name points to: include the endpoint configuration in the key | None | P14 |
| 2 | Hosted model names as aliases | Code written for the hosted service names `baai/bge-m3` or `voyage/rerank-3` | A shipped table of documented names with their dimensions and types, each mapped by the operator to an endpoint and upstream model | A mapped model that is not the named one silently changes relevance: log the mapping at start | None | new, fits P14 |
| 3 | Distance cutoff | "Nothing says which results are close enough" (finding 29) | `max_distance` on ANN and kNN queries, applied before paging | Upstream may add its own field with another name or meaning | Opt-in extension | P52 |
| 4 | Month, week, quarter, year in `DateTrunc`; weekday in `DatePart` | Activity per month for a chat archive | As P52 describes | Upstream units may differ later (week start) | Opt-in extension; upstream has only second to day | P52 |
| 5 | Rows and their count in one request | Finding 5: a search page needs hits and the total | The documented way already works: a multi-query with one ranked subquery and one `Count` subquery on the same snapshot. Make that pair share the filter evaluation, and document it as the recipe | None | None | P44 (shared work), recipe new |
| 6 | Server-side hybrid recipe | Every application rebuilds "BM25 + ANN + RRF + rerank + highlight" and gets the candidate counts wrong | Not a new endpoint: a documented multi-query template, plus one optimisation, embedding the query text once for all subqueries, and one extension, a `min_should_match`-style drop of rows found by neither leg | Template drift from upstream examples | None for the template; opt-in for the extension | new |
| 7 | Queries over several namespaces | Finding 19: a workspace is one namespace per channel or per team | Extension endpoint `POST /v2/query` with `namespaces: [...]` and one query; each namespace is searched on the same snapshot of the file, results merged by score with the namespace name in each row; BM25 statistics stay per namespace, which must be stated | Scores of different namespaces are not comparable for BM25; RRF across namespaces is the honest merge | New route, so no clash; opt-in | P68 lists it; needs its own package |
| 8 | Token positions | Phrase search reads documents; no proximity | Positions as a delta-coded blob per (term, document) beside the postings, built by the background worker; `ContainsTokenSequence` answered from positions; a proximity option when upstream publishes its syntax | Index size grows by roughly the text size; the build must not hold the write lock (P41/P42 machinery) | None for phrases; wait for the upstream syntax for proximity | new (the plan only narrows candidates, P31) |
| 9 | Trigram index | Fuzzy, glob and regex read every text | Trigram postings on attributes with `glob`, `regex` or `fuzzy`; candidates from the index, then the existing matcher. First step: a range scan on the ordered index for start-anchored `Glob`, which upstream documents and which needs no new structure | Several times the text size; short patterns still scan | None, same results | P68; the prefix range scan is new and small |
| 10 | Quantised vectors for the first pass | Vector search loads 139 MB per query today; the cache of P32 keeps full vectors in memory | One bit per dimension (sign after centring, as in the ANN v3 post) or `i8` kept in memory for all rows; rank by the cheap distance, rescore the best few hundred from full vectors | Recall loss on small or clustered sets: rescoring depth must be a setting and the recall sampler (idea 12) must watch it | None | new; related to P32 and P64 |
| 11 | Reader processes | Python work is bound to about one core | As the plan describes | Memory per process, cache duplication | None | P45 (decision) |
| 12 | Continuous recall sampling | ANN quality changes unseen | The background worker replays about 1 in 100 ANN queries exactly, with a time budget, and exports recall as a gauge per namespace | Extra load at the wrong moment: skip while the admission queue is non-empty | None | new |
| 13 | Warm hint in the background | G13 | Return 202 at once; the worker touches the vector column and the index pages of the namespace; repeated hints coalesce | None | Closer to the docs | new, fits P24 |
| 14 | Incremental backups | A full snapshot of a database 4 to 12 times the data size, every time | Ship the write-ahead log between snapshots, or copy only pages changed since the last snapshot using the per-namespace revision of P15 | Restore procedure must be tested as part of the package | None | new |
| 15 | Admin page | No way to look at a namespace without writing code | One static page from the process, behind the admin key: namespaces with size and index state, schema, a query box, recent slow queries with their plan record | Attack surface: off by default, admin role only, no write actions in the first version | None | new |
| 16 | Embed on patch | Finding 16: the text of a message cannot be patched | As P61 | Upstream may define it differently ("You can't patch ... embedding sources") | Opt-in extension | P61 |
| 17 | Order for groups, top-N groups | Finding 18 | Extension `group_order: [label, "desc"]` evaluated after aggregation | Upstream orders by group key only | Opt-in extension | P68 mentions it |
| 18 | Change feed | An agent or a second index must re-read everything to stay in step | `GET .../changes?since=<revision>` returning IDs upserted and deleted since a revision (P15 already introduces the revision) | Retention of the log | New route, opt-in | new |
| 19 | Expiry of documents | Chat retention rules are implemented by nightly `delete_by_filter`, which is the slowest write there is | Optional `expire_at` datetime attribute named in the schema; the worker deletes in small transactions | Deletes without a request: must be visible in metrics and the audit log | Opt-in schema option | new |
| 20 | Quotas per key prefix | One tenant can fill the disk | Section 4 | None | None; reuses a documented error | new |
| 21 | Client conformance matrix | Only the Python client at one version is exercised | A job per official client at its current version running twenty requests, including `order_by` | Maintenance | None | new, fits P02 |
| 22 | Documented error wording as an option | Ported tests assert on text | Section 3 | The texts change upstream | None | new, fits P13 |

---

## 6. What to do next: top 15 for a team chat with search and an agent

Ranked by value for effort. "Package" says where it belongs.

| Rank | What | Why it matters for this application | Effort | Package |
| --- | --- | --- | --- | --- |
| 1 | `order_by` alias, with 422 when both are set (G01) | Today's docs and SDKs use it for every ordered query, lookup and export; newest-first message lists are the most frequent request of a chat | S | new small "parity" package in round 1, beside P13 |
| 2 | Status codes and hints: 408 for timeouts, 413 for size, 504 for provider timeouts, `Retry-After` on every 429, 502 and 504, `help_url` (G04 to G07, G15) | The SDK's retry behaviour and the application's error handling are written against these | S | P11 (hints), P13 (codes, `help_url`), P14 (provider) |
| 3 | Role table as documented (G03) | The service that writes messages must be able to set `read_only`, delete test namespaces and send warm hints without an admin key | S | parity package |
| 4 | Embedding cache for query texts and repeated texts (idea 1) | Every search and every agent tool call embeds; this removes the provider from most of them | S to M | P14 |
| 5 | Warm hint answers at once and warms in the background (G13, idea 13) | "Warm on session start" is the documented pattern; today it is a full scan per call | S to M | P24 |
| 6 | A real `explain_query` and the plan in a response header (G02) | An agent can then be told to check its own query; developers see scans before users do | M | P21 |
| 7 | Hybrid recipe: one documented multi-query (BM25 + ANN + count + highlight, RRF, optional rerank) with the query text embedded once and the filter evaluated once (ideas 5 and 6) | This is the search page and the agent's retrieval tool in one request | M | P44 for the shared work; the recipe and the single embedding belong to P13 and P14 |
| 8 | Distance cutoff (idea 3) | Lets the agent say "no relevant message" instead of returning the nearest irrelevant ones | S | P52 |
| 9 | Hosted model names as aliases (G23, idea 2) | Application and demo code stays identical between the hosted service and Reef | S | P14 |
| 10 | Recall sampling and richer metrics (G19, idea 12, section 4) | The only way to know that vector search still finds what it should after P32 changes the path | S to M | new package, uses the worker of P24 |
| 11 | Metadata and operation fields: `unindexed_rows`, `progress_percent`, v1 encryption form on `PATCH` (G08 to G10) | Bulk import scripts and progress displays | S | parity package |
| 12 | Memory bound per query (G18) | One export-sized query must not take the process down while people are chatting | M | extend the guard of P32 |
| 13 | Token positions for phrase search (G16, idea 8) | Quoted phrases are how people search chat history; upstream is moving the same way | L | new package after P31, on the build machinery of P41 and P42 |
| 14 | Queries over several namespaces (idea 7) | Needed only if channels or teams are separate namespaces; otherwise the permission filter in one namespace, fixed by P31, is the better model | M to L | new package (promoted from P68) |
| 15 | Admin page, key reload and a small audit log (section 4, idea 15) | Operating the instance without a shell on the host | M | new package |

Next in line, not in the 15: client conformance matrix (idea 21), prefix range scan for `Glob` (idea 9, first step), month and week truncation (already P52), quotas, change feed, document expiry, incremental backups.

---

## Appendix: pages read

Documentation: introduction, quickstart, roadmap and changelog, architecture, regions, concepts, guarantees, tradeoffs, limits, schema, branching, sharding, embedding (and its changelog), pinning, security, encryption, private networking, single-tenant, audit logs, backups, performance, vector, full-text search, filtering, aggregations, hybrid, reranking, ingestion, export, chunking, testing, permissions, the four integration pages, the nine BYOC pages, API overview, error responses, write, query, explain query, list namespaces, metadata, update metadata, warm cache, recall, delete namespace, pricing, pricing log. Pages read in full for wording: all API pages, schema, filtering, full-text search, aggregations, vector, hybrid, embedding, reranking, branching, sharding, export, limits, guarantees, errors, performance, tradeoffs, testing, roadmap. The others were searched for parameters, limits and operational features.

Also: the public OpenAPI file (request and response schemas, operator lists), the v3 devlog, and the blog posts named at the top.
