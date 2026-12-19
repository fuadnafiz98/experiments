# Independent review of 6df9698..ae4069c (2026-12-18)

Nine of ten reviewers finished (docs-compat did not). Only the `attributes` findings were adversarially verified; the rest are UNVERIFIED.

**Subsequent correction in 81599ff.** The two findings about nine kNN queries and the signed Max recommendation below conflict with the current [slot rules](https://turbopuffer.com/docs/limits.md) and [scoring rules](https://turbopuffer.com/docs/fts.md). Reef again rejects requests over 16 slots and requires a nonnegative scalar for Max to protect a signed attribute. Counts below describe the historical review.

## Status after the review-2 fixes (2026-12-19)

Each finding below has a `Status (2026-12-19)` line under its verdict, decided from the four agent reports ([reports](reports/)) and the code. "Working tree after 16b0e2a" means the benchmark and documentation changes made after 16b0e2a and not yet committed.

| Lens | Findings | Fixed | Partly fixed | Open |
| --- | ---: | ---: | ---: | ---: |
| Admission | 7 | 2 | 3 | 2 |
| Attributes | 3 | 1 | 1 | 1 |
| Performance | 9 | 3 | 6 | 0 |
| Semantics | 7 | 7 | 0 | 0 |
| Operations | 10 | 5 | 4 | 1 |
| Index maintenance | 6 | 4 | 0 | 2 |
| Text index | 8 | 1 | 1 | 6 |
| Security | 11 | 6 | 3 | 2 |
| Code quality | 29 | 6 | 7 | 16 |
| **Total** | 90 | 35 | 25 | 30 |


## {'type': 'result', 'key': 'v2:70a3f974e2f6c3e29d8087e4b9919cbffefb161b77f9d878c4b07106c9e19e15', 'agentId': 'a47032cbd64

Scope: reef/reef/admission.py, its call sites (api.py, legacy.py, operations.py, store.py) and the request path under real concurrency. I drove real uvicorn subprocesses on 127.0.0.1 random ports with httpx threads and the official turbopuffer SDK 3.2.2. All scripts and logs are in <scratch>/r2-admission/. Nothing in the repo was modified; all servers were stopped.

Main result: the gate itself is correct, but it waits inside the shared 40-thread worker pool and there is no global cap. One busy namespace (or three busy ones within their limits, or one pinned one) blocks /healthz, writes and other namespaces for seconds to a minute.

What held up (reproduced):
- No slot leaks. After client disconnects mid-wait and mid-run, 400/404/422 errors inside the admitted section, sync and async recall, legacy queries and delete-during-query, a 16-slot request was admitted again every time (e2_leak.py). In-process, the gate table returned to {} (e8_inproc.py).
- The per-namespace bound holds under 24-thread stress on the real QueryGate: peak 16, nothing left over (e11_misc.py).
- The admission table does not grow: 3,000 distinct names leave 0 entries (e7_misc.py).
- The 429 body matches the reference shape {"status":"error","error":...}. The SDK retries it 4 times and then raises RateLimitError. SDK recall surfaces the async 429 the same way (e6_sdk.py).
- Writes are not gated by admission; they are delayed only by the thread starvation in finding 1.
- tests/test_admission.py: 3 passed.

Lean refinement claim: scripts/check_refinement.py passes with the local Lean 4.8.0 (2,187 admission traces agree). It drives the production QueryGate class, not a copy. My mutation run (mutate.py) showed it catches an off-by-one limit (1,460 traces differ) and a release leak (414). It does not catch moving the pinned check ahead of weight validation (0 differ), because the alphabet has no overweight pinned op; pytest covers that case. The check is single-threaded with timeout=0, so blocking, wake-up, the 800 ms timeout, fairness, slots() and the pin lookup are outside it. VERIFICATION.md says so, so the claim is accurate but narrow.

Not findings, for information:
- The query 429 carries no Retry-After, retry-after-ms or x-should-retry header; the reference does not require them and the SDK falls back to its own backoff.
- Outside my lens: ANN recall@10 was 0.65 against numpy brute force on 30k uniform-random 64-d vectors; kNN was 1.000.
- Absolute timings are noisy because the machine was shared; e9 and e10 replace the query with a sleep, so they do not depend on CPU.

### [high] Admission waits inside the shared 40-thread worker pool with no global cap, so busy namespaces starve /healthz, writes and other namespaces
- Where: reef/reef/api.py:354
- Verdict: unverified
- Status (2026-12-19): fixed in 851e6fd (process-wide QueryLimit: REEF_MAX_CONCURRENT_QUERIES=8 executing, REEF_MAX_QUEUED_QUERIES=16 waiting, then 429; /healthz is async on its own probe thread)
- Scenario: Every route, including /healthz, is a sync `def`, so it needs one of the 40 anyio worker threads. The query route blocks up to 0.8 s in the gate while holding such a thread. Two production situations exhaust the pool. (a) More than about 40 in-flight queries on one saturated namespace: 16 threads run, 24 wait at the gate, the rest queue FIFO in front of every other request. (b) Three or more namespaces each within their own 16-slot limit: 48 admitted queries exceed 40 threads and nobody gets a 429. The documented "429 after 800 ms" also stops being true.
- Evidence: Reproduced. e9_sleep.py runs real uvicorn with the query body replaced by a 1 s sleep (no CPU, GIL released), so only thread accounting is measured. Baseline: healthz 5 ms, other-namespace query 8 ms, other-namespace write 16 ms. With 100 clients on one namespace: healthz 0.48 s, other-namespace query 1.46 s, write 1.70 s, 429 latency p50 2.6 s. With 300 clients: healthz 5.2 s, other-namespace query 3.6 s, write 3.1 s, 429 latency p50 8.2 s (max 10.6 s) against the documented 0.8 s. With real workloads (e1_starve.py, 30k-row namespace, aggregate queries, 200 clients): healthz 4.6 s, other-namespace query 7.8 s, write 9.5 s, 429 p50 14.9 s. e4_global.py, 3 namespaces x 16 aggregate clients (zero 429s): healthz took 4.6 s then 52.9 s, other-namespace query 57 s, write 58 s. e7_misc.py: 16 admitted aggregates on a 38 MB namespace pushed peak RSS from 163 MB (one query) to 1.24 GB. Reading: api.py:354-357 calls store.admit_query in a sync endpoint; admission.py:39-41 blocks in Condition.wait_for.
- Suggested fix: Move the wait off the worker pool and add a process-wide cap. Make the query endpoints `async def`, acquire an asyncio-side weighted gate with `asyncio.wait_for(..., 0.8)` on the event loop, then run `search_admitted` via `anyio.to_thread.run_sync(..., limiter=query_limiter)`. Give `query_limiter` a dedicated CapacityLimiter of about 16-24 tokens so queries can never take all default threads. Make `/healthz` `async def` (or drop its SQLite read) so it needs no thread. Add a global slot budget (env-configurable, e.g. REEF_QUERY_SLOTS) alongside the per-namespace 16.

### [high] Pinned namespaces bypass admission and queue without bound inside worker threads
- Where: reef/reef/admission.py:35
- Verdict: unverified
- Status (2026-12-19): partly fixed: 851e6fd puts pinned queries under the global cap, so the burst is bounded and gets 429; there is still no per-namespace bound for pinned namespaces
- Scenario: `pinned=True` returns before any accounting. A pinned namespace has 1-8 reader workers; every further request blocks in `future.result()` on a default worker thread with no timeout and never gets a 429. A burst larger than 40 on one pinned namespace takes every worker thread until the backlog drains, stalling health checks, writes and all other namespaces.
- Evidence: Reproduced with e10_pinned.py (real uvicorn, 0.5 s sleep query, namespace pinned with 2 replicas). One burst of 120 requests: all 200, latency p50 15.4 s, max 29.9 s. Probes sent 1 s into the burst: /healthz 19.3 s, other-namespace query 19.3 s, other-namespace write 19.3 s. With real kNN (e1_starve.py 64 10 kNN pin): no 429s, query p50 7.2 s, healthz p50 1.9 s, other-namespace query 2.8 s. Reading: admission.py:35-37 yields with no gate; api.py search_admitted blocks on `future.result()` from readers.Readers.submit.
- Suggested fix: Keep pinned namespaces exempt from the 16-slot rule if desired, but bound their queue. Admit pinned queries through a per-namespace gate sized `workers + small queue` (for example 4x workers) with the same 0.8 s timeout and 429, or pass a timeout to `future.result()` and cancel the future. Finding 1's dedicated query thread limiter also stops this from starving non-query routes.

### [medium] No FIFO in the gate: a wide multi-query starves behind light traffic and the SDK raises RateLimitError
- Where: reef/reef/admission.py:39
- Verdict: unverified
- Status (2026-12-19): open (QueryGate and QueryLimit are unchanged in this respect; no FIFO ordering)
- Scenario: `wait_for(active + weight <= 16)` with `notify_all` lets narrow requests keep entering while a wide one waits. An 8-kNN multi-query (16 slots) needs the namespace fully idle within 0.8 s. Under steady light traffic that uses only a fraction of the budget, it never gets in.
- Evidence: Reproduced. e3c_http.py: 8 closed-loop one-slot ANN clients on a 30k-row namespace (at most 8 of 16 slots in use; all 334 of their requests returned 200). The official SDK `ns.multi_query` with 8 kNN subqueries and default max_retries=4 raised RateLimitError 3 out of 3 times after about 8.5 s each. e3b_gate.py on the production QueryGate: 3 threads holding 1 slot for 20 ms each; the weight-16 request was admitted 0 times and got QueryBusy 14 times in 11 s. Milder case in e3_fair.py with 3 light clients: 4 of 8 raw attempts returned 429.
- Suggested fix: Make admission FIFO per namespace. Keep a deque of waiting tickets per name and admit only when the caller is at the head and `active + weight <= LIMIT`; pop and `notify_all` on admit, timeout or release. About 10 lines in QueryGate.admit. The Lean model is unaffected because it only covers timeout=0 decisions; add a regression test that a weight-16 waiter is admitted while weight-1 requests keep arriving.

### [medium] Slot weights do not match cost or the reference: aggregates and recall cost 1 slot, heavy legacy/warm routes cost none
- Where: reef/reef/admission.py:19
- Verdict: unverified
- Status (2026-12-19): partly fixed: 851e6fd admits legacy GET/HEAD export and hint_cache_warm with weight 1; aggregates and recall still cost 1 slot (reference: 4)
- Scenario: `slots()` charges 2 for kNN and 1 for everything else. The compatibility reference (turbopuffer-api.md lines 308 and 582) says aggregate/group-by costs 4 slots. docs/PYTHON-CONTRACT.md says the 4-slot rule is absent from current upstream limits; I could not check that because turbopuffer.com is unreachable. In Reef the cheap operation is the expensive one and vice versa. Sync and async recall are charged 1 slot because the recall body normally has no rank_by (api.py:434, operations.py:117). The legacy export `GET /v1/namespaces/{ns}` (legacy.py:123) and `hint_cache_warm` (api.py:346) do a full scan with no admission at all.
- Evidence: Reproduced with e5_bypass.py on a 30k-row, 64-d namespace. Single-call times (noisy host): kNN (2 slots) 0.16 s; ANN (1 slot) 0.07 s; aggregate Count (1 slot) 1.26 s; default recall num=25 (1 slot) 9.8 s; legacy export page_size=1 (ungated) 1.27 s; legacy vector query (1 slot) 1.73 s. 48 concurrent legacy exports: all 200, wall 112 s; meanwhile /healthz took 9.5 s and an other-namespace query 83.6 s. 48 concurrent default recalls: 16 admitted, 32 got 429, 14 of the admitted hit a 300 s client timeout. e2_leak.py: 20 async recalls (each 202 immediately) kept the namespace saturated for 46.8 s. e7_misc.py: 16 one-slot aggregates peaked at 1.24 GB RSS on a 38 MB namespace.
- Suggested fix: In `slots()`, charge 4 for a (sub)query with `aggregate_by` or `group_by`, as the reference states. For recall, pass an explicit weight such as `min(LIMIT, 2 * num)` instead of faking a body; add a `weight=` parameter to Store.admit_query. Wrap legacy `export` and `warm` in `store.admit_query(name, ...)`, or page the export with SQL `ORDER BY key LIMIT ? OFFSET ?` instead of loading and sorting the whole namespace per page.

### [low] Spec-valid multi-queries with 9-16 kNN subqueries are permanently rejected with 400
- Where: reef/reef/admission.py:33
- Verdict: unverified
- Status (2026-12-19): fixed in 16b0e2a (slots() capped at 16 for multi-queries)
- Scenario: The reference allows 16 queries in a multi-query, with kNN costing 2 slots each. Reef computes weight = 2 x the number of kNN subqueries and raises ValueError (HTTP 400) when weight exceeds 16. Any multi-query with 9 or more kNN subqueries can never run, however idle the server is. The SDK does not retry a 400. The divergence is documented in README and COMPATIBILITY, but it rejects requests the API contract accepts.
- Evidence: Reproduced with e3_fair.py: `{"queries": [9 kNN subqueries]}` on an idle namespace returns 400 `{"status":"error","error":"Query requires more than 16 slots"}`. 16 ANN subqueries return 200. 17 ANN subqueries get the same slot-count message rather than a query-count message. Reading: admission.py:33-34 and slots() at line 19.
- Suggested fix: Clamp instead of rejecting. In Store.admit_query use `weight=min(slots(body), LIMIT)` so an oversized but valid multi-query takes the whole namespace budget. Enforce "at most 16 queries" separately in query validation with its own message.

### [low] Queries abandoned by the client still run and hold slots, so live clients get 429 for dead work
- Where: reef/reef/api.py:356
- Verdict: unverified
- Status (2026-12-19): partly fixed: 16b0e2a adds a cooperative query deadline (REEF_QUERY_TIMEOUT_SECONDS, default 30, then 503); client disconnect still does not cancel work
- Scenario: Sync endpoints are never cancelled on client disconnect. A request whose client timed out while waiting at the gate still acquires its slots afterwards and runs the full query. Clients with timeouts shorter than the query latency can keep a namespace at 16/16 with work nobody reads, and each SDK retry adds another abandoned query.
- Evidence: Reproduced with e2_leak.py step a: 64 clients with a 0.3 s read timeout sent one aggregate each and all got ReadTimeout. A live client immediately afterwards received 429, and the namespace only accepted a 16-slot request 13.6 s after every client had gone. e8_inproc.py (in-process uvicorn, 1 s sleep query): after all 0.2 s-timeout clients had left, the gate table was still {'busy': 16} and drained 2.0 s later. Slots are released eventually, so this is not a leak.
- Suggested fix: After acquiring the slot and before starting the search, check `anyio.from_thread.run(request.is_disconnected)` and return early if the client is gone. With the async gate from finding 1, check `await request.is_disconnected()` right after acquisition; cancelled waiters then drop out of the queue automatically.

### [low] Each query opens an extra SQLite connection just to read the pin flag before admission
- Where: reef/reef/store.py:264
- Verdict: unverified
- Status (2026-12-19): open (Store.admit_query still opens a read transaction for the pin lookup when no db is passed)
- Scenario: `Store.admit_query` without a `db` opens a new connection, runs BEGIN and `SELECT 1 FROM pins`, and closes it. `search_admitted` then opens a second connection and reads `pins` again. This adds a fixed per-query cost to every v2 and legacy query. It also leaves a window where the pin state used for admission differs from the one used for execution: a namespace unpinned between the two reads runs without a slot.
- Evidence: Measured with e7_misc.py: `with store.admit_query(name, body): pass` costs about 517 microseconds per call on an idle store (noisy host), against 3.2 microseconds for the bare `gate.admit`. Reading: store.py:264-269 and api.py:359-365 (the second pins read).
- Suggested fix: Cache pinned names in memory on the Store (a set updated by readers.configure and namespace delete, both of which already run in this process) and consult it in admit_query. Alternatively always charge the gate and let pinned namespaces use a separate, larger limit, which also addresses finding 2.

## {'type': 'result', 'key': 'v2:e54d056ed1a26440d8e1e1539544d938cc9ba82b8a4ab53a068a9d646a2129bc', 'agentId': 'ad215517bb2

Lens: persistent attribute postings (reef/reef/attributes.py) and their planner use in source.py / index.py / text_index.py / query.py. I found no violation of the superset invariant and no indexed-vs-exhaustive result difference; the three findings are cost and observability issues, not wrong results.

What I ran (all scripts under <scratch>/r2-attrs/, repo untouched):
- fuzz.py, a randomized differential test of IndexedSource vs ListSource: 560 seeds, 420,000 queries, 0 differences, 0 superset violations. About 122,500 queries were served from a narrowed candidate set (48,700 of those with non-empty results).
  - Default mode: 360 seeds, 270,000 queries.
  - Budget mode (tiny posting/filter budgets, trained IVF, forced rebuild, drop+backfill, writes that bypass index maintenance): 160 seeds, 120,000 queries.
  - ANN with REEF_ANN_PROBES=all: 40 seeds, 30,000 queries.
- Fuzz coverage: every filter operator and nesting; string/int/uint/float/bool/uuid/datetime scalars and arrays; null, missing and empty arrays; operand coercion variants; uint/string/uuid ids; all write kinds including patches that null attributes, conditional writes, filterable toggles, drop and re-add with another type, copy/branch and aborted transactions.
- After every write the fuzzer checked index.verify == [], index_meta.docs == document count, and that failed or aborted writes left documents, schema and all index tables byte-identical.
- mutants.py: four of five injected bugs were caught within one or two seeds. The fifth (stale postings left for deleted documents) is superset-preserving and only index.verify, which that mutant disabled, would catch it.
- targeted.py: exactly 1,024 keys is planned and 1,025 falls back, for Eq, In and Or unions; cap = count//4 on small namespaces. Encrypted namespaces (direct, plain-to-encrypted copy, encrypted branch, reused indexed name) end with zero rows in every index table. Delete and recreate leaves no stale postings.
- identity.py: none of 22 write kinds triggers a silent rebuild, drop or docs-count drift.
- mig_old.py / mig_new.py: a database written by the 6df9698 code (format 1) is rebuilt by startup backfill and verifies clean.
- http_diff.py (900 queries, indexed namespace vs pinned branch over HTTP, 0 differences) and sdk_smoke.py (official turbopuffer 3.2.2 SDK against uvicorn on a random port, 0 differences, planner visibly used).

Proven by reading only: operand and stored values pass through the same _scalar/_value encoding; candidate_safe covers the only row-dependent filter error; _uses_corpus has no false negatives against ranking._score; the BM25 equality stream relies on exact postings, which index.verify confirms.

Not covered: ANN with default probes on a trained index is approximate by design and was not compared.

### [medium] Long default-filterable strings are stored three times (payload, attrs primary key, attrs_keys index)
- Where: reef/reef/attributes.py:26
- Verdict: confirmed - Reproduced with my own script <scratch>/r2-verify-attributes/size.py and proven by reading. Reading: reef/reef/index.py:66-71 declares attrs WITHOUT ROWID with PK(name,field,value,key) plus secondary index attrs_keys(name,key), which in SQLite carries the full PK, value included. reef/reef/attributes.py:26-33 entries() posts every non-null value of every field returned by fields(), and a schema-less string is inferred as filterable:true (my run printed 'chunk': {'type':'string','filterable':True}). index.py:484 deletes and reinserts all postings of a changed key on every write, so an unrelated patch rewrites the big keys. Measured, 3,000 docs with an average 3,832-byte 'chunk' plus url and tenant: payloads 12.3 MB, attrs 14.4 MB, attrs_keys 14.2 MB, total 41.2 MB (3.3x payloads); the chunk field alone is 11.5 MB of posting values. With chunk declared filterable:false: attrs 0.3 MB, attrs_keys 0.3 MB, total 13.2 MB. Ingest 0.38 s default vs 0.18 s with filterable:false vs 0.13 s with REEF_INDEX=0. Patch of only 'tenant' on 500 rows (min of 3): 0.090 s default vs 0.036 s filterable:false vs 0.027 s REEF_INDEX=0. Timings are from a loaded machine, but the ratios match the reviewer's. Caveats on severity: this is a storage and write-cost inefficiency, not a correctness bug; it mirrors turbopuffer's own default (strings filterable, 4,096-byte cap), and the 3.3x figure is the near-worst case of ~3.8 KB strings. Strings with full_text_search enabled already default to filterable:false and are unaffected. README/COMPATIBILITY do not warn about the cost.
- Status (2026-12-19): fixed in 851e6fd (values over REEF_ATTRIBUTE_POSTING_MAX_BYTES=256 get no postings; index format 4)
- Scenario: A typical RAG document carries a plain string attribute (chunk text, URL, title) with no explicit schema. schema.merge_schema defaults it to filterable=true, so attributes.entries() writes the whole value (up to 4,096 bytes) as a posting. The attrs table is WITHOUT ROWID with PK (name, field, value, key), and its secondary index attrs_keys(name, key) therefore carries the full primary key, value included. Every such string is stored twice more on top of the payload, and every upsert or patch of the row (even of an unrelated field) deletes and reinserts those large keys in two B-trees. Equality lookups on multi-kilobyte unique strings have essentially no use.
- Evidence: Reproduced with <scratch>/r2-attrs/size.py: 4,000 docs with a ~3.8 KB 'chunk' string, a URL and a tenant. dbstat reports payloads 16.4 MB, attrs 19.1 MB, attrs_keys 19.0 MB, so the database is about 3.3x the payload size. Ingest took 2.15 s versus 0.88 s with REEF_INDEX=0, and a patch of only 'tenant' on 500 rows took 0.465 s versus 0.206 s (single runs on a loaded machine, so treat timings as indicative). On the small-document targeted set, attrs plus attrs_keys were 2.07 MB against 0.77 MB of payloads.
- Suggested fix: Bound the posting value size. In attributes.entries() skip any encoded value longer than a small limit (e.g. 256 UTF-8 bytes). In _Planner.keys() return None for a leaf when any encoded operand exceeds the limit (And then ignores that leaf, Or falls back), and do the same in scalar_equality_keys(). This keeps the superset and exactness properties, and index.verify stays consistent because it reuses entries(). Bump index.FORMAT so startup backfill rebuilds. Also document that large text should be declared filterable:false.
- Verifier fix note: The suggested fix is correct; I validated it by monkeypatching in <scratch>/r2-verify-attributes/fix1.py (repo untouched): entries() skipping encoded values over 256 UTF-8 bytes, _Planner.keys() returning None for a leaf with any over-limit operand, and scalar_equality_keys() returning None likewise. index.verify reported no problems after upsert, patch and delete, and 1,080 queries (Eq, In, Contains, ContainsAny, array Eq, And, Or, plus BM25 with a filter, with values straddling the limit at 250-257 bytes) matched the ListSource oracle. Two points the reviewer should make explicit: (1) the scalar_equality_keys() guard is mandatory, not optional, because text_index._stream treats its result as exact matches; (2) the limit must be applied to the same encoded form on both the write and the lookup side (json-encoded, byte length). The FORMAT bump is not needed for correctness (old long postings just go unused) but is needed to reclaim space and to keep 'index check' from reporting unexpected postings; note it forces a full rebuild of vectors/IVF/text postings for every namespace at next startup, so say so in the release note. An alternative that keeps equality lookups working for long values is to post a fixed-size digest (e.g. sha256 hex) for values over the limit and hash the operand at lookup; it is more code and the skip approach is the minimal one.

### [low] In/ContainsAny list length is compared to the cap before de-duplication, and id lists over the cap force a full scan
- Where: reef/reef/attributes.py:105
- Verdict: confirmed - Reproduced with <scratch>/r2-verify-attributes/cap.py and proven by reading reef/reef/attributes.py:105 (`len(values) > self.cap` runs on the raw operand list, before the `encoded` set is built at line 107). On a 6,000-doc namespace: id In 1024 distinct ids planned=True examined=1024; 1025 distinct planned=False examined=6000; [5]*1024 planned=True examined=1; [5]*1025 and [5]*3000 planned=False examined=6000; tenant In two values repeated 600 times planned=False. Results equal the ListSource oracle in every case, so this is performance only. The impact is larger than the reviewer stated, because the scan fallback evaluates In/ContainsAny linearly per row (reef/reef/filters.py _prepare: `any(_equal(actual, expected) for expected in values)`), so cost is rows x list length. Measured best of 3 on a loaded machine: 6,000 docs, 1024 ids 68 ms vs 1025 ids 646 ms vs 2000 ids 1,163 ms; 100,000 docs, 1024 ids 84 ms vs 1025 ids 13.4 s vs 2000 ids 22.8 s; [5]*1025 on 100,000 docs 12.2 s vs 1.9 ms for [5]*1024. MAX_LIMIT is 10,000, so hydrating 1,025-10,000 ids in one query is a legitimate request. I would rate this medium rather than low: one extra id turns a sub-100 ms query into a multi-second one that holds a worker.
- Status (2026-12-19): partly fixed: 851e6fd compares the cap with distinct operands; over 1,024 distinct ids still scan, and the scan evaluates In linearly per row
- Scenario: `len(values) > self.cap` is evaluated on the raw operand list. A filter such as ["id","In",[5,5,5,... 3000 times]] (or any list with many repeats) is rejected by the planner even though it resolves to one key. More practically, hydrating by id with more than 1,024 ids (or more than count//4 on a small namespace) decodes the entire namespace, although the candidate set is bounded by the list length and can never be larger than a scan.
- Evidence: Reproduced with <scratch>/r2-attrs/targeted.py on a 6,000-doc namespace: 'id in 1024 ids' gives planned=True examined=1024; 'id in 1025 ids' gives planned=False examined=6000; 'id in dup ids' ([5]*3000) gives planned=False examined=6000. Results are still correct in every case.
- Suggested fix: Build the `encoded` set first and test `len(encoded) > self.cap`. Optionally, for field == "id" (one posting per value), allow up to min(count, 10,000) values, since each lookup returns at most one key.
- Verifier fix note: The first part of the fix (build `encoded`, then test `len(encoded) > self.cap`, keeping the `not array and None in values` check before encoding) is correct and minimal. Validated by monkeypatch in <scratch>/r2-verify-attributes/fix2b.py: the duplicate-heavy cases become planned (id In [5]*3000 examined=1, 5.6 ms) and 40 random And/Or/In/ContainsAny filters plus 6 fixed cases matched the scan oracle. The optional second part is not as small as described: raising the limit for field == 'id' in keys() alone does nothing, because combine() also returns None once the union exceeds self.cap, and lookup() uses the same cap; both need the per-leaf limit passed in. Also the cap is min(1024, count//4), so the id allowance should stay bounded by count. A better companion fix that removes the cliff for every field, not just id: in filters._prepare make In/ContainsAny membership a set lookup when all operands are hashable scalars, keyed as (type(v) is bool, v) to preserve _equal's bool-vs-int distinction, falling back to the linear loop otherwise. That makes the over-cap scan O(rows) instead of O(rows x values).

### [low] explain_query and metadata never reflect index use: plan text always says snapshot scan, and index status stays up-to-date after the index is dropped
- Where: reef/reef/api.py:405
- Verdict: confirmed - Reproduced with <scratch>/r2-verify-attributes/explain.py (TestClient, 2,000 docs) and proven by reading. reef/reef/api.py:405-420 explain() builds 'SQLite snapshot scan (N rows) -> ...' from the row count only and never consults the index; api.py:99 hard-codes 'index': {'status': 'up-to-date'}. Output: Eq query examined 50 of 2000 while explain returned 'SQLite snapshot scan (2000 rows) -> Filter -> Exact ranking -> Project', the same text as for a float range query that really scanned 2000. After DELETE /v1/namespaces/e/index (200) the Eq query examined 2000, then 2001 after one more write, and both /v1 and /v2 metadata still returned {'status': 'up-to-date'}. After recreating the app on the same file (startup backfill) it examined 51. The no-reindex-until-restart part is by reading index.update(): `elif meta is None: return`. Caveat: both halves are documented limitations, not regressions hidden from the owner. COMPATIBILITY.md:350 marks index status as 'partial: Always up-to-date; updating with unindexed_bytes is never reported', COMPATIBILITY.md:65 documents the plan text as Reef-specific, README.md:97 documents the scan fallback after DELETE /index, and HANDOFF.md:148 lists 'Improve explain plans' as open work. So this is a real but low-severity observability gap; the explain text is stale since the index commits landed (it states a scan for queries that are not scans).
- Status (2026-12-19): open
- Scenario: An operator tuning a tenant filter cannot tell from the API whether a query is served from attribute postings or by a full scan. /explain_query hard-codes 'SQLite snapshot scan (N rows)'. /metadata hard-codes index.status 'up-to-date' (api.py line 99), including after DELETE /v1/namespaces/{ns}/index, after which every query scans until the next restart (README documents the scan fallback, but the status field contradicts it). The only signal is performance.exhaustive_search_count on a real query.
- Evidence: Reproduced with <scratch>/r2-attrs/explain.py (TestClient): a planned query examined 20 of 1,000 rows while explain returned 'SQLite snapshot scan (1000 rows) -> Filter -> Exact ranking -> Project'. After DELETE /index the same query examined 1,000 rows and, after one more write, 1,001, while metadata still returned {'status': 'up-to-date'}.
- Suggested fix: In explain(), open an IndexedSource when index.indexed(db, info) and report whether attributes.candidates() returns a key set (e.g. 'Attribute postings (k keys)' vs 'Snapshot scan'). In metadata(), derive index.status from index.valid(db, info), for example reporting 'updating' or an explicit unindexed flag when the namespace has no valid index_meta row.
- Verifier fix note: The suggested direction is right, but two details need care. Metadata: do not invent a new flag; use the turbopuffer shape {'status': 'updating', 'unindexed_bytes': size, 'unindexed_rows': count}, which the SDK already models. Report it only when the namespace should be indexed but is not (index.enabled(), layout unencrypted, and not index.valid(db, info)). With REEF_INDEX=0 or an encrypted namespace keep 'up-to-date', otherwise a client that polls for 'up-to-date' never terminates; even in the dropped-index case it stays 'updating' until restart or a manual rebuild, which is accurate but should be documented. Explain: calling attributes.candidates() from explain() covers only the attribute planner (not text_index.select or index.select), runs real posting lookups, ignores the pins check that search_admitted applies (api.py:363-365), and makes explain start returning 400 for invalid filters where it now returns 200. A smaller change is to pick the first plan stage from the same condition the query path uses (no pins row and index.indexed(db, info)): 'Index candidates with scan fallback (N rows)' vs 'SQLite snapshot scan (N rows)'; reporting the exact per-query planner choice would be better done by exposing a plan method on IndexedSource shared with select().

## {'type': 'result', 'key': 'v2:e0bfdd3f91f8a9df991ea81acbfe7b4bf777023652493e92d03c001729de41f4', 'agentId': 'a6aca57aec5

Scope: benchmark harness, all result JSON/MD, and perf/accuracy numbers in HANDOFF/PLAN/README/COMPATIBILITY. Nothing in the repo was modified; all scripts and outputs are under <scratch>/r2-perf/ (scripts in <scratch>/r2-perf/scripts/). All servers I started have exited.

(1) Doc vs JSON: every number in benchmarks/results/single-instance.md (both tables, contention table, prose) matches its JSON. The s3/s4/s2/baseline tables are byte-identical to report.py re-rendered from the JSON, and their prose numbers match. Mismatches exist only in older HANDOFF/PLAN/SESSION-HANDOFF/COMPATIBILITY lines (last finding).

(2) Harness audit (by reading): recall uses an independent float64 numpy oracle with no reef imports; warm medians drop only the first request; both engines get identical bodies, top_k, default attributes and default strong consistency. Weaknesses: planted-cluster corpus, recall@100 on 4 queries, text/hybrid checked by count only, no wait for Blowfish indexing, ingest row dominated by client time. The client is not the bottleneck for Reef (about 1 ms client CPU against 30+ ms); for Blowfish it is about 0.8-1.0 ms of a 1.8-2.6 ms p50.

(3) Re-runs at HEAD ae4069c, 4 cores shared with other reviewers:
- Reef 10k (single and matched): every warm p50, recall, RSS and DB size within 0.67-1.35x of published (ANN 33.0 vs 39.5 ms, BM25 42.1 vs 42.9, hybrid 83.6 vs 99.7, DB 148.22 MB identical).
- Blowfish 10k: within 2x except score-filter top-100 (0.46x) and first query after restart (2.66x).
- Reef 100k on disk rather than /dev/shm: all within 0.77-1.61x (ANN 171 vs 175 ms, kNN 565 vs 428, BM25 427 vs 449, hybrid 584 vs 655, peak RSS 881 vs 870 MiB, cat recall@100 0.895 identical).
- Blowfish 100k: does NOT reproduce within 2x (0.76x-10x; load average above 20 during that run).
- Contention: structure reproduces (lock wait 0.15-0.18 ms during training, equal to the stage during backfill); absolute times were 2-7x slower under load.
- The matched Reef 100k variant without kNN was not re-run through the harness.

(4) Independent recall, own float64 oracle, 100 queries: published harness-corpus claims hold (10k: ANN 1.00/0.999, score top-100 0.988; 100k: 1.00/1.00, cat top-100 0.880, tenant and score 1.00; kNN exact at 10k; returned $dist and ordering correct on every response). They do not generalise to non-clustered data (first finding).

Also verified: BM25 and filtered-BM25 top-10 IDs and order are identical between Reef, Blowfish and my numpy BM25 on 50/50 queries at 10k and 100k, as is hybrid RRF between the two engines; Blowfish returns 400 for unfiltered kNN and for outer top_k on multi-query, as documented.

### [high] Published ANN recall of 1.00 comes from a planted-cluster corpus; default recall is 0.69-0.87 on non-clustered data
- Where: reef/benchmarks/generate.py:43
- Verdict: unverified
- Status (2026-12-19): partly fixed: the commit after 16b0e2a adds --corpus gaussian and publishes recall for both corpora with caveats; default ANN probing is unchanged (REEF_ANN_PROBES is the knob)
- Scenario: A user reads 'ANN recall@10 was 1.00 for all four vector workloads' in single-instance.md and deploys default ANN on real embeddings. The benchmark corpus is sqrt(N) isotropic Gaussian clusters with no overlap, so any IVF that finds the nearest cell scores about 1.0. With vectors that have no planted clusters, default probing (max(32, 8% of k)) silently returns about 80% of the true neighbours at 40k rows, and less with a filter.
- Evidence: Reproduced, plus one measurement of the corpus itself.

Corpus: within-cluster cosine distance is at most 0.35 and between-cluster at least 0.75; 100% of true top-10 neighbours lie in the query's planted cluster at 10k and 100k.

Script <scratch>/r2-perf/scripts/recall_check.py --dist latent (rank-32 Gaussian plus about 9% isotropic noise, fresh queries, own float64 exact neighbours, live server):
- 10k rows: ANN recall@10 0.87 (43% of queries below 0.9, min 0.5), recall@100 0.774; score-filter recall@100 0.723.
- 40k rows: recall@10 0.791 (65% below 0.9, min 0.4), recall@100 0.693; cat filter 0.641 / 0.463; score filter 0.751 / 0.662.
- kNN on the same data: 1.0.
- The server's own /_debug/recall agrees: 0.885 / 0.771 at 10k and 0.82 / 0.70 at 40k.
- With REEF_ANN_PROBES=96 (of 179 cells) at 10k: 0.9975 / 0.9885.

Outputs: recall-latent-10k.json, recall-latent-40k.json, recall-latent-10k-p96.json in <scratch>/r2-perf/.
- Suggested fix: Add a --distribution option to benchmarks/generate.py (at least one non-clustered or low-rank corpus, ideally a real embedding sample) and publish recall for both. State in single-instance.md and README that the 1.00 figures are specific to the clustered synthetic corpus. Document REEF_ANN_PROBES as the recall/latency knob and consider a higher default probe fraction, or expanding probes until the k-th distance stops improving. Tell operators to run /_debug/recall on their own data before relying on ANN.

### [medium] Exact kNN memory scales with concurrency: 8 concurrent kNN at 100k x 384 peak at 5.4 GB, against the published 870 MiB
- Where: reef/reef/index.py:585
- Verdict: unverified
- Status (2026-12-19): partly fixed: the global cap from 851e6fd bounds concurrent queries to 8 (still several GB at 100k x 384); the exact path still loads the whole vector column; now a documented limit
- Scenario: The published peak RSS (870 MiB at 100k) was measured with sequential kNN only. Admission allows 16 slots per namespace and kNN costs 2, so 8 exact kNN queries can run at once on one namespace, and more across namespaces. Each loads every vector blob, builds a float32 matrix and then a float64 copy. On the 8 GiB container the docs describe, a burst of SDK kNN calls on a 100k-200k namespace can get the single instance OOM-killed.
- Evidence: Reproduced with recall_check.py --extra on a 100k x 384 harness corpus (<scratch>/r2-perf/recall-harness-100k.json):
- 4 concurrent kNN readers: server VmHWM 3,000 MiB.
- 8 concurrent: 5,404 MiB, p50 12.1 s, 0.63 req/s.
- The peak before these two phases was 2,382 MiB, left by the /_debug/recall calls.
- Sequential kNN peak in my harness re-run: 881 MiB (published 870).

By reading: Candidates.__init__ with exact=True calls _load, which does fetchall() on the whole vectors table and then _matrix(...).astype(np.float64) (index.py:565-585). That is roughly 150 MB of blobs, 150 MB float32 and 307 MB float64 per query at 100k x 384.
- Suggested fix: Make the exact path streaming: iterate the vectors table in blocks of a few thousand rows, compute distances per block and keep a running top-(limit+offset) with np.argpartition, so memory is O(block) per query. Skip the float64 copy of the whole matrix; recompute float64 distances only for the surviving candidates. Until then, document per-query kNN memory (about 6.5 KB per 384-d row) and either raise the kNN admission weight or put a small global semaphore on exact scans.

### [medium] Blowfish comparison measures transient post-ingest state; the 100k column is not reproducible and the one row Reef wins is a warm-up artifact
- Where: reef/benchmarks/run.py:163
- Verdict: unverified
- Status (2026-12-19): partly fixed: caveat documented in single-instance.md (the commit after 16b0e2a); the harness still does not wait for Blowfish indexing
- Scenario: The harness starts querying immediately after ingest. Reef indexes synchronously in the write path; Blowfish indexes in the background. At 10k every Blowfish 'ANN' query in the published run was therefore an exhaustive scan of the unindexed log, and at 100k its numbers depend on which workload happens to overlap indexing or cache warm-up. A reader of the table concludes that Reef beats Blowfish on tenant-filtered ANN at 100k (14.99 vs 58.88 ms) and treats the Blowfish 100k column as a stable baseline.
- Evidence: Reproduced with <scratch>/r2-perf/scripts/cross.py and cross2.py (outputs cross-10k.json, cross-100k.json).

10k: right after ingest, Blowfish metadata reports index status 'updating' with unindexed_rows 10000, and query performance reports exhaustive_search_count 10000. After the index is up to date the count is 0, with p50 1.81 ms against 2.6 ms and recall 1.0 in both states.

100k, same process and same 20 queries: tenant-filter ANN p50 was 60.9 ms right after ingest and 14.1 ms a minute later; cat filter 93 then 55 ms.

My harness re-run of the matched Blowfish 100k command (my-bf-100k.json) gave score-filter p50 44.0 ms against the published 4.32, bm25_filter 21.4 against 3.81, concurrent readers 96 against 267 req/s. The machine's load average was above 20, so part of the gap is contention. The published file shows the same swing between adjacent workloads (tenant 58.88 ms, then score 4.32 ms).

The overall direction, Blowfish several times faster on everything else, held in every run.
- Suggested fix: For --blowfish runs, poll GET /v1/namespaces/bench/metadata after ingest until index.status is 'up-to-date', then run one discarded pass per workload before the timed one. Record index status and performance.exhaustive_search_count per workload in the JSON. Report 'immediately after ingest' and 'settled' as separate columns. Drop or footnote the 100k tenant row until it is re-measured settled.

### [medium] Category-filtered ANN recall@100 at 100k is about 0.88 with half of queries below 0.9; the harness estimates recall@100 from only 4 queries
- Where: reef/benchmarks/workloads.py:99
- Verdict: unverified
- Status (2026-12-19): partly fixed: the commit after 16b0e2a computes recall@100 over every query with min and fraction below 0.9; the filtered IVF walk (ann._walk) is unchanged
- Scenario: A 5% equality filter on a 100k namespace exceeds the 1,024-key attribute cap, so the query takes the IVF walk and returns the best 100 passing rows from the first 32 probed cells. The published 0.895 is a mean over n // 5 = 4 queries, which hides the per-query spread, and this is on the easy clustered corpus.
- Evidence: Reproduced with recall_check.py at 100k on the harness corpus, own exact oracle, 50 queries (recall-harness-100k.json): ANN + cat filter recall@100 0.880, min 0.73, 54% of queries below 0.9; recall@10 1.00. My harness re-run gives 0.895 on the same 4 queries as published.

On non-clustered data at 40k the same query shape gives 0.641 at top-10 and 0.463 at top-100.

By reading: _walk (index.py:679-706) returns as soon as len(passing) >= needed within the current probe set and only expands probes when it has fewer than needed.
- Suggested fix: Harness: compute recall@100 over all n queries and report mean, min and the fraction below 0.9.

Engine: in _walk, after collecting `needed` passing rows, expand probes at least once more whenever the k-th passing distance is larger than the distance to the nearest unprobed centroid (or do one unconditional expansion for filtered queries). Alternatively, raise attribute_cap for equality filters so 5% filters stay on the exact attribute path at this size.

### [medium] Throughput is one core for the whole server: flat with client concurrency and halved by a small writer
- Where: reef/benchmarks/results/single-instance.md:22
- Verdict: unverified
- Status (2026-12-19): partly fixed: stated as a limit in README and single-instance.md (the commit after 16b0e2a); no thread sweep, server unchanged
- Scenario: single-instance.md reports only '2 readers + 1 writer: 2.88 requests/s' at 100k and sequential per-workload medians. An operator sizing a production instance may read sequential qps as per-client. In fact it is the whole-server ceiling: adding clients multiplies latency and adds no throughput.
- Evidence: Reproduced on a 100k x 384 namespace with recall_check.py --extra, 8 s phases back to back on the same server. Absolute values are inflated by a load average above 15; the ratios are the point.

| Phase | Reader req/s | Reader p50 |
| --- | ---: | ---: |
| 1 ANN reader | 2.59 | 383 ms |
| 2 readers | 3.28 | 593 ms |
| 4 readers | 3.03 | 1,276 ms |
| 1 reader + writer (10-row upserts, 18 writes/s) | 1.44 | 699 ms |
| 2 readers + writer | 1.95 | 1,020 ms |

My harness re-run at 100k shows the same shape: sequential ANN 5.81 qps at p50 171 ms, against concurrency-workload readers at 2.31 req/s and p50 825 ms (published 2.88 req/s and 683 ms). At 10k: 28.5 qps sequential against 11-17 req/s with 2 readers and a writer.
- Suggested fix: State in single-instance.md and README that the per-workload qps figures are whole-server ceilings (about 6 ANN, 2-3 BM25 and under 2 hybrid queries per second at 100k x 384) and that latency grows linearly with concurrent clients. Extend the concurrency workload to sweep threads (1, 2, 4, 8), with and without the writer, and publish the table. If more throughput is needed in Python, evaluate several uvicorn worker processes over the same SQLite WAL file, after checking the per-process admission and training locks.

### [medium] /_debug/recall decodes the whole namespace: at 100k x 384 it raised peak RSS from 312 MiB to 2.4 GB and took over a minute per call
- Where: reef/reef/recall.py:21
- Verdict: unverified
- Status (2026-12-19): partly fixed: 851e6fd bounds num*top_k, result size and pending recalls and puts recall under the global cap; ground truth still decodes the whole namespace
- Scenario: VERIFICATION.md and README point operators to recall measurement, and /_debug/recall (the SDK recall() call) is the only in-product way to check ANN accuracy on real data. On a 100k namespace one call materialises every document as Python objects and runs a pure-Python exhaustive query per sample.
- Evidence: Reproduced in the recall_check.py 100k run: server peak RSS was 312 MiB before the recall calls. During two calls (num=20, top_k 10 and 100) /proc/PID/status showed VmHWM 2,438,896 kB. The two calls together took about 2.5 minutes; that timing is approximate and was taken under a load average of about 20. At 40k the same calls left a 1,020 MiB peak.

By reading: recall.py:21 is `rows = list(store.documents(db, name))`, and the ground truth at lines 46-48 is query(rows, ...) over that list for each sample.
- Suggested fix: Sample query vectors from the vectors sidecar table rather than from decoded documents, and compute ground truth through the indexed exact path (IndexedSource with rank_by kNN, i.e. Candidates(exact=True)) instead of the row-list scan. Keep the decoded-row path only for pinned or encrypted namespaces. Add the recall endpoint to the benchmark so its cost is tracked.

### [low] Ingest row in the Blowfish table is dominated by client time and understates the gap about 3x; Blowfish sub-3 ms latencies include about 1 ms of Python client
- Where: reef/benchmarks/results/single-instance.md:63
- Verdict: unverified
- Status (2026-12-19): fixed in the commit after 16b0e2a (table shows in-request and wall ingest rates; client-floor caveat)
- Scenario: The 'Ingest, docs/s including client' row uses wall_docs_per_s, which includes the Python client generating rows and serialising 7.6 MB of JSON per batch. For Blowfish that client work is about three quarters of the wall time, so the row shows a 5x gap where the servers differ by about 17x. Blowfish's figure also excludes index build, which is asynchronous there and synchronous in Reef.
- Evidence: From the published JSON: compare-bf-10k.json has ingest.docs_per_s 12,778.5 in-request against wall_docs_per_s 3,210.2; compare-reef-10k.json has 755.8 against 642.9. At 100k: 14,324.6 against 3,558.2 for Blowfish and 833.1 against 704.6 for Reef.

My re-run at 10k: Blowfish 17,411 in-request against 4,451 wall; Reef 1,020 against 868.

Client floor, measured with time.thread_time in cross.py: 0.74-0.90 ms of client CPU per request for Blowfish queries whose p50 is 1.8-2.6 ms (the server reports server_total_ms 0-1). For Reef it is about 1 ms against 30-100 ms.
- Suggested fix: Show both ingest.docs_per_s (in-request) and wall_docs_per_s in the table, and note that Blowfish indexing completes after the request returns. Add a sentence that Blowfish latencies under about 3 ms are bounded by the Python httpx client. Optionally record client thread CPU per request in summarize().

### [low] Text and hybrid workloads check only hit counts (ranking verified correct independently; the caveat can become a harness check)
- Where: reef/benchmarks/workloads.py:138
- Verdict: unverified
- Status (2026-12-19): fixed in the commit after 16b0e2a (numpy BM25 oracle: exact_fraction for bm25/bm25_filter; hybrid compared with RRF of exact legs)
- Scenario: _text and hybrid record mean_hits only, so a ranking regression in the streaming BM25 path at 100k would not show in any benchmark result. single-instance.md accordingly says 'Equal counts do not establish equal ranking'.
- Evidence: By reading: workloads.py:138 and :168 compute only len(rows).

Independent check with cross.py and cross2.py, 50 queries each at 10k and 100k: Reef top-10 IDs and order equal my numpy BM25 (k1 1.2, b 0.75, idf ln(1 + (N - n + 0.5)/(n + 0.5))) on 50/50 for BM25 and for BM25 with a cat filter. Reef equals Blowfish on 50/50 for both, and for hybrid RRF. Scores agree to float32 precision (for example 10.24189532887861 from Reef against 10.24189567565918 from Blowfish). So Reef text ranking is correct on this corpus; the harness simply does not assert it.
- Suggested fix: Add a numpy BM25 oracle (about 30 lines; the corpus tokens are whitespace-separated) to benchmarks/generate.py and report exact_fraction for bm25 and bm25_filter, as order_by and aggregate already do. For hybrid, check that the fused IDs equal RRF of the oracle BM25 list and the returned ANN list.

### [low] Stale or unsupported performance and accuracy statements in COMPATIBILITY, HANDOFF, PLAN and SESSION-HANDOFF
- Where: reef/COMPATIBILITY.md:246
- Verdict: unverified
- Status (2026-12-19): fixed in the commit after 16b0e2a (COMPATIBILITY ANN row, HANDOFF and PLAN figures corrected; SESSION-HANDOFF marked historical)
- Scenario: Readers of the top-level docs get figures that either contradict current behaviour or do not appear in the result JSON they point to. All of these lines pre-date the reviewed commit range, but the range edited these files and left them.
- Evidence: By reading and comparing with the JSON:
- COMPATIBILITY.md:246 says ANN is an 'Exact scan, so recall is 1.0 by construction'. At HEAD ANN probes IVF cells; published recall@100 values are 0.895, 0.9875 and 0.995, and I measured as low as 0.46.
- HANDOFF.md:44, PLAN.md:26 and SESSION-HANDOFF.md:115 say delete/patch by ID went '912 ms -> 2-3 ms'. baseline-10k-384.json has patch_rows p50 1,038.84 and delete 1,018.47 ms; s2-10k-384.json has 4.31 and 4.12 ms. Neither 912 nor 2-3 appears in any result file.
- PLAN.md:44 and SESSION-HANDOFF.md:118 say '10%-selective: 54 ms, recall 0.96/0.87'. The s2 JSON selectivity for that workload is 0.05005, i.e. 5%.
- SESSION-HANDOFF.md:121 says 'BM25, order-by, aggregates about 1-1.7 s'. Baseline p50 is 1,911 ms for bm25, 1,775 for bm25_filter and 2,337 for hybrid.
- HANDOFF.md:51-52 says 'ANN p50 1,225 -> 25 ms ... +57% database size ... filtered ANN is still weak'. Current 10k ANN p50 is 39.5 ms published (33.0 in my run), and the database is 148.22 MB against 79.04 at baseline, which is +88%.
- Suggested fix: Change COMPATIBILITY.md:246 to 'IVF probing by default; recall is data dependent (REEF_ANN_PROBES=all or kNN for exact)'. Replace the 912 / 2-3 ms figure with the JSON values or label it as an unsaved in-process measurement. Correct '10%-selective' to 5%. Update the HANDOFF bullet to the current single-10k.json numbers or mark it explicitly as historical S2 data.

## {'type': 'result', 'key': 'v2:80ae1d5d2846fc0b19a48157019b96da16a167360db3ccfe865808f226efacdc', 'agentId': 'a096f564ed1

Scope: reef/reef/aggregate_expr.py and the 6df9698..ae4069c changes to query.py, ranking.py, filters.py, schema.py, writes.py, legacy.py, models.py, exercised over HTTP with TestClient(create_app(tmp_db, key)). All scripts are in <scratch>/r2-aggexpr/. The repo is untouched (git status clean).

What held up (reproduced):
- No 5xx in about 30,000 fuzzed requests: fuzz1.py (4,000 random or garbage aggregate and group expressions), fuzz2.py (3,000 type-directed expressions), fuzz3.py and fuzz4.py (15,000 rank_by, order-by, filter, limit, multi-query, and rerank bodies), and reg4.py (8,000 more).
- Expression arithmetic matched an independent Fraction and big-int oracle (fuzz2.py) on every case. This covers Add, Sub, Mul, Div, Least, Greatest, Cast, DateTrunc, DatePart, and datetime Sub, including int64 and uint64 edges, nulls, pre-1970 dates, leap day, and +14:00 offsets. The only two diffs were -0.0 versus 0.0.
- The indexed and REEF_INDEX=0 scan paths returned identical results on 2,500 aggregate and ranking queries with filters (fuzz5.py).
- Against base 6df9698 (extracted into scratch), about 12,000 identical requests gave no result differences on same-status queries. Every 200-to-400 change was an intended limit: signed Attribute guard, more than 8 sort keys, array ordering, BM25 over 8,192 characters, offset 9999. Base returned 500 on 49 of these requests; head returns 400.
- Pagination, max_staleness_seconds 1..3600, $ref_new rejection in query filters, the strict kNN option (single, multi, v1), packed base64 vector columns (f32, f16, i8, wrong dimensions, NaN, garbage), null and empty-array stripping, the filterable tightening check, and rerank fields all behaved as documented (p4.py, p5.py, p8.py).
- The real legacy SDK 0.1.39 against a live Reef on a random 127.0.0.1 port (legacy_sdk.py): upsert, query, export, schema, HEAD, delete, delete_by_filter, copy, and namespace listing all passed; only recall() failed. delete_all_indexes and delete_all were not reached, because the SDK itself loops forever when given a VectorResult to upsert (Reef answered 200 each time).
- The official SDK 3.2.2 in-process (sdk3.py) worked for aggregates, group_by, rerank, multi-query, and columnar writes.

Could not verify: Distinct, CountDistinct, Cast, DateTrunc, DatePart, arithmetic, Avg, and ApproxPercentile appear in neither the reference document (section 5.3) nor the SDK 3.4.0 types, and turbopuffer.com is blocked. Their wire shapes are Reef-local.

One slip of mine: a `pip download` wrote eight wheel files into /home/user (outside the repo). I moved them into the scratch directory; /home/user is back to its original two entries.

Seven findings follow: three medium (two wrong-number cases in aggregates, one over-strict ranking guard) and four low.

### [medium] Float literal with an int/uint operand is silently rounded to an integer, giving wrong arithmetic
- Where: reef/reef/aggregate_expr.py:129
- Verdict: confirmed - Reproduced with my own script <scratch>/r2-verify-query-semantics/v1.py (in-process TestClient, rows i=10/7 int, u=10/7 uint): ["Mul","i",0.5] -> 200 [7,10]; ["Mul","i",0.4] -> 200 [0]; ["Div","i",0.4] -> 400 'Aggregate expression division by zero'; ["Add","i",1.5] -> [9,12]; ["Mul","u",2.5] -> [21,30]; reversed form ["Mul",0.5,"i"] -> [7,10]. Control cases behave correctly: ["Mul","f",0.5] and ["Mul",["Cast","float","i"],0.5] -> [3.5,5.0]. By reading reef/reef/aggregate_expr.py:128-133, literal() calls _convert(value, kind), and _convert (lines 37-41) rounds floats half away from zero for int/uint. Caveat on framing: these arithmetic operators are a Reef extension (not in the reference doc, not in SDK 3.2.2/3.4.0 AggregateBy types, not in Blowfish), so there is no upstream semantics to violate; the rounding is exercised only for Cast in tests (test_aggregate_expression_cast_rounding_and_node_limit), and no test or doc (README line 104) states that literals are rounded. It is still a silent wrong-answer footgun with a misleading error for Div, so I rate it low-to-medium rather than medium.
- Status (2026-12-19): fixed in 16b0e2a (fractional literal with integer operand is rejected with 400)
- Scenario: A user halves or scales an integer attribute in an aggregate or group expression, for example ["Mul", "price_cents", 0.5] or ["Div", "i", 0.4]. The literal is coerced to the operand's integer type by rounding half away from zero, so 0.5 becomes 1 and 0.4 becomes 0. The query returns 200 with wrong numbers, or a misleading division-by-zero error.
- Evidence: Reproduced with <scratch>/r2-aggexpr/p2.py. Rows have i=10 and i=7 (int), u=10 and u=7 (uint).
- {"s":["Distinct",["Mul","i",0.5]]} -> 200 {'s':[7,10]} (unchanged, not halved)
- ["Mul","i",0.4] -> 200 [0]
- ["Div","i",0.4] -> 400 'Aggregate expression division by zero'
- ["Add","i",1.5] -> [9,12]
- ["Mul","u",2.5] -> [21,30]
Cause, by reading: literal() calls _convert(value, kind), and _convert rounds floats for int and uint kinds.
- Suggested fix: In literal() inside compile_expression, reject a non-integral float for an integer operand: `if kind in ("int", "uint") and type(value) is float and not value.is_integer(): raise ValueError("A fractional literal requires a float operand; use Cast")`. Alternatively, promote the expression to float. Add a test for ["Mul","i",0.5].
- Verifier fix note: The suggested fix is correct and minimal: in literal(), before _convert, raise ValueError when kind in ("int","uint") and type(value) is float and not value.is_integer(). It covers both operand orders (same helper), keeps integral floats such as 2.0 working, also rejects inf/nan (is_integer() is False), and does not break any existing test in tests/test_aggregate_expr.py (they only use int literals with int operands). Prefer rejecting over promoting to float, since promotion would change the result kind used by Sum/Distinct/group keys. Also add one README sentence that a literal takes the type of its attribute operand.

### [medium] Sum over int/uint is not range-checked and returns integers outside 64 bits
- Where: reef/reef/query.py:166
- Verdict: confirmed - Reproduced with <scratch>/r2-verify-query-semantics/v1.py: three rows with i=2^63-1, u=2^64-1 -> ["Sum","i"] 200 raw body {"aggregations":{"s":27670116110564327421}}; ["Sum","u"] 200 55340232221128654845; grouped form also returns the oversized integer in aggregation_groups. Same data: ["Max",["Add","i","i"]] -> 400 'Aggregate expression overflow for int' and float ["Sum","f"] with 3 x 1e308 -> 400 'Sum exceeds the representable float range', so integer Sum is the only unchecked path. By reading reef/reef/query.py:165-168 only the float isfinite check exists. Confirmed pre-existing: `git show 6df9698:reef/reef/query.py` has the same `total = sum(values)` at line 149. The client-side impact on typed SDKs (Go/Java/TS) is inferred, not tested; the Python SDK decodes big ints fine. Hosted behaviour on overflow is not documented in the reference, so severity is low (edge of range, pre-existing), not medium.
- Status (2026-12-19): fixed in 16b0e2a
- Scenario: A namespace holds large int or uint values (counters, hashes, nanosecond timestamps) and a client runs ["Sum", attr]. The response carries a JSON integer above 2^64. Per-row Add and Mul return 400 on overflow, and float Sum returns 400 on overflow, so integer Sum is the one unchecked path. Typed clients that decode into int64, uint64, or double would overflow or lose precision; that impact is inferred, not tested.
- Evidence: Reproduced with <scratch>/r2-aggexpr/p9.py and p2.py. Three rows with i=2^63-1 and u=2^64-1:
- {"si":["Sum","i"]} -> 200, raw body {"aggregations":{"si":27670116110564327421},...}
- ["Sum","u"] -> 55340232221128654845
- three rows of -2^63 -> -27670116110564327424
- same data, ["Max",["Add","i","i"]] -> 400 'Aggregate expression overflow for int'
- float ["Sum","f"] with 3 x 1e308 -> 400 'Sum exceeds the representable float range'
The unchecked `total = sum(values)` was already present at 6df9698; the new overflow checks did not extend to it.
- Suggested fix: Carry the expression kind in the spec tuple from _aggregate_spec. In the Sum branch of _aggregates, raise ValueError("Sum exceeds the 64-bit integer range") when kind is int or uint and the total falls outside that kind's range (reuse aggregate_expr._checked). Add boundary tests at 2^63-1 and 2^64-1.
- Verifier fix note: Suggested fix is correct. _aggregate_spec builds 3-tuples in two places (query.py:133 and :144) and only _aggregates unpacks them (line 150), so adding kind as a 4th element is a 3-line change; then in the Sum branch `if kind in ("int","uint"): _checked(total, kind)` (import _checked or expose a public name from aggregate_expr). Skip the check when kind is None (e.g. Sum over id) or float. Note that ["Sum",["Sub",dt,dt]] has kind "int" and gets covered automatically.

### [medium] Signed Attribute inside Max is rejected unless Max also contains a non-negative numeric literal
- Where: reef/reef/ranking.py:254
- Verdict: confirmed - Reproduced with <scratch>/r2-verify-query-semantics/v2.py (attribute n inferred as int from JSON integers; schema endpoint reports type int): rank_by ["Max",[["Attribute","n"],["txt","BM25","coral"]]] -> 400 'Attribute scores require uint or protected signed numeric attributes'; ["Max",[["Attribute","n"]]] -> same 400; ["Sum",[bm25,["Max",[["Attribute","n"]]]]] -> same 400; ["Max",[["Attribute","n"],0]] -> 200; Saturate wrapper -> 200. By reading: reef/reef/ranking.py:254 `clamp = op == "Max" and any(type(term) in (int, float) and term >= 0 ...)`. Reference section 5.2 (turbopuffer-api.md line 319) says signed types 'must be wrapped in Max or Saturate' with no literal requirement, and its score grammar (lines 311-322) has no bare-number expression at all. Blowfish crates/bf-engine/src/query.rs:529 guards every Max child (`guarded || matches!(rank, RankBy::Max(_))`). SDK custom.py (both installed 3.2.2 line 71 and the 3.4.0 copy) types Max as Sequence[RankByText], and RankByText has no numeric member, so the only form Reef accepts is outside the SDK's static types. Regression confirmed: `git show 6df9698:reef/reef/ranking.py` had no guard at all (accepted everything); the guard came in b57a46c, and tests/test_query_validation.py:52 deliberately asserts that ["Max",[-1,value]] is rejected. Also COMPATIBILITY.md is self-contradictory on this (line 35 says signed Attribute is accepted unwrapped, line 262 says it needs protection).
- Status (2026-12-19): fixed in 16b0e2a (every Max child is protected; Max clamps at 0)
- Scenario: A user follows reference section 5.2 ("signed types (int, float) must be wrapped in Max or Saturate or they are rejected") and sends rank_by ["Max", [["Attribute","n"], ["txt","BM25","coral"]]], or ["Sum", [bm25, ["Max", [["Attribute","n"]]]]], where n was inferred as int from JSON integers. Reef returns 400. Base 6df9698 accepted these, and Blowfish guards every child of Max.
- Evidence: Reproduced with <scratch>/r2-aggexpr/p7.py and p3.py.
- {"rank_by":["Max",[["Attribute","n"],["txt","BM25","coral"]]],"limit":2} -> 400 'Attribute scores require uint or protected signed numeric attributes'
- ["Max",[["Attribute","i"]]] -> the same 400
- ["Max",[["Attribute","n"],0]] -> 200
By reading: ranking.py:254 sets `clamp = op == "Max" and any(type(term) in (int, float) and term >= 0 ...)`. Blowfish crates/bf-engine/src/query.rs line 529 uses `guarded || matches!(rank, RankBy::Max(_))`. SDK 3.4.0 types/custom.py types Max as Sequence[RankByText] with no bare-number member, so the only form Reef accepts fails the SDK's own static typing. Whether hosted turbopuffer accepts Max without a literal could not be checked.
- Suggested fix: Guard all children of Max, as the reference and Blowfish do: `clamp = op == "Max"`. Update test_signed_attribute_ranking_requires_protection; its ["Max", [-1, value]] case would then be accepted. If only the final score's sign matters, validate that separately.
- Verifier fix note: `clamp = op == "Max"` is the right minimal fix and matches the reference and Blowfish; update test_query_validation.py line 52 (drop the ["Max",[-1,value]] rejection case) and fix COMPATIBILITY.md line 35. Caveat the reviewer only hinted at: after the change, a Max with no non-negative child (e.g. ["Max",[["Attribute","n"]]] with n<0) yields negative $dist rows, because rank() at ranking.py:365 only drops score == 0. If the 'scores are non-negative' invariant matters, additionally drop rows with score <= 0 for score-expression ranking, or clamp the Max result at 0; either is a one-line follow-up and should be decided explicitly rather than by requiring a literal the wire grammar does not have.

### [low] Legacy SDK 0.1.x recall() gets 405 because the recall endpoint only accepts POST
- Where: reef/reef/api.py:421
- Verdict: confirmed - Reproduced in-process (v2.py): GET /v1/namespaces/a/_debug/recall?num=2&top_k=2 -> 405 {"detail":"Method Not Allowed"}; POST same path -> 200 {avg_recall:1.0,...}. By reading the legacy SDK source the other reviewer unpacked (sdk-0.1.39/turbopuffer/namespace.py:484): recall() calls make_api_request('namespaces', name, '_debug', 'recall', query={'num','top_k'}) with no payload, and backend.py:62-65 uses GET when method is None and payload is None. reef/reef/api.py:421 registers only @app.post for this path and legacy.py registers no recall route. The non-standard error body is also confirmed by reading: api.py has no exception handler for Starlette HTTPException (handlers at lines 164-209 cover only Forbidden, RequestValidationError, ValueError, etc.), so 404/405 use FastAPI's {"detail"} shape. I did not re-run the real 0.1.39 SDK against a live server; the method choice is proven by reading the SDK. Scope note: the reference lists only POST for recall and README line 98 does not claim recall for the legacy surface, but PLAN.md line 36 explicitly says to validate against an actual 0.1.x client, so this is a genuine low-severity gap, not a regression (route untouched in the range).
- Status (2026-12-19): fixed in 851e6fd (GET /v1/namespaces/{name}/_debug/recall with query parameters; not re-run against the real 0.1.x SDK)
- Scenario: A client on the legacy Python SDK (0.1.39) calls ns.recall(num=20, top_k=10). That SDK sends GET /v1/namespaces/{ns}/_debug/recall?num=20&top_k=10. Reef registers only POST, so it returns 405 with FastAPI's {"detail":"Method Not Allowed"} body instead of the {status, error} shape. The route was not changed in this range, but it falls under the legacy-SDK lens.
- Evidence: Reproduced with the real turbopuffer==0.1.39 SDK (isolated venv in scratch) against a live Reef on a random 127.0.0.1 port: <scratch>/r2-aggexpr/legacy_sdk.py printed 'FAIL recall -> APIError error (HTTP 405)'. Confirmed in-process with p9.py: GET recall -> 405 {"detail":"Method Not Allowed"}; POST recall -> 200. The legacy SDK calls reached before the run was stopped (upsert, query, export, schema, HEAD, delete, delete_by_filter, copy, listing) succeeded.
- Suggested fix: Add a GET handler on V1 + "/_debug/recall" that reads num and top_k (and optional filters) from query parameters and calls the same recall.evaluate path. Add a legacy test for it.
- Verifier fix note: Suggested fix is right; implementation detail to get right: query-string values arrive as strings, so the GET handler must convert num/top_k to int (and reject non-integers with 400) before calling recall.evaluate, and should not depend on the JSON `payload` dependency. Simplest: `@app.get(V1 + "/_debug/recall")` building body = {k: int(v) for k in ("num","top_k") if present} then sharing the synchronous branch of evaluate_recall. Optionally add a Starlette HTTPException handler so 404/405 return {status:"error", error:...}, which legacy and current SDKs both parse.

### [low] A multi-query with 9 to 16 kNN subqueries is permanently rejected with 400
- Where: reef/reef/admission.py:34
- Verdict: confirmed - Reproduced with v2.py: 8 filtered kNN subqueries -> 200; 9 -> 400 'Query requires more than 16 slots'; 16 -> same 400; 16 ANN subqueries -> 200; 17 ANN and 17 kNN subqueries -> 400 with the slots message rather than the count error (0 subqueries does get 'Expected one to sixteen queries'). By reading: reef/reef/admission.py:20-24 charges 1 + is_knn per subquery, line 34 raises ValueError when weight > 16 (even for pinned namespaces; tests/test_admission.py:47 asserts this), and store.py:269 passes slots(body) unclamped. Reference lines 374 and 581 allow up to 16 subqueries of any kind, and line 384 only says each subquery counts against the concurrency limit, so the request is valid upstream. This is a deliberate, documented choice (README line 102 'A request over budget gets HTTP 400'; COMPATIBILITY.md line 108), so it is a known limitation rather than an accident, but the consequence the reviewer describes (a permanently failing valid request, non-retryable) is real. Low severity is appropriate. Side observation proven by reading: the reference (lines 308, 582) also says aggregations cost 4 slots, which slots() does not charge.
- Status (2026-12-19): fixed in 16b0e2a
- Scenario: The reference (sections 5.5 and 12) allows up to 16 subqueries per multi-query. Reef charges 2 slots per kNN subquery and reserves them as a unit, so 9 or more kNN subqueries exceed the 16-slot budget. The request is refused with 400 on every attempt, not queued or answered 429. The README documents "a request over budget gets HTTP 400", so this is a deliberate choice that still rejects a request the reference allows. Seventeen plain subqueries also get the slots message instead of the 'one to sixteen' count error.
- Evidence: Reproduced with <scratch>/r2-aggexpr/p7.py.
- 8 filtered kNN subqueries -> 200
- 9 filtered kNN subqueries -> 400 'Query requires more than 16 slots'
- 16 filtered kNN subqueries -> the same 400
- 16 ANN subqueries -> 200
By reading: admission.py slots() sums 1 + is_knn per subquery, and admit() raises ValueError when weight > LIMIT.
- Suggested fix: Clamp the reserved weight to the budget so an oversized but valid multi-query takes the whole namespace budget: `weight = min(slots(body), LIMIT)` in Store.admit_query. Validate the 1..16 subquery count before admission so 17 subqueries get the count error.
- Verifier fix note: `weight = min(slots(body), LIMIT)` in Store.admit_query (store.py:269) is correct and minimal: an oversized multi-query then takes the whole namespace budget and queues/429s like any other request. The separate 'validate the count before admission' step is unnecessary: once clamped, a 17-subquery body is admitted and then rejected by the existing count checks (models.py:411-414 / query.py:431-432) with the proper message. Keep the ValueError in QueryGate.admit as an internal invariant, and update README line 102 and COMPATIBILITY.md line 108 ('Combined requests over budget return 400').

### [low] Several requests the reference treats as invalid are still accepted with 200
- Where: reef/reef/query.py:336
- Verdict: confirmed - All six behaviours reproduce (v2.py), but only two are real validation gaps and the title overstates the reference. (a) group_by + offset:1 -> 200 [{'s':'y','c':3}]: NOT a bug as filed; it is deliberate and documented (COMPATIBILITY.md line 311, test test_aggregation_offset_requires_group_by_and_pages_groups), and ungrouped aggregate + offset already returns 400 'Aggregation offset requires group_by'. It does contradict reference line 285 ('Not for aggregations'), so at most a documented divergence. (b) top_k/limit on an ungrouped aggregation -> 200, ignored: the reference does not call this an error (limit is listed as required); harmless. (c) rank_by ["nope","asc"] -> 200 with all 7 rows: real gap; Blowfish query.rs:431-440 rejects via attribute() ('unknown attribute'), and Reef itself rejects unknown names in aggregates, limit.per, include_attributes and BM25. (d) ["nope","ANN",[1,0]] and the kNN form -> 200 {'rows': []}: real gap and the most harmful one (a typo in the vector column name silently returns no results); Blowfish query.rs:457-473 rejects; by reading ranking.py:193-204, _dense on an unknown field gets vector_type None, skips the dimension check and returns [] because no row has the field. (e) extra keys in Saturate/Decay params -> 200: matches Blowfish (query.rs:601 parameter() ignores unknown keys) and the reference is silent; not a bug. (f) BM25 of 8192 x 'é' (16,384 bytes) -> 200, 8193 chars -> 400 'exceeds 8192 characters': the reference limit (line 591) has no unit and Reef's error message says characters; ambiguous, not a bug. Net: confirmed for (c) and (d) only, low severity.
- Status (2026-12-19): fixed in 16b0e2a for the confirmed parts (c) and (d): unknown rank_by attributes and vector columns return 400; (a), (b), (e), (f) unchanged by design
- Scenario: A client relying on server-side validation gets silent success on requests the reference marks as errors or leaves undefined: (a) offset on a group_by aggregation (section 5.1 says offset is "not for aggregations"); (b) limit or top_k on an ungrouped aggregation, silently ignored; (c) ordering by an unknown attribute; (d) ANN on an unknown attribute, which returns empty rows; (e) unknown keys in Saturate or Decay params; (f) BM25 length counted in code points, so a 16,384-byte query passes while Blowfish counts bytes.
- Evidence: Reproduced with <scratch>/r2-aggexpr/p7.py, p2.py, and p3.py.
- {"aggregate_by":{"c":["Count"]},"group_by":["s"],"offset":1} -> 200
- {"aggregate_by":{"c":["Count"]},"top_k":1} -> 200
- rank_by ["nope","asc"] -> 200 with all rows
- ["nope","ANN",[1,0]] -> 200 []
- ["Saturate",["Attribute","u"],{"midpoint":1,"extra":1}] -> 200
- ["txt","BM25","é"*8192] -> 200
- Suggested fix: In _single, reject offset (and limit or top_k without group_by) on aggregate queries if strict parity is wanted, or record the divergence in COMPATIBILITY.md. Call _known_attributes for order-by fields in _attribute_sort and for the vector field in _dense. Reject unknown keys in Saturate and Decay params. Measure BM25 length with len(query.encode()) if the limit is meant as bytes.
- Verifier fix note: Fix only (c) and (d). `_known_attributes` lives in query.py, which imports ranking, so it cannot be called from ranking._attribute_sort/_dense without a circular import; either validate in query._single before calling rank() (rank_by order keys and the ANN/kNN field against schema, allowing 'id'), or inline `if field != 'id' and field not in schema: raise ValueError(f"Unknown attribute {field!r}")` in ranking. Be careful that unit tests call rank(rows, ..., schema=None) directly; do the check at the query layer to avoid breaking them, and make sure the indexed/partitioned dense path (source.select) is covered by the same check since it may not reach _dense. For (a) leave the code and note the divergence from section 5.1 in COMPATIBILITY.md's divergence list; leave (b), (e), (f) alone.

### [low] Local reranking_tokens counts the query once, not once per candidate, and is non-zero with no candidates
- Where: reef/reef/models.py:311
- Verdict: confirmed - Reproduced with <scratch>/r2-verify-query-semantics/v3.py: rerank_by {model:'local/lexical-v1', query:'coral reef 3'} over 3 three-token passages -> performance.reranking_tokens 12 (reference formula: 3*3 + 9 = 18); with a BM25 query matching nothing -> rows [] and reranking_tokens 3 (the query's own tokens); direct call models._scores(LEXICAL, 'coral reef 3', []) -> ([], 3), whereas the remote branch returns ([], 0) for no passages (models.py:327-328), so the two paths are inconsistent with each other. By reading reef/reef/models.py:309-317 (`count = terms.total()` then += each passage) and :343 (`_estimated_tokens(text) + sum(...)`). Reference line 407: reranking_tokens 'counts the query once per candidate plus the candidate text'. Caveats: the lexical model is a Reef-local extension and the provider-reported usage path is unaffected; the current numbers are pinned by tests/test_local_extensions.py:49-51 (lexical 5, remote estimate 6), so this was a deliberate choice that diverges from the documented hosted formula. Impact is accounting only; low is right. Related stale doc proven by reading: COMPATIBILITY.md line 44 still says the rerank response omits reranking_tokens/reranking_ms while line 341 says they are reported.
- Status (2026-12-19): fixed in 16b0e2a
- Scenario: An operator uses performance.reranking_tokens for cost accounting or to compare with hosted numbers. Reference section 5.6 says the count is "the query once per candidate plus the candidate text". The local lexical model and the byte-estimate fallback add the query once in total, and the local model reports the query's tokens even when nothing was reranked.
- Evidence: Reproduced with <scratch>/r2-aggexpr/p5.py.
- Query 'coral reef 3' (3 tokens) over 3 passages of 3 tokens each -> reranking_tokens 12; the reference formula gives 18.
- A rerank with zero candidates (BM25 'zzz') -> reranking_tokens 1.
By reading: _scores starts `count = terms.total()` and adds each passage; the fallback is `_estimated_tokens(text) + sum(map(_estimated_tokens, passages))`.
- Suggested fix: Use `count = len(passages) * terms.total() + sum(passage tokens)` for the local model, and `len(passages) * _estimated_tokens(text) + sum(...)` for the estimate, so zero candidates report 0.
- Verifier fix note: Suggested fix is correct and minimal: lexical `count = len(passages) * terms.total() + sum(passage token counts)`, fallback `len(passages) * _estimated_tokens(text) + sum(map(_estimated_tokens, passages))`; zero candidates then yield 0 on every path. Update the two expected values in tests/test_local_extensions.py (lexical 5 -> 6; remote estimate 6 -> 7 for query 'red' and passages 'red reef', 'coral kelp') and delete the stale COMPATIBILITY.md line 44.

## {'type': 'result', 'key': 'v2:e049f411d12254d2844f178a911d9f73813e78b785b9f1d8a6a4a1c23a136700', 'agentId': 'a51aa32a727

I ran HEAD ae4069c under uvicorn on random loopback ports with fresh REEF_DBs, driving it with the official turbopuffer Python SDK 3.2.2. Docker has no daemon here, so the Dockerfile and compose points are by reading only. All scripts and logs are in <scratch>/r2-ops/; the repository is unmodified.

What held up (all reproduced):
- Workload: schema, 20k x 128 ingest in 6 s, ANN, kNN, BM25, hybrid, filters, aggregates, patches, deletes, filter writes, copy, branch, recall and async copy all worked.
- SIGTERM during writes: the in-flight write finished, exit took 1.9 s, and all 27 acked batches were present after restart. A separate SIGTERM waited 6.7 s for a sync copy and an async copy to finish.
- SIGKILL during writes with a pending async copy: all 15 acked batches were present, one unacked batch had committed (at-least-once), and the copy was recovered at startup.
- `python -m reef.index check` reported 0 problems after every crash, restore and upgrade.
- Live backup: 4.4 s for 617 MB while writes continued (max write latency 0.65 s). The restored copy matched live on counts, ANN, kNN, BM25 and branch lineage, and the backup detects a corrupted database (rc=1).
- Memory: RSS stayed flat at 342-359 MB over 2,000 mixed sequential requests, with threads and fds stable.
- Two workers on one DB: no corruption or stale pinned reads (60 concurrent writes, 0 of 120 stale, cross-worker async polling fine), but it is not prevented.
- Upgrade from an 8f3e401 database (100k docs, 303 namespaces): results were identical to the old engine, and repeated SIGKILL during backfill was safe.
- Logs contain no API keys or request bodies. Startup fails fast on a read-only directory or a missing key, and a missing data directory is created.

What would bite an operator is in the findings: unbounded scan concurrency and memory, WAL growth under sustained traffic, no space reclamation plus a dead end when the disk fills, a pending operation that blocks startup, silent blocking startup backfill, a /healthz that goes slow under load but stays green on a full disk, thin logging and no metrics, and backup temp-file leaks.

One observation I did not turn into a finding: 6 concurrent fast-query clients plus a writer gave p50 423 ms against roughly 25-60 ms single-client. The machine was shared with other reviewers, so treat that as noisy.

### [high] No global bound on scan-query concurrency or memory, and no timeout or cancellation: 45 concurrent aggregates on 20k-doc namespaces reached 4.2 GB RSS and stalled the service
- Where: reef/reef/admission.py:6
- Verdict: unverified
- Status (2026-12-19): partly fixed: global query cap (851e6fd) and cooperative deadline (16b0e2a); no per-query memory budget, and one numpy or SQLite call is not interruptible
- Scenario: Admission is per namespace (16 slots), and aggregate, group_by, order-by and filter-write queries decode the whole namespace per request. A dashboard or batch job that sends a few dozen such queries across three namespaces, each within its own 16-slot limit, multiplies a 51 MB namespace into gigabytes of Python objects and saturates the GIL. Clients then hit the SDK's 60 s timeout and retry (default 4 retries) while the server keeps executing the abandoned requests, so load amplifies. On a larger namespace this ends in an OOM kill of the only instance.
- Evidence: Reproduced.
- starve.py read (45 threads over 3 namespaces of about 20k x 128 docs, 51 MB logical each): server RSS 4,216 MB, only 13 queries finished in 25 s, the rest hit the 120 s client timeout, and /healthz timed out (>10 s).
- readers_load.py with 12 threads on one namespace: 34 s per query against 0.82 s alone, VmHWM 1.66 GB.
- Abandoned requests: 8 curl calls with -m 0.3 on an aggregate. After every client had gone, the server used 8.5 CPU-seconds and RSS climbed to 1,015 MB over the next 10 s, with 0 log lines written.
- SDK defaults read from turbopuffer/_constants.py: timeout 60 s, max_retries 4.
- The machine was shared with other reviewers, so the latencies are noisy; the RSS figures are not.
- Suggested fix: Add a process-wide semaphore in QueryGate for queries that take a scan path, sized by a setting such as REEF_MAX_SCANS (default about the CPU count), returning the existing 429 QueryBusy when it is full. Add `--limit-concurrency` to the uvicorn CMD and `mem_limit` in compose.yaml. Optionally check `request.is_disconnected()` or a deadline between scan batches so abandoned work stops.

### [medium] WAL is never explicitly checkpointed: under sustained overlapping traffic it grows without bound until the server goes idle
- Where: reef/reef/store.py:212
- Verdict: unverified
- Status (2026-12-19): fixed in 851e6fd (TRUNCATE checkpoint past REEF_WAL_CHECKPOINT_BYTES, default 64 MiB; continuously overlapping long readers can still defer it)
- Scenario: Every transaction opens and closes its own connection, so the WAL is only reset when the last connection closes (an idle moment) or when a PASSIVE auto-checkpoint happens to find no reader. A service with continuous query traffic plus ingestion never reaches that state, so reef.sqlite3-wal grows with every write. Disk usage climbs with no relation to data size, and when the volume fills the full-disk dead end and the startup crash loop in the next two findings follow.
- Evidence: Reproduced.
- 3 overlapping scan readers plus one 500-doc writer: the WAL grew linearly to 172.7 MB in 60 s while only about 20k docs were written, and dropped to 0 only after the readers stopped.
- 6 fast ANN/BM25 clients plus a 200-doc writer: 125 MB at 60 s, one lucky reset, then 104 MB again by 90 s.
- Pure-SQLite reproduction of the same connection pattern (walfix.py base): 756 MB of WAL in 20 s.
- By reading: the only pragmas in reef/ are journal_mode=WAL and foreign_keys. There is no wal_checkpoint, journal_size_limit or wal_autocheckpoint anywhere.
- Suggested fix: Run `PRAGMA wal_checkpoint(RESTART)` (or TRUNCATE) with a busy_timeout on a dedicated connection whenever the -wal file exceeds a threshold such as 64 MB, preferably from a small background thread so writers are not throttled, and set `PRAGMA journal_size_limit`. In walfix.py fix this held the WAL at 35 MB against 756 MB; it cost writer throughput when run inline, which is why a background thread is better.

### [medium] Deleted data never frees disk, and a full disk is a dead end: writes and namespace DELETE return 503, backup fails, and the cause is never logged
- Where: reef/reef/api.py:210
- Verdict: unverified
- Status (2026-12-19): partly fixed: storage errors are logged (851e6fd); deleted data still never frees disk and there is no VACUUM or reclaim procedure
- Scenario: The database is created with auto_vacuum=0 and nothing in the code or docs runs VACUUM, so the file only ever grows. When the volume fills (large WAL, large copy, index backfill at +39%), every write gets a retryable 503. The operator's natural remedy, deleting a namespace through the API, also gets 503 because the delete needs WAL space, and would not shrink the file anyway. `python -m reef.backup` fails too because it needs a full copy on the same volume. The server log shows only `503 Service Unavailable` access lines with no reason, and /healthz stays 200.
- Evidence: Reproduced.
- Deleting 7 namespaces from a 649.7 MB database left the file at 649.7 MB with 124,974 of 158,613 pages free (79%). Later writes do reuse those pages.
- full_test.sh on a 40 MB tmpfs: upserts returned 503 `Storage unavailable` with no Retry-After, a one-id delete returned 503, DELETE /v2/namespaces/fa returned 503, reads returned 200, /healthz returned 200, and `python -m reef.backup` exited 1 with `database or disk is full`.
- The server log for that run has no non-access line during the outage.
- By reading: the handler at api.py:209-211 returns the 503 for any sqlite3.OperationalError without logging it.
- Suggested fix: Log the exception in the OperationalError handler with method and path, for example `logger.error("storage error on %s %s: %s", request.method, request.url.path, exc)`. Add a documented maintenance command such as `python -m reef.maintenance vacuum` (VACUUM, or `VACUUM INTO` for a compact copy), or create new databases with `auto_vacuum=INCREMENTAL` and run `PRAGMA incremental_vacuum` after namespace deletes. Document free-space headroom (WAL plus one backup copy) and expose database, WAL and freelist sizes in a metrics or status endpoint.

### [medium] A pending async operation that fails with a storage error stops the server from starting (crash loop)
- Where: reef/reef/operations.py:181
- Verdict: unverified
- Status (2026-12-19): fixed in 851e6fd (recover() logs and marks the operation failed; startup continues)
- Scenario: An async copy hits a full disk. `run()` retries, logs `left pending for recovery` and leaves the pending row. On the next restart, `create_app` calls `operations.recover`, which calls `complete()` with no exception handling. The same OperationalError propagates out of the app factory and the process exits. With `restart: unless-stopped` this loops, and reads, which worked before the restart, are now down too. The only way out is manual SQL on the pending table. The client meanwhile polls `running` indefinitely. Any other exception from `complete()` at startup, such as `database is locked` beyond 15 s, has the same effect by reading.
- Evidence: Reproduced with poison.sh on a 40 MB tmpfs: 4,500 docs written, then an async copy returned 202. The server log shows `sqlite3.OperationalError: database or disk is full` and `Operation ... left pending for recovery`; the poll after 10 s still said `running`. Two restart attempts both exited rc=1 with the traceback operations.py:185 recover -> :147 complete -> store.py:453 write -> :350 copy -> index.py:523 clone -> `database or disk is full`, and /healthz was unreachable.
Separately measured: a recovered copy of 19.5k docs delayed readiness to 3.6 s (0.5 s without it), since recovery runs before the socket is bound.
- Suggested fix: In `recover()`, call `run(store, token)` instead of `complete()`, or wrap each token in try/except that logs and continues, so a failing operation stays pending (or is marked failed after N attempts) without aborting startup. Better still, run recovery in a background thread after the server is listening.

### [medium] Upgrade backfill and recovery run inside the app factory before the port opens: silent, ignores SIGTERM, and makes no progress if killed
- Where: reef/reef/api.py:136
- Verdict: unverified
- Status (2026-12-19): open (backfill and recovery still run synchronously in create_app before the port opens, without progress logging)
- Scenario: The first start after upgrading from a pre-index build rebuilds every namespace synchronously in `create_app`, one write transaction per namespace, before uvicorn binds. The operator sees a process that listens on nothing and logs nothing. The Dockerfile HEALTHCHECK (start-period 5 s, 3 retries at 10 s) would mark the container unhealthy after roughly 30-35 s, so the README's `docker compose up --build --wait` should report failure for anything beyond a few tens of thousands of docs (by reading; no Docker daemon here). Any supervisor that kills on a failed start probe, or `docker stop` with its 10 s grace, restarts the largest namespace's rebuild from zero every time. Ordinary restarts also scale with namespace count.
- Evidence: Reproduced with a database built by 8f3e401 code via git archive (100k docs x 128 dims, 303 namespaces, 397 MB).
- HEAD needed 77.8 s before /healthz answered. The port was not listening throughout, up1.log has no lines before `Started server process`, and the file grew to 551 MB (+39%) with WAL up to 78 MB.
- Results afterwards matched the old engine (kNN, BM25, filter, counts) and index check reported 0 problems.
- SIGTERM 12 s into the backfill: the process exited 53.1 s later, after finishing the backfill and starting up.
- SIGKILL at 10 s, three times in a row: 0 rows in index_meta after each round, because the first namespace (60k docs) never commits. An uninterrupted run then took 64.5 s and was correct.
- An already upgraded database with 3,000 small namespaces: `create_app` took 10.3-11.4 s on every start. cProfile puts 11.68 s of 11.72 s in `index.backfill` (a write transaction plus `maintain` per namespace, about 3.5 ms each).
- Two workers on the old database: the losing worker died twice with `database is locked` before coming up.
- Suggested fix: Log one line per namespace in `backfill` (name, doc count, elapsed) and a start and end summary. Skip the write transaction and `maintain` for namespaces whose index is already valid and has no pending generation, using one read query. Either move backfill to a background thread after startup (queries already fall back to scans when the index is not valid), or keep it blocking and raise the HEALTHCHECK `--start-period` and add `stop_grace_period` in compose.yaml. For very large namespaces, commit the rebuild in batches so an interrupted upgrade resumes.

### [medium] /healthz shares the request thread pool and only proves a read works: it stalls under load and stays green when writes are impossible
- Where: reef/reef/api.py:215
- Verdict: unverified
- Status (2026-12-19): fixed in 851e6fd (async probe on its own thread, cached 1 s, x-reef-writable header)
- Scenario: `health()` is a sync endpoint, so it runs in the same 40-thread pool as every request handler and opens its own SQLite read transaction. When that pool is full of writers waiting on the SQLite write lock (up to 15 s each) or of slow scans, the probe queues behind them and exceeds the Dockerfile's 2 s timeout, so a busy but functional instance is reported unhealthy. The same probe returns 200 while every write fails, so it cannot be used as readiness.
- Evidence: Reproduced.
- starve.py write (three sequential 20k-doc copies plus 45 small writers on other namespaces): /healthz samples of 5.16 s and 6.6 s, 3 of 9 over 2 s; 17 of the small writes got 503 after the 15 s busy timeout.
- starve.py read (45 scans): /healthz took 4.05 s, then timed out at 10 s twice.
- /healthz returned 200 in 3 ms while an external process held the write lock and a write got 503 after 15.09 s.
- /healthz returned 200 with the disk full, and 200 on a database with 9 corrupted regions where queries returned 500.
- By reading: Dockerfile line 13 uses urlopen with timeout=2.
- Suggested fix: Make /healthz an `async def` liveness endpoint that does no blocking work, or run its DB check on a dedicated single-thread executor with a 1 s timeout. Add a separate /readyz that checks read and write ability (for example `BEGIN IMMEDIATE; ROLLBACK` with a short timeout, plus free-space and WAL-size thresholds), and point the HEALTHCHECK at whichever matches the restart policy.

### [medium] Observability gaps: storage errors are not logged, access lines have no timestamp or duration, abandoned requests leave no trace, and there are no metrics
- Where: reef/reef/api.py:209
- Verdict: unverified
- Status (2026-12-19): partly fixed: storage errors and probe/recovery failures are logged (851e6fd); no access timestamps or durations, no abandoned-request trace, no metrics
- Scenario: An operator diagnosing slow or failing requests has only uvicorn's default access log. It does not say how long a request took or when it happened unless the container runtime adds a timestamp. It cannot say why a 503 occurred, and it omits requests whose client disconnected. There is no way to scrape request rates, latencies, database, WAL or freelist size, index backlog or pending operations. The compose file also sets no log rotation, while the healthcheck alone adds a line every 10 s.
- Evidence: Reproduced.
- Lock test: a write that returned 503 after 15 s produced exactly one line, `INFO: 127.0.0.1:52082 - "POST /v2/namespaces/locktest HTTP/1.1" 503 Service Unavailable`, with no cause, timestamp or duration.
- The disk-full run logged nothing but access lines.
- 8 aborted scan requests that consumed 8.5 CPU-seconds added 0 log lines.
- GET /metrics, /readyz and /version all returned 404 with the admin key.
- Unhandled errors such as sqlite3.DatabaseError are logged with a full traceback but answered as text/plain `Internal Server Error`, not the JSON error shape.
- Positive: grepping a.log for the API key, a wrong key and a `source_api_key` value found 0 matches.
- By reading: compose.yaml has no `logging:` options, and it does not pass through REEF_INDEX, REEF_ANN_PROBES, REEF_EMBED_CONCURRENCY, REEF_EMBED_MAX_BATCH_SIZE or REEF_EMBED_MAX_INPUTS, which the code reads, so setting them in the shell is silently ignored under compose.
- Suggested fix: Add a small HTTP middleware that logs method, path, status, duration and the exception class for 5xx responses, and logs when a request is abandoned. Ship a `--log-config` with timestamps. Add an admin-only /metrics endpoint (Prometheus text) with request counts and latency by route and status, active scans, database, WAL and freelist bytes, pending operations and per-namespace index generation backlog. Add `logging: {options: {max-size: 10m, max-file: "3"}}` and the missing env vars to compose.yaml, and a catch-all exception handler that returns `{"status":"error",...}` JSON with 500.

### [medium] An interrupted backup leaves a full-size snapshot directory in the data volume, and nothing cleans it up
- Where: reef/reef/backup.py:14
- Verdict: unverified
- Status (2026-12-19): fixed in 851e6fd (.reef-backup-<pid>-* staging, stale cleanup, SIGTERM handler, --output)
- Scenario: `python -m reef.backup` writes a complete copy into a `tempfile.TemporaryDirectory` beside the database and then streams it to stdout. If the process is terminated (cron `timeout`, an interrupted `docker compose exec`, a broken pipe followed by a kill, an OOM), Python's default SIGTERM handling skips cleanup and the `tmpXXXX/snapshot.sqlite3` stays on the data volume. Each failed scheduled backup adds another database-sized directory until the volume fills, which leads to the full-disk and startup-crash findings above. The stdout redirect also leaves a truncated or empty snapshot file that looks like a backup.
- Evidence: Reproduced.
- SIGTERM 1.5 s into a backup of an 886 MB database: rc=143, and `a/tmprh8hzb0s` (846 MB) remained next to reef.sqlite3. By reading, neither startup nor a later backup removes it.
- The first backup attempt, which failed for an unrelated reason, left a 0-byte snap.sqlite3.
- A successful snapshot is the same size as the live file. I did not measure one from a database with free pages; by reading, the online backup API copies pages as they are and `python -m reef.backup` never compacts.
- With the volume full, the backup exited 1 with `database or disk is full`.
- Positive: the backup did not block writers (max write latency 0.65 s during a 4.4 s backup), and it fails with rc=1 on a corrupted database.
- Suggested fix: In backup.py, install a SIGTERM handler that raises SystemExit so the context manager cleans up. Use a recognisable prefix such as `.reef-backup-` and delete stale ones at the start of each run. Add an `--output PATH` option that writes directly to the target (optionally with `VACUUM INTO` for a compact copy) through a temp name and atomic rename, so it need not stage on the data volume and a failed run never leaves a plausible-looking file.

### [low] Running more than one process on a database is documented as unsupported but nothing prevents it
- Where: reef/reef/api.py:135
- Verdict: unverified
- Status (2026-12-19): fixed in 851e6fd (flock on <db>.lock; second server fails at startup; advisory, may not work on NFS)
- Scenario: An operator adds `--workers 2`, or a deploy briefly runs the old and new containers on the same volume. Nothing refuses the second process. In my tests SQLite locking kept the data correct, but the per-process state (16-slot admission gate, training lock, pinned pools) is silently doubled, and during an upgrade backfill the second worker crash-loops.
- Evidence: Reproduced with `--workers 2`.
- mw_test.py: 60 concurrent writes over 6 connections all returned 200 and the row count matched; 0 of 120 stale reads on a pinned namespace; an async copy polled across workers went running then finished; index check reported 0 problems.
- On the old-format database: `Child process died` twice with `sqlite3.OperationalError: database is locked` before both workers were up at about 55 s; results were correct afterwards.
- By reading: `create_app` takes no lock, and the 16-slot limit is per process (admission.py).
- Suggested fix: In `Store.__init__`, or in `create_app` only so the CLI tools still work, take a non-blocking exclusive `fcntl.flock` on `<db>.lock` held for the process lifetime, and exit with a clear message if it is already held (`Another Reef process is using <path>; run one process per database`).

### [low] The index CLI is not safe to point at arbitrary files: `check` migrates the database it inspects, and `rebuild` on a live database holds the global write lock
- Where: reef/reef/index.py:816
- Verdict: unverified
- Status (2026-12-19): partly fixed: check is read-only since 851e6fd; rebuild still holds the write lock per namespace (documented)
- Scenario: The README tells operators to run `python -m reef.index check --db PATH` on an existing database and `rebuild` after a backup. `check` constructs a `Store`, which runs DDL and migrations: pointed at an old-format backup kept for rollback, it silently converts it to the new layout. `rebuild` wraps the whole namespace in one write transaction, so run against the live database it stalls writes to every namespace for its duration. On a corrupted database `check` dies with a traceback instead of reporting.
- Evidence: By reading: `main()` calls `Store(args.db)`, and `Store.__init__` (store.py:193-209) runs `PRAGMA journal_mode=WAL`, `executescript(DDL)`, `index.install` and the ALTER TABLE migrations.
Reproduced:
- `rebuild --namespace main` (19.5k docs) against the live server took 4.6 s, and a concurrent writer on another namespace saw a 2.7 s stall. A rebuild that outlasts the 15 s busy timeout would turn those stalls into 503s.
- On the corrupted copy, `check` ended with `sqlite3.DatabaseError: database disk image is malformed` from store.py:244.
- Suggested fix: Open the database read-only for `check` (`file:...?mode=ro` without running `Store.__init__` migrations, or refuse with a message when the schema is older than the current format). Document that `rebuild` blocks all writers and should be run in a maintenance window, or batch it. Catch `sqlite3.DatabaseError` in `main()` and report it as a problem with exit code 1.

## {'type': 'result', 'key': 'v2:0a848288f86ed1930450dbd9396d233c160db93055bd360a1631be70f649e660', 'agentId': 'a02233b9f9b

Scope: reef/reef/index.py at ae4069c plus its callers. Nothing in the repo was modified; all scripts and databases are under <scratch>/r2-index/. No server was started (HTTP checks used the in-process TestClient). The machine was heavily loaded (load average 15-20 on 4 cores), so absolute timings are inflated; the ratios and mechanisms are what count.

Correctness held everywhere I attacked it (all reproduced by script):
- Write-sequence fuzz (fuzz1.py, fuzz2.py): 32 seeds x 150-200 steps, with uint/string/uuid ids, f32/f16/i8 columns, upsert/patch/delete/by-filter/conditional writes, filterable and FTS schema toggles, branch, copy, index drop, rebuild, REEF_INDEX toggling, restart and namespace delete. After every committed step index.verify was [] and kNN, ANN (REEF_ANN_PROBES=all) and BM25 matched ListSource exactly. fuzz2 also confirmed ordinary writes never silently drop a valid index.
- Concurrency: 3 writer threads with separate Store objects and slowed k-means (conc1.py), and 3 writer processes each with its own trainer (mp.py), with a reader verifying and comparing throughout: 0 violations and no double publication.
- Crashes: 40 random SIGKILLs (crash_parent.py) and 4 deterministic exit points (crash2.py: before maintenance, in k-means, after publication, mid-drain): verify [] and results equal after reopen; startup backfill finishes the drain.
- Upgrade: databases created by 6df9698 and aac6691 (git archive) open under HEAD, are untrusted until rebuilt, survive a HEAD write before backfill, and verify clean after backfill or CLI rebuild (upgrade.py). Old builds writing to a HEAD database leave the index untrusted, never stale-trusted (mixed.py).
- Encrypted namespaces never get index rows across copy, branch, backfill and CLI rebuild (misc1.py). DELETE .../index behaves as documented, including during training (delidx.py).

What did not hold up is operational, not correctness: six findings below. The most serious is that training never publishes while another writer keeps changing the same namespace's row count, so ANN stays brute force during ingestion and write requests absorb repeated wasted k-means runs.

### [high] Training never publishes while another writer changes the namespace's row count
- Where: reef/reef/index.py:332
- Verdict: unverified
- Status (2026-12-19): fixed in 851e6fd
- Scenario: Two or more clients ingest into the same namespace, or a single client times out on the slow triggering write and carries on with the next batch. _train publishes centroids only if _training_state is identical before and after k-means, and that tuple includes the exact ivf_state count and the whole schema. Any committed insert or delete during k-means voids the run. It retries 3 times, gives up, and the next write schedules maintenance again (update(), lines 455-457). During ingestion the namespace stays entirely in generation 0, so every ANN query scores every vector, and write requests keep absorbing three wasted k-means runs. Results stay correct; throughput and latency collapse.
- Evidence: Reproduced. starve.py (default settings, one other connection upserts 1 row during each k-means): 'kmeans runs (sample sizes): [2000, 2001, 2002] | centroids published: 0 | gen0 rows: 2003', and each of the next three writes triggered 3 more k-means runs with 0 centroids; a quiet write then published. conc2.py with defaults, 2 writers sending 100-row batches every ~0.25 s at 256 dims for 60 s: 29 k-means runs, 51.5 s of 60 s spent in k-means, nothing published until the writers stopped, write p99 7.7 s. With 3 writers at 64 dims for 40 s: 143,000 docs all in generation 0 for the whole run, one write call blocked 42.4 s. conc3.py emulates the fix (compare state[:5], i.e. without the count): a seed that published nothing in 8 s now trains through 4 generations, with the reader thread seeing verify == [] and kNN/ANN equal to exhaustive throughout.
- Suggested fix: In _train, drop the row count (and the unrelated parts of the schema) from the publication check: publish when identity, the column tuple (kind, dims, metric) and newest generation are unchanged, storing the sampled count as `trained`. Centroids from a slightly older sample are still a valid partition; rows added meanwhile sit in the previous generation and migrate as usual. The 3-attempt retry loop can then go. Optionally add a short cool-down so a yielded training is not retried on every write.

### [medium] Generation-0 drain runs back-to-back write transactions and starves other writers
- Where: reef/reef/index.py:366
- Verdict: unverified
- Status (2026-12-19): fixed in 851e6fd (pause between chunks, REEF_INDEX_DRAIN_PAUSE_MS=20)
- Scenario: A namespace has a large generation 0 when centroids are published: a large first upsert, a CLI rebuild or DELETE /index recovery on a live server, a clone from an untrained source, or the backlog built up by the starvation finding above. _drain_initial then loops over 2000-row write transactions with no pause. SQLite's busy handler makes waiting writers sleep, so they keep missing the gap between chunks. Writes to unrelated namespaces stall for seconds and approach the 15 s busy timeout, which surfaces as HTTP 503.
- Evidence: Reproduced with drain2.py (default settings, single-row upserts to an unrelated namespace every 20 ms). 300k vectors: during the 28.1 s drain only 18 unrelated writes completed, p50 788 ms, max 12.3 s (idle p50 is about 10 ms). 700k vectors: 77.8 s drain, 145 writes completed, p50 226 ms, max 11.4 s. No drain-phase failure occurred, but the waits reached 12.3 s against a 15 s timeout. The same script with the loop re-implemented plus a 30 ms sleep after each chunk commit (300k): 117 writes completed, max 1.9 s. drainlat.py (60k x 32) showed the same pattern: 2 unrelated writes completed during a 4.2 s drain.
- Suggested fix: Yield between chunks in _drain_initial, e.g. time.sleep(0.02) after each write transaction commits (outside the lock). Alternatively drain a bounded number of chunks per maintain() call and re-queue the namespace.

### [medium] Maintenance runs inside the triggering request and at startup; k-means takes tens of seconds and over 1 GB at production dimensions
- Where: reef/reef/store.py:222
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: The write that crosses train_min or a 4x growth threshold does not return until sampling, k-means and the whole generation-0 drain finish, because Store.transaction calls index.maintain before the caller returns. create_app does the same through index.backfill before the server listens (api.py:137), so a restart with trainings due blocks startup. The README says training 'can increase the originating request's latency', but the published measurement stops at 8,000 rows x 384 dims (277 ms). At realistic sizes the triggering call outlasts typical client timeouts; the client retries or moves on, which feeds the starvation finding.
- Evidence: Measured with kmtime.py calling index._kmeans directly with the sample size and k that _train would choose (loaded 4-core machine): 32k vectors x 768 dims: 12.2 s; 128k x 768: 24.0 s; 128k x 1536: 51.7 s, peak RSS 1431 MB; 600k x 1536: 104.7 s, peak RSS 1599 MB. That is about 5x the 307 MB sample (blob list, joined buffer, normalised copy, argsort-ordered copy per iteration). By reading: Store.submit returns from inside `with self.transaction(write=True)`, whose exit runs index.maintain. delidx.py confirms startup: after create_app returned, the dropped namespace was already rebuilt and trained.
- Suggested fix: Hand index_work to a single background worker thread (a queue de-duplicated by namespace) instead of calling index.maintain inline in Store.transaction; have backfill enqueue rather than train inline. Cap the sample by bytes, e.g. max_sample = min(50_000, 128 MiB // (4*dims)), and accumulate cluster sums without the data[np.argsort(labels)] copy.

### [low] A failed or interrupted generation-0 drain is not resumed by later writes
- Where: reef/reef/index.py:455
- Verdict: unverified
- Status (2026-12-19): fixed in 851e6fd
- Scenario: maintain() swallows any exception, for example a busy timeout on the drain's BEGIN IMMEDIATE under write contention. After that, update() schedules maintenance only when training is due (no centroids, or count >= growth x trained). A namespace left with centroids plus a generation-0 backlog therefore drains only 2000 rows per subsequent write, or at the next restart. Until then every ANN query scores the whole backlog. A read-mostly namespace stays degraded until restart.
- Evidence: Reproduced with drainfail.py (default settings, 30k vectors, one injected sqlite3.OperationalError on the third drain chunk). After the bulk write: gens [(0, 26000), (1, 4000)], one ANN query scored 26,367 vectors. After 3 more writes: maintain() called 0 times, gens [(0, 20000), (1, 10003)], 20,920 vectors scored. After startup backfill: gens [(1, 30003)], 2,801 vectors scored. verify was [] throughout. crash2.py shows the same after a kill mid-drain: one more write moved only `migrate` rows.
- Suggested fix: In update(), after _migrate, also add the namespace to db.index_work when centroids exist and a generation-0 row remains: `if newest and db.execute("SELECT 1 FROM ivf WHERE name=? AND col=? AND gen=0 LIMIT 1", (name, col)).fetchone(): db.index_work.add(name)`.

### [low] Exact kNN (and ANN over generation 0) loads the whole vector column at once, about 5x the sidecar size per query
- Where: reef/reef/index.py:579
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: Candidates._load does fetchall() on every (key, blob), joins the blobs, converts to a float64 matrix, and dense_distances allocates another full-size temporary. An unfiltered or filtered kNN query, or any ANN query while the namespace is untrained, therefore needs roughly N x dims x 21 bytes transiently, per concurrent query. Extrapolating, 1M x 768 is about 16 GB for one query. HANDOFF does say bounded memory is not done; this is the concrete place and size.
- Evidence: Measured with knnmem.py (tracemalloc, default settings, 60,000 x 256 f32 vectors, 61 MB sidecar): one kNN top_k=10 query peaked at 321 MB of Python and numpy allocations with 60,000 vectors scored; the same ANN query peaked at 32 MB with 7,729 scored.
- Suggested fix: In Candidates._load, iterate the cursor in blocks (e.g. fetchmany(8192)), compute dense_distances per block and keep only the keys and the float64 distance array. Peak then becomes O(N x 8 bytes + one block).

### [low] `python -m reef.index check` needs the SQLite write lock with a 5 s timeout and runs schema migration
- Where: reef/reef/store.py:193
- Verdict: unverified
- Status (2026-12-19): fixed in 851e6fd (read-only store, no migration)
- Scenario: The read-only check command, and every Store() construction including server startup, opens with sqlite3.connect's default 5 s timeout and runs index.install, which starts with BEGIN IMMEDIATE and the DDL. If a live server holds a write transaction for more than 5 s (large copy, bulk upsert, in-transaction rebuild), check fails with a traceback. Likewise the server cannot start while a CLI rebuild holds the lock. On an older-format database, check also alters it (adds columns, sets changes=1) even though it is presented as verification.
- Evidence: Reproduced with clilock.py: with a 7 s write transaction held by another connection, `python -m reef.index check --db ...` exited rc 1 after 5.2 s with 'sqlite3.OperationalError: database is locked'; idle, it returned '1 namespaces checked, 0 problems'. Also seen in conc2.py, where a fourth Store() died in index.install with the same error while three threads were writing. The migration-on-check point is by reading index.install (lines 132-143).
- Suggested fix: Pass timeout=15 to the sqlite3.connect call in Store.__init__. Skip the DDL and BEGIN IMMEDIATE when the schema is already current (e.g. a PRAGMA user_version check under a plain read), so read-only tools do not need the write lock.

## {'type': 'result', 'key': 'v2:dfc684d3208996a8dfab99be2be0569ccca26dc11a1cdd669b2144dc56deff37', 'agentId': 'a557ec741b6

Correctness of the BM25 postings index held up everywhere I pushed it; every finding below is a latency or availability cliff, not a wrong result. No repository file was modified; all scripts are in <scratch>/r2-textindex/.

What I checked (reproduced unless marked "by reading"):
- Randomized differential test, IndexedSource vs ListSource (fuzz.py): 34,980 query comparisons over 133 seeds, 0 mismatches and 0 float-only differences (JSON-identical results); index.verify was clean after every write step.
- The fuzz covers 22 FTS configs plus kuromoji/smartcn/nori, pre_tokenized_array and []string fields, null/missing/empty values, and uint/string/uuid ids.
- Write steps: upsert, patch, delete, by-filter, conditional, columns, FTS config change/toggle, field drop, branch, copy, rollback.
- Query shapes: Sum/Max/Product trees with weights, last_as_prefix, token and phrase filters, offsets, limit.per, multi-query, RRF and lexical rerank.
- Budgets: posting_budget 1..20,000, attribute_cap 1..1,024, batch sizes shrunk to 1..7, plus real 1,024/500 batches on 1,300-1,700-doc namespaces.
- Paths hit: _stream 1,182, filtered _stream 1,370, _load 15,912, filtered _load 4,173.
- Mutation check (mutate.py): five injected bugs (total+1, df-1, skipped rebuild on config change, wrong stored length, broken tie order) were all detected.
- targeted.py: 223 edge cases all equal, including inferred/u64/numeric-string/uuid ids, NUL and odd Unicode tokens, 255/256/300-term queries, depth 62/63/64, error parity, empty namespace, schema-only FTS enable/disable, and Eq coercions on the stream-filter path.
- enc.py: encrypted namespaces, their branches/copies, backfill and rebuild write zero index rows, and no plaintext token is in the database file; an encrypted-to-plain copy indexes correctly.
- hybrid.py: 400 ANN/kNN + BM25 RRF and rerank trials with a trained IVF (probes=all) all equal.
- http_check.py: v2 indexed results equal pinned (scan) results, also after a schema change.
- tests/test_index.py -k "bm25 or text": 8 passed.

By reading only: a field literally named "Product" cannot be BM25-ranked (ranking.py:258 takes the Product branch); both paths return the same error.

### [medium] BM25 with a broad or non-equality filter always scans the whole namespace, even for rare terms
- Where: reef/reef/text_index.py:289
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: A BM25 query whose filter is not a <=1,024-key candidate set and not a single scalar Eq: And of two broad Eq (tenant + status), In, NotEq, a range, or a ContainsAllTokens/phrase filter. select() raises _Fallback and the engine decodes and re-tokenizes every document, although the query terms have only a handful of postings. A single broad Eq avoids the scan but walks every filter key instead of the postings.
- Evidence: Reproduced with <scratch>/r2-textindex/perf.py 30000 verify (30k docs, default budgets, noisy machine). Rare term (10 postings) unfiltered: 0.3 ms, examined 10. Same term + And(two broad Eq): 6,192 ms, examined 30,000. + broad In: 5,799 ms. + NotEq: 5,148 ms. + range: 5,465 ms. + single broad Eq (15k keys): 51.8 ms. All results equal the exhaustive engine. The repo's own benchmark puts this scan at about 25 s per query at 100k docs.
- Suggested fix: In select(), when filter_keys() returns None and candidate_safe(filters, schema) holds, first try _load(source, field_terms, schema, min(budget, ~4096), None) and return sorted(ids) without the top-k cut; _single already re-applies the filter and ranks with global statistics. Only on _PostingBudgetExceeded go on to scalar_equality_keys or the scan. Prototype in proto.py: the cases above drop to 0.2-1.0 ms (single broad Eq 0.6 ms), all equal to exhaustive; 7,648 differential queries (fuzz_proto.py), 0 mismatches.

### [medium] Composite BM25 (two fields, or a boosted or wrapped leaf) cannot stream and scans once a term is common
- Where: reef/reef/text_index.py:286
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: stream_terms is set only when rank_by is a bare [field, BM25, query] leaf. The usual multi-field form ["Sum", [["title","BM25",q],["body","BM25",q]]], a boost ["Product", 2, leaf], or even ["Sum", [leaf]] falls back to a full scan as soon as the terms exceed the 20,000-posting budget. A composite with a broad Eq filter scans regardless of term rarity.
- Evidence: Reproduced with perf.py 30000 verify. Bare leaf 'common w0': 503 ms, examined 10 (stream). Sum(title, body) with a common term: 7,609 ms, examined 30,000. ["Sum",[leaf]]: 6,553 ms. ["Product",2,leaf]: 5,882 ms. Sum(title, body) rare term + broad Eq: 6,305 ms.
- Suggested fix: Generalize _stream to the whole Sum/Max/Product tree: merge the ordered cursors of every (field, term) pair by key, fill each field's BM25Field.documents/lengths per batch, and call rank() on the full expression; keep the 256 limit on total distinct terms. Prototype _stream_tree in proto.py: the same cases take 321-468 ms with examined 10 and equal results (fuzz_proto.py, 0 mismatches; only 22 multi-field stream cases were hit, so add a dedicated test).

### [medium] Changing or enabling a field's full_text_search reindexes inside one write transaction and stalls every other writer
- Where: reef/reef/text_index.py:103
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: A schema update that changes an FTS config, or enables FTS on an existing populated field, deletes and re-inserts that field's postings for the whole namespace inside the caller's BEGIN IMMEDIATE transaction. SQLite has one writer, so writes to every namespace wait; after the 15 s busy timeout they fail with sqlite3.OperationalError, which api.py maps to 503 "Storage unavailable".
- Evidence: Reproduced with <scratch>/r2-textindex/reindex_lock.py 30000 (30k docs x 120 tokens, loaded machine). A schema-only change to {"case_sensitive": true} held the write lock 33.0 s; a change to {"stemming": true} held it 79.2 s. In both runs a concurrent one-row upsert to an unrelated namespace failed with 'OperationalError: database is locked' after 15.0 s. index.verify was clean afterwards.
- Suggested fix: Do not populate inline above a size threshold: commit the schema change with the namespace marked not valid (queries already fall back to the exact scan), then rebuild after commit in bounded transactions of about 1,000 documents, reusing the db.index_work / index.maintain mechanism, and restore the signature when the rebuild completes. The existing startup backfill has the same per-namespace single-transaction shape. Memoizing stemming (separate finding) shortens the stemming case.

### [low] Selective filter plus 21 or more query terms falls back to a full scan
- Where: reef/reef/text_index.py:153
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: _lookup charges len(filtered) against the posting budget once per term, regardless of how many postings come back. With a 1,000-key tenant filter and a 21-word query, 21 x 1,000 exceeds 20,000 and the query scans the namespace; a 19-word query uses the index.
- Evidence: Reproduced with <scratch>/r2-textindex/perf2.py 30000. 19 rare terms + 1,000-key Eq filter: 15-19 ms, examined 25. 21 rare terms + the same filter: 2,048 ms, examined 30,000 (865 postings in total). Results equal exhaustive in both cases.
- Suggested fix: Charge the rows actually returned: run the batched key lookups, then budget -= len(rows) and raise _Fallback only if that goes negative. Bound probe work separately, e.g. the same 256-distinct-term cap the stream path uses. Validated with fuzz_lookup.py: 2,400 differential queries, 0 mismatches.

### [low] Stemming is about 10x slower than default tokenization and is not memoized
- Where: reef/reef/text.py:141
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: _analyze builds a new pure-Python Snowball stemmer for every string and stems every token from scratch (PyStemmer is not installed). This cost is paid on every write to a stemming field, on every postings rebuild (it is why the stemming reindex held the lock 79 s), and on every scan-fallback query.
- Evidence: Reproduced inline (3,000 docs x 120 Zipfian tokens). Default config: 0.44 s (819k tokens/s). {"stemming": true}: 4.30 s (84k tokens/s). With an lru_cache(65536) on (language, word): 0.58 s, identical tokens. A thread-local stemmer alone does not help (4.25 s).
- Suggested fix: Wrap stemming in a module-level functools.lru_cache keyed by (language, word), e.g. a _stem(language, word) helper that _analyze calls. Results are pure per (language, word), so this is thread-safe; alternatively add PyStemmer as a dependency.

### [low] Streaming cost is linear in the total postings of the query terms (no pruning)
- Where: reef/reef/text_index.py:249
- Verdict: unverified
- Status (2026-12-19): partly fixed: envelope stated in single-instance.md (the commit after 16b0e2a); no pruning
- Scenario: A bare-leaf query whose terms exceed the budget is scored by merging every posting of every term through Python (rank() per 1,024-document batch). remove_stopwords defaults to false, as upstream does, so natural-language queries carry near-universal terms and latency grows with corpus size times common terms.
- Evidence: Reproduced with perf2.py 30000 (results equal exhaustive). 1 common term, 29,743 postings: 102 ms. 4 terms, 99,901 postings: 220 ms. 8 terms, 160,084: 304 ms. 16 terms, 232,787: 444-476 ms. That is roughly 2-3 microseconds per posting, so about 1.5 s at 100k docs and about 15 s at 1M for the 16-term query (extrapolated, not measured).
- Suggested fix: At minimum, state this envelope in README and benchmarks/results/single-instance.md and recommend remove_stopwords for natural-language fields. For a real fix, order terms by idf and stop opening cursors for terms whose maximum possible contribution cannot change the current top-k (MaxScore), keeping the exact rescoring of winners that _single already does.

### [low] Legacy v1 query endpoint never uses the text index
- Where: reef/reef/legacy.py:86
- Verdict: unverified
- Status (2026-12-19): open (legacy.py still queries store.snapshot)
- Scenario: POST /v1/namespaces/{name}/query, used by older SDK versions, calls store.snapshot(name) and runs every query, BM25 included, over a fully decoded list of rows. Clients on that route get scan latency for all BM25 queries regardless of the index.
- Evidence: Reproduced with <scratch>/r2-textindex/http_check.py (FastAPI TestClient, Store.scan instrumented). The v2 BM25 queries ran with 0 scans and exhaustive_search_count 5-17 on 400 docs; the legacy v1 query triggered 1 full Store.scan. Confirmed by reading legacy.py:85-86.
- Suggested fix: In legacy.search_admitted, open a read transaction and, when the namespace is unpinned and index.indexed(db, info) holds, pass IndexedSource(store, db, info) to the search call, as api.search_admitted does; keep the snapshot path otherwise.

### [low] Docs still describe BM25 as exhaustive and overstate the fallback guarantee
- Where: reef/PLAN.md:47
- Verdict: unverified
- Status (2026-12-19): fixed in the commit after 16b0e2a (PLAN, HANDOFF and COMPATIBILITY lines rewritten)
- Scenario: An operator reading the hand-off documents gets a wrong picture of what is indexed and of the failure mode of an index bug.
- Evidence: By reading. PLAN.md:47 says IndexedSource.select 'falls back to the full scan on any exception', but source.py:89-93 catches only index.Fallback and text_index.select (text_index.py:315) catches only _Fallback and ValueError; any other error propagates. PLAN.md:46 ('BM25, order-by and aggregate queries still scan') and HANDOFF.md:63 ('Still exhaustive: BM25 (re-tokenizes the corpus per query)') contradict README.md:130-134. COMPATIBILITY.md:254 says corpus statistics are 'recomputed per query over the whole namespace', which is now true only on the scan fallback.
- Suggested fix: Update those four lines to the current behaviour: postings-backed BM25 with persisted statistics, and scan fallback only for the shapes README lists. Either correct the 'any exception' sentence or make it true by catching sqlite3.Error in IndexedSource.select and falling back to self.all().

## {'type': 'result', 'key': 'v2:558f4b1e14112eb28aa5a4b0165e10a13d144c673b16befd9189bfd32a5bfe7f', 'agentId': 'a7e134c4907

Scope: access.py, api.py (every route), legacy.py, operations.py, recall.py, models.py, filters.py/query.py limits, layout.py/index.py encryption paths, Dockerfile/compose. All experiments ran against scratch servers on 127.0.0.1 random ports; scripts and DBs are in <scratch>/r2-security/ (harness.py, t_*.py). No repository file was modified; all servers I started were stopped.

HELD UP (reproduced unless noted):
- Auth matrix, 31 routes x 8 credentials (t_auth.py): only /healthz is unauthenticated; 401 is returned before any body is read; read/write/admin/list split is enforced on v1 legacy, v2, explain, recall, operations polling, index delete, metadata patch; prefix grants cannot touch or list other prefixes; /docs and /openapi.json are disabled; traversal-style names (%2f.., ../) are rejected.
- Starts fail closed with no/empty/non-ASCII/whitespace-padded key. Key comparison is hmac.compare_digest over bytes (by reading).
- Copy/branch source checks (t_wo.py): enforced on v2, legacy v1, /async and Prefer: respond-async; a write-only or wrong source_api_key gives the same 403 as a nonexistent source (no existence oracle); source_api_key is absent from the DB, WAL and server log.
- Encrypted namespaces (t_enc.py): canary term, attribute value and vector never appear in the SQLite file after write, patch, schema change, pin, index delete, branch, copy to another key, sync and async recall with ground truth; derived index tables hold zero rows for encrypted namespaces; a wrong key gives 503 on query/export/copy/branch.
- SSRF (by reading models.py): provider URL and token come only from env, redirects and proxies are disabled, model names are allow-listed.
- Regex/Glob use RE2, so no exponential backtracking (but see the slow-NFA case below). Dockerfile/compose: non-root UID, read-only rootfs, cap_drop ALL, loopback publish, compose refuses to start without REEF_API_KEY.

DID NOT HOLD UP: denial of service from the lowest-privilege (read-only) key is easy in several independent ways (decoded-body amplification, recall, no query work budget, ungated legacy reads, query-time Embed fan-out), a write-only grant can read data through write conditions, and a scoped writer can stall every other namespace's writes. README delegates "request limits" to a reverse proxy, but a proxy cannot see the decoded size or the query complexity, so these need in-process limits. Timings below were taken on a shared 4-core box and are noisy; the ratios against baseline are what matter. Not tested: the 512 MB write-body path at full size (extrapolated from the 60 MB measurement), TLS/slowloris behaviour of uvicorn.

### [high] A 61 KB gzip request from a read-only key makes the server allocate 3 GB (decoded-body JSON amplification)
- Where: reef/reef/api.py:69
- Verdict: unverified
- Status (2026-12-19): fixed in 851e6fd (query routes: 4 MiB decoded, 100,000 JSON containers); write routes keep 512 MB decoded with no container cap
- Scenario: Any authenticated key, including REEF_READ_KEY, POSTs a gzip body to /v2/namespaces/{ns}/query whose decoded form is 60 MB of '[],[],[]...'. payload() allows 64 MiB decoded on every body route (512 MB on write routes), json.loads builds ~20M Python objects, then encode(body) and the depth walk make two more full passes, all before the query is validated or admitted. Up to 40 such requests run in parallel in the threadpool, so a handful OOM-kill the process. A reverse proxy body limit does not help because the wire size is tiny.
- Evidence: Reproduced: <scratch>/r2-security/t_dos1.py. Output: 'gzip body 8.2KB on wire -> 8MB decoded: status 400 in 2.3s; server peak RSS 146MB -> 486MB' and 'gzip body 61.2KB on wire -> 60MB decoded: status 400 in 20.8s; server peak RSS 486MB -> 3057MB'. The request was rejected with 400 only after the memory was spent. Write routes (limit = 512_000_000) were not run at full size; by reading they follow the same path with an 8x larger cap.
- Suggested fix: In payload(): use a small decoded limit for non-write routes (e.g. REEF_MAX_QUERY_BODY default 1-4 MiB) and make the write limit configurable with a lower default (e.g. 64 MiB, 512 MB opt-in). Guard parse_body with a small threading.BoundedSemaphore for bodies over ~1 MiB so at most 1-2 large parses run at once. Drop the extra encode(body) pass by rejecting NaN/Infinity via json.loads(parse_constant=...) and counting containers in the existing stack walk with a hard cap (e.g. 1M nodes for queries).

### [high] _debug/recall lets a read-only key produce a 385 MB response from a 57-byte request and store it (and arbitrary junk) in the database
- Where: reef/reef/recall.py:21
- Verdict: unverified
- Status (2026-12-19): fixed in 851e6fd
- Scenario: A read key POSTs {"num":100,"top_k":3000,"include_ground_truth":true} to /v1/namespaces/{ns}/_debug/recall. evaluate() loads the whole namespace, runs num x 2 exhaustive searches and returns num x top_k rows with vectors; top_k is only bounded by the query limit of 10,000 and the request takes one admission slot. With Prefer: respond-async the same key causes writes: the full result is stored in operations.result for an hour, and the entire request body (unknown fields are accepted, up to 64 MiB) is stored in pending. SQLite never shrinks the file. Operation rows are unbounded for an hour.
- Evidence: Reproduced: <scratch>/r2-security/t_dos2.py on 3000 docs x 64 dims. 'recall num=100 top_k=3000 ground_truth: request 57 bytes -> status 200, response 384.8MB in 84.2s; peak RSS 346->1118MB'. Async as read key: 'stored operation result 384.8MB; db+wal grew 10.4 -> 395.6MB'. 'async recall with unknown 40MB field (wire 41KB gz) as read key: status 202; db+wal 395.6 -> 479.5MB' and the operation finished successfully. '300 async recall requests as read key -> operations rows=302 (retained 1h)'. Final server peak RSS 1649MB. Scales with docs x dims (100 x 10,000 x 384-dim rows would be several GB).
- Suggested fix: Validate the recall body before scheduling: reject keys outside {num, top_k, filters, rank_by, include_ground_truth}, cap top_k (e.g. <= 100 when include_ground_truth, or num*top_k <= 10,000) and cap the recall body at ~1 MiB. In access.py take '_debug/recall' out of the read tail set (require admin, or an explicit REEF_DEBUG_RECALL=1 opt-in), at minimum for Prefer: respond-async so a read key cannot write. Cap pending operations per namespace (e.g. 4) and total operations bytes; charge recall num (or all 16) admission slots.

### [high] No work budget or deadline on queries: one small read-only request pins a core for minutes to hours and keeps running after the client disconnects
- Where: reef/reef/filters.py:177
- Verdict: unverified
- Status (2026-12-19): partly fixed: 16b0e2a adds REEF_QUERY_TIMEOUT_SECONDS (default 30) checked cooperatively; a single numpy or SQLite call runs to completion, and writes have no deadline
- Scenario: A read key sends a filter whose cost is rows x literal-count or rows x pattern-size. In/ContainsAny compare every row against every literal with any(_equal(...)) even for a nonexistent attribute; Glob patterns up to 1024 chars can force RE2 onto its slow path; And/Or accept unlimited children; 256 compute_attributes Highlights multiply by top_k. Only the 64 MiB body bounds the size. Sync handlers cannot be cancelled, so the work continues after the client gives up. 16 such queries per namespace are admitted, and more across namespaces.
- Evidence: Reproduced with a read key (t_dos1.py, t_dos3.py, t_glob.py in <scratch>/r2-security/). Baseline filtered query on 20,000 docs: 379 ms. ['nosuch','In',[20,000 ints]] (44 KB gzip): 200 after 54.0 s. Same with 200,000 ints (445 KB gzip): not finished after 900 s when the client timed out, server kept computing. Glob '*a' + 900 '?' + 'zz' on 3000 docs x 2 KB strings: 84.2 s versus <0.1 s for a simple glob; an Or of 200 such globs did not finish in 120 s. 256 Highlights x top_k 5000 on 3000 docs: >75 s. 8 BM25 Sum subqueries with top_k 10000: 44.7 s. And of 20,000 NotEq clauses: 21.6 s.
- Suggested fix: 1) In _prepare, build a set for In/ContainsAny when all literals are hashable non-bool scalars so membership is O(1) per row; cap literal lists (e.g. 10,000) and total filter nodes (e.g. 2,000) in compile_filter. 2) Cap glob length nearer 256 and the number of Glob/Regex/Fuzzy predicates per query. 3) Cap len(compute_attributes) x limit. 4) Add a cooperative deadline: stamp time.monotonic() at admission and check it every N rows in the filter and rank loops, returning an error after REEF_QUERY_TIMEOUT (default ~10 s). Apply the same caps to write-side filters and conditions.

### [medium] Legacy GET/HEAD /v1/namespaces/{name} load the whole namespace with no admission; 60 concurrent HEADs from a read key stall /healthz for 43 s
- Where: reef/reef/legacy.py:139
- Verdict: unverified
- Status (2026-12-19): partly fixed: 851e6fd admits both under the global cap and HEAD no longer decodes; GET export still loads and sorts the whole namespace per page
- Scenario: export() and head() call store.snapshot(name), which decodes every document into memory, and export() then sorts all rows for every page. Neither goes through store.admit_query, so concurrency is limited only by the 40-thread pool. /healthz is a sync def served by that same pool, so it queues behind them. A read key needs no request body to do this. Docker marks the container unhealthy (3 s timeout), and any orchestrator acting on health would restart it; all other tenants stall meanwhile.
- Evidence: Reproduced: <scratch>/r2-security/t_pool.py on a 20,000-doc x 64-dim namespace. Single HEAD: 0.69 s, RSS 68 -> 135 MB. '60 concurrent HEAD /v1/namespaces/big with read key: all done in 56.8s, statuses [200]'; 'unauthenticated /healthz latency during burst: max 42.8s'; 'server peak RSS 2049MB'.
- Suggested fix: Wrap export, head and hint_cache_warm in store.admit_query (or a small dedicated semaphore). Make head() use SELECT count(*) plus one row, and export() page in SQL (ORDER BY key LIMIT ? OFFSET/keyset) instead of snapshot + sorted. Make the health handler independent of the request threadpool (async def with a cheap check, or a dedicated executor). Add --limit-concurrency to the uvicorn CMD.

### [medium] A write-only grant can read document contents through write conditions, filter writes and return_affected_ids
- Where: reef/reef/access.py:47
- Verdict: unverified
- Status (2026-12-19): fixed in 16b0e2a (conditions, filter writes and return_affected_ids need read)
- Scenario: A grant with permissions ["write"] (no read) is rejected on /query (403), but POST to the namespace is allowed with patch_condition / upsert_condition / delete_condition, patch_by_filter, delete_by_filter and return_affected_ids. rows_affected is a boolean oracle over any attribute of any existing document, and an empty patch_by_filter returns the ids matching an arbitrary filter without changing data. POST /schema with {} also returns the full schema. The grant model treats read as a separate permission (copy sources explicitly require it), so this bypasses it.
- Evidence: Reproduced: <scratch>/r2-security/t_wo.py. 'W query (expect 403): 403'. Oracle {"patch_rows":[{"id":1}],"patch_condition":["secret","Glob","alpha*"]} -> rows_affected 1, with "zzz*" -> 0; looping over characters printed "W-only key extracted secret of doc 1: 'alpha-9731'". {"patch_by_filter":{"filters":["n","Gt",6],"patch":{}},"return_affected_ids":true} -> 'patched_ids': [2], data unchanged. POST /v1/namespaces/team-a/schema {} as W returned the schema.
- Suggested fix: In payload(), after check_sources on write routes: if not grant.allows('read') and the body has any of upsert_condition, patch_condition, delete_condition, patch_by_filter, delete_by_filter, return_affected_ids, raise access.Forbidden('read permission required for conditional or filter writes'). Return only a status from POST /schema for grants without read. Alternatively reject grants containing write without read in access.load and document that write implies read.

### [medium] One read query can trigger an unbounded number of outbound embedding-provider requests, even when the query is then rejected
- Where: reef/reef/models.py:302
- Verdict: unverified
- Status (2026-12-19): fixed in 16b0e2a (validated before any provider call; 16 distinct texts per query)
- Scenario: With REEF_EMBED_URL configured, search() calls _resolve() on rank_by and compute_attributes before query() validates anything. Every distinct ['Embed', text, {'model': m}] becomes its own sequential HTTP request to the provider (15 s timeout each) while a query slot and thread are held. A read key can pick the configured model for any dense vector attribute. The count is bounded only by the 64 MiB body, so one request can spend provider quota/money and trip provider rate limits for real traffic.
- Evidence: Reproduced with a local fake provider: <scratch>/r2-security/t_dos3.py (output in dos3.out). 'one read query with 200 Embed expressions -> 400 in 15.2s ... provider requests made: 200' (query was invalid and still made all calls). '256 compute_attributes Embeds -> 200 in 21.2s, provider requests made: 256'. 'invalid rank_by containing 100 Embeds -> 400 in 7.7s, provider requests made: 100'.
- Suggested fix: Validate the query shape before resolving embeddings (run the rank_by/compute_attributes validation with placeholders first, or resolve lazily inside rank). Cap distinct Embed texts per request (e.g. one per subquery, 16 total) in _resolve by raising ValueError when len(embedded) exceeds the cap, and batch them into a single provider request.

### [medium] A writer scoped to one namespace can block writes to every other namespace (filters run under the global SQLite write lock)
- Where: reef/reef/store.py:474
- Verdict: unverified
- Status (2026-12-19): open (write-side filters have no deadline or budget)
- Scenario: store.write evaluates delete_by_filter / patch_by_filter / conditions inside BEGIN IMMEDIATE. Because all namespaces share one SQLite writer, an expensive filter from tenant A holds the lock and tenant B's writes to unrelated namespaces wait 15 s and fail with 503. The filter can match nothing, so it costs the attacker no data. This is the write-side consequence of the missing filter budget.
- Evidence: Reproduced: <scratch>/r2-security/t_wlock.py. Tenant A (write on prefix 'big' only) sent a no-op delete_by_filter with a 12,000-value In list: 200 after 33.9 s, rows_deleted 0. Meanwhile tenant B (prefix 'other-') got '(503, 15.3, Storage unavailable)' twice, then 200 once A finished.
- Suggested fix: Apply the same filter caps and deadline as for queries to write filters and conditions (abort the write transaction when exceeded). For filter writes, select matching ids in a read snapshot first and re-check only those rows under the write lock.

### [medium] Pending operations are re-run synchronously inside create_app at startup with no error guard; read-key requests can delay or crash-loop restarts
- Where: reef/reef/operations.py:185
- Verdict: unverified
- Status (2026-12-19): partly fixed: 851e6fd adds the error guard (no crash loop); recovery still runs synchronously before the port opens
- Scenario: api.create_app calls operations.recover(store) before the app exists; recover() calls complete() for every pending row in sequence, with none of the exception handling run() has. Async recalls queued by a read key that are still pending when the process is killed (deploy, OOM, docker stop after 10 s) are executed in full before the server listens. If an operation is what killed the process (see the recall memory finding), it is retried on every boot until someone deletes the pending row by hand.
- Evidence: Reproduced: <scratch>/r2-security/t_recover.py. 'clean startup: 0.6s'; after queuing 3 async recalls as the read key and SIGKILL: 'pending rows after crash: 3'; 'restart after crash: healthz first answered after 31.2s', peak RSS during startup 400 MB (3000-doc namespace). Crash-loop on OOM is by reading (recover has no try/except and recall is retried unchanged), not reproduced.
- Suggested fix: At startup mark pending recall operations as finished with an 'interrupted by restart' error instead of re-running them. Run pending copies after startup in a background thread through operations.run (which already catches exceptions and retries on OperationalError), so the server can listen immediately and a bad operation cannot stop it.

### [low] compose.yaml sets no memory, CPU or pids limits and uvicorn runs with no concurrency cap
- Where: reef/compose.yaml:3
- Verdict: unverified
- Status (2026-12-19): fixed in the commit after 16b0e2a (compose limits and --limit-concurrency; not run under docker here)
- Scenario: With the memory amplification above, one request can push the container to multiple GB and, without mem_limit, take host memory with it. The healthcheck only marks the container unhealthy; restart: unless-stopped does not act on it.
- Evidence: By reading compose.yaml and the Dockerfile CMD: no mem_limit/deploy.resources, no pids_limit, no --limit-concurrency or --timeout-keep-alive. The measured 3 GB (t_dos1.py) and 2 GB (t_pool.py) peaks show the effect on an unlimited process.
- Suggested fix: Add mem_limit (and memswap_limit), cpus and pids_limit to the search service, and add '--limit-concurrency 64 --timeout-keep-alive 5' to the uvicorn CMD. Treat this as defence in depth, after the in-process limits.

### [low] Admin key strength is not checked: a one-character REEF_API_KEY is accepted
- Where: reef/reef/access.py:101
- Verdict: unverified
- Status (2026-12-19): fixed in 16b0e2a (REEF_API_KEY under 16 characters stops startup unless REEF_ALLOW_WEAK_KEY=1; read and access-file keys are not checked)
- Scenario: access.load only requires a nonempty printable ASCII token. There is no failed-auth rate limiting, so a short or guessable key (also for REEF_READ_KEY and access-file keys, and via the source_api_key lookup) can be brute-forced online.
- Evidence: Reproduced: REEF_API_KEY=a python -c 'from reef.api import create_app; create_app()' printed STARTED, while unset, empty, leading-space and non-ASCII keys raised 'Expected a nonempty ASCII bearer token'.
- Suggested fix: In add(), raise RuntimeError unless len(key) >= 32 (the README already recommends openssl rand -hex 32), with the message naming the offending variable but not the key.

### [low] Database file is created world-readable (0644) on a direct Python install
- Where: reef/reef/store.py:193
- Verdict: unverified
- Status (2026-12-19): open (a new database is still created 0644 under the default umask; checked 2026-12-19)
- Scenario: Store.__init__ creates the parent directory and SQLite file with the process umask. On a host install with the usual 022 umask any local user can read every namespace's plaintext documents (and the WAL), bypassing API keys. The Docker image is less exposed because /data is a volume owned by UID 10001.
- Evidence: Observed: stat on the scratch database created by the server printed '644 .../r2-security/dos.sqlite3' with umask 0022; by reading, Store.__init__ calls mkdir(parents=True, exist_ok=True) and sqlite3.connect with no mode handling.
- Suggested fix: Before the first connect, create the file with os.open(path, os.O_CREAT | os.O_RDWR, 0o600) (and the directory with mode 0o700 when Reef creates it), or set os.umask(0o077) at the top of create_app; mention the expected permissions in README.

## {'type': 'result', 'key': 'v2:270653e00a668a324fd820bc5cf7781cecf6a782944514a34c4cb733b71760d3', 'agentId': 'a15282c41ac

Lens: code quality. I read all 23 modules in reef/reef (6,697 lines) and surveyed the 36 test files. Nothing in the repository was modified (git status clean at ae4069c); all scratch work is under <scratch>/r2-quality/. No server was started.

What held up: ruff with the project config passes on reef and tests, and `ruff format --check` is clean (71 files). The full suite passes: 832 tests in 43-55 s on this shared machine. Tests use tmp_path and in-process TestClient only; the one "port" test uses a mock transport. Production `except Exception` sites (index.py:411, operations.py:166, readers.py:176) all log or re-raise. README mentions every one of the 22 REEF_* variables the code reads. Dead code is small: one unused function and one duplicate helper.

What did not hold up, in priority order:
- Layering. Import cycles are hidden behind 7 function-level in-package imports; models.py also holds the search entry point; index.py (854 lines) does four jobs while attribute-posting maintenance is split between index.py and attributes.py.
- Positional tuples everywhere (meta[3], newest[2], read_layout(...)[1], merged_schema(...)[3], pools[name][1]).
- Three candidate planners with three "not applicable" conventions, and rank-expression shape checks copy-pasted across six modules.
- 125 of 165 public functions/classes have no docstring, including every entry point in text_index.py, admission.py and models.search.
- Tests: the main index-vs-scan equivalence helper catches `Exception`, and I showed 8 tests still pass with every ranked query broken. No conftest.py; files are named after review rounds.
- Config: a mistyped integer env var starts cleanly and then returns HTTP 400 to clients.

Verification of the proposed refactors: I applied items 1, 2, 3 (Meta), the Pinned half of item 6, and the handler extraction in item 9 to a scratch copy (refactor1.py, refactor2.py, refactor3.py in the scratch directory) and ran the full suite there: 832 passed. In that scratch copy only the index CLI's Store import remains as an in-package lazy import, and create_app complexity drops from 53 to 42. The remaining items are proven by reading, with file:line given. Findings are ordered by readability gain per risk; severity is priority.

### [high] Import cycles hidden by function-level imports (query <-> source <-> index/text_index, ranking <-> filters)
- Where: reef/reef/index.py:619
- Verdict: unverified
- Status (2026-12-19): partly fixed: 16b0e2a removes several; ann.plan still imports query._parse_limit lazily and query <-> source remains
- Scenario: A reader following index.plan, index.select, text_index.select, ranking._score or filters._token_test hits an import in the function body. Lines: index.py:619 and text_index.py:272 (`from .query import _parse_limit`), index.py:649 (`from .filters import ...`), ranking.py:316 (`from .filters import compile_filter`), filters.py:319 (`from .ranking import tokenize`). Two are not needed at all: attributes.py:5 already imports filters at module level and index.py:20 imports attributes; `tokenize` lives in text.py and ranking.py:13 only re-exports it. The rest exist because paging helpers live in query.py, which imports source.py, which imports index.py.
- Evidence: Reproduced. <scratch>/r2-quality/refactor1.py applies the fix to a scratch copy; the full suite then passes there (832 passed after refactor3.py). `ruff --select PLC0415` on the original lists 7 in-package lazy imports; in the scratch copy with refactor1-3 applied only index.main's `from .store import Store` remains.
- Suggested fix: (1) Create reef/paging.py holding MAX_LIMIT, _integer, _attribute_list, _known_attributes, _parse_limit, _freeze, _page (query.py:21, 38-107), made public; import them at module level in query.py, index.py, text_index.py, readers.py and models.py. (2) filters.py: `from .text import tokenize` at the top. (3) ranking.py: `from .filters import compile_filter` at the top. (4) index.py: hoist the filters import. No logic changes.

### [high] models.py mixes the model-provider client with the search entry point; schema.py needs a lazy import and one test depends on it
- Where: reef/reef/models.py:400
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: The function every query goes through, `search()` (Embed resolution, query, rerank, legacy alias projection), lives in a module whose docstring says "Offline lexical models, plus ... HTTP model servers". api.py:23 has to alias it (`from .models import search as run_search`). Because models.py therefore imports query/source/schema, schema.py:167 must import models inside `_embedding_config`. tests/test_schema_properties.py:181-195 replaces `sys.modules["reef.models"]` with a fake module, which only works because of that lazy import.
- Evidence: Reproduced. <scratch>/r2-quality/refactor2.py moves _resolve, _legacy_projections, _restore_projections, _rerank_options and search into reef/search.py (173 lines), leaving models.py (306 lines) with no in-package imports, and hoists the schema.py import. Result on the scratch copy: 831 passed, 1 failed. The failure is exactly test_embedding_model_adapter_enforces_provider_dimensions. After changing it to patch reef.schema.model_dims / model_dtype / validate_model_shape (refactor3.py): 832 passed.
- Suggested fix: Add reef/search.py with the five functions above. Update the imports in api.py:23, readers.py:8 and the four test files that do `from reef.models import search`. Make schema.py import model_dims, model_dtype and validate_model_shape at module level. Rewrite the sys.modules-swapping test to monkeypatch those three names on reef.schema.

### [high] index_meta and centroid rows are read by position (meta[0..3], newest[0..3]), including a fabricated meta tuple
- Where: reef/reef/index.py:146
- Verdict: unverified
- Status (2026-12-19): fixed in 16b0e2a
- Scenario: `_meta()` returns a bare row. valid() tests meta[0], meta[2], meta[3] (index.py:156-159). update() tests meta[0], meta[2], meta[3], meta[1] (433-445) and at line 430 builds `meta = (FORMAT, 0, current, removed + len(changed))`, a fake row whose 4th slot is chosen so the later `meta[3] != removed + len(changed)` check passes. verify() uses meta[1] (747-748). `_newest()` rows are read as newest[0] (gen), newest[1] (k), newest[2] (trained), newest[3] (data) at 221, 268, 342, 455. `columns()` returns (kind, dims, metric) tuples, `plan()` a 6-tuple (644, unpacked at 658), `_training_state()` a 6-tuple unpacked as `_, _, _, (_, dims, metric), gen, count` (302, 313), and Candidates.plans holds mutable `[gen, order, count]` lists updated via `plan[2] = ...` (575, 608).
- Evidence: Reproduced for Meta: <scratch>/r2-quality/refactor3.py replaces every meta[n] with a `Meta(version, docs, signature, changes)` NamedTuple on the scratch copy; 832 passed. The rest is proven by reading the cited lines.
- Suggested fix: Add `class Meta(NamedTuple)`, `class Centroids(NamedTuple): gen; k; trained; data`, `class Column(NamedTuple): kind; dims; metric` and `class VectorPlan(NamedTuple)`. Return them from _meta, _newest, columns and plan. NamedTuples still unpack and compare like tuples, so call sites and the `== state` comparison at line 332 keep working. Replace the fake tuple at line 430 with `Meta(FORMAT, docs=0, signature=current, changes=removed + len(changed))` plus a one-line comment saying why.

### [high] Attribute-posting maintenance is split between index.py and attributes.py and duplicates text_index.update
- Where: reef/reef/index.py:460
- Verdict: unverified
- Status (2026-12-19): fixed in 16b0e2a
- Scenario: text_index.py owns its DDL, TABLES, fields(), entries(), insert() and update(). The attribute index owns fields/entries/insert in attributes.py, but its DDL is in index.py:66-71, its TABLES entry at index.py:87 and its update logic is index._update_attributes (460-487). The two update functions repeat the same three steps with different argument conventions: delete postings of fields whose config changed (index.py:465-468 vs text_index.py:86-88); delete postings of deleted/changed keys (483-486 vs 90-99); backfill fields that existed before with a different config from `store.documents()` minus `changed` (471-482 vs 103-111). One takes `before` (a tuple or None) and `gone` (str keys); the other takes `old_schema` and raw `deleted`.
- Evidence: Proven by reading index.py:42-89 and 460-487, text_index.py:13-35 and 83-111, attributes.py:1-40.
- Suggested fix: Move the attrs DDL and `TABLES = {"attrs": "field,value,key"}` into attributes.py. Move _update_attributes there as `attributes.update(store, db, name, old_schema, schema, deleted, changed)`, the same signature as text_index.update. In index.py assemble `DDL = _VECTOR_DDL + attributes.DDL + text_index.DDL` and `TABLES = {..., **attributes.TABLES, **text_index.TABLES}`. Extract one helper used by both modules: `fields_to_backfill(old_fields, new_fields, old_schema)` for the dict comprehension at index.py:471-475 and text_index.py:103-107.

### [medium] index.py (854 lines) does four jobs: lifecycle coordinator, IVF training/maintenance, ANN query planning and a CLI
- Where: reef/reef/index.py:1
- Verdict: unverified
- Status (2026-12-19): fixed in 16b0e2a (index, ivf, ann, index_meta, index_cli)
- Scenario: One module holds: (a) cross-structure lifecycle (DDL, signature, install, valid, drop, update, rebuild, clone, backfill, verify: lines 42-170, 415-544, 713-813); (b) the vector sidecar and IVF (_blob, _matrix, _nearest, _kmeans, _apply, _training_state, _train, _migrate, _drain_initial, maintain: 172-412); (c) query-time planning (probes, Candidates, _margin, plan, select, _walk: 546-710); (d) argparse `main` (816-854). attributes.py and text_index.py each own one derived structure, so the vector structure is the odd one out. `settings` (29-41) mixes tunables of all three structures: source.py:73-85 reads `index.settings.attribute_cap` and `posting_budget` for the attribute and BM25 planners.
- Evidence: Proven by reading. survey.py output (<scratch>/r2-quality/survey.py): index.py has 3 functions with 7 or more parameters and the 4th-longest function in the package (verify, 101 lines).
- Suggested fix: Mechanical move into reef/vector_index.py: the vectors/ivf/centroids/ivf_state DDL, columns, DENSE, _blob.._walk, probes, Candidates, Fallback, maintain. Keep in index.py only the coordinator (DDL assembly, FORMAT, signature, install, _meta, valid, indexed, drop, update, rebuild, clone, backfill, verify, main), which calls vector_index.apply/migrate, attributes.update and text_index.update. Re-export `settings`, `select`, `Fallback` and `_kmeans` from index.py for one release so tests/test_index.py and benchmarks/contention.py keep working, then update them.

### [medium] Layout, pinned-pool and merged-schema tuples are indexed by number across five modules
- Where: reef/reef/layout.py:39
- Verdict: unverified
- Status (2026-12-19): fixed in 16b0e2a
- Scenario: read_layout returns (shards, key_name, salt). Callers write `read_layout(db, name)[1] is not None` to mean "encrypted" (index.py:494, 517, 540, 542, 720), `layout[1]` / `layout[2]` (operations.py:44-45, 113), `defaults[1]`, `origin[1:]`, `origin[0] == destination[0]` (store.py:294-297, 320, 330) and `read_layout(db, name)[0]` for the shard count (readers.py:66). Readers.pools stores (generation, pool, rows, size) and is read as current[0], current[1], old[1] (readers.py:115, 125, 127, 158, 170-171, 187). `self.merged_schema(info, body)[3]` picks the schema out of a 4-tuple (store.py:407).
- Evidence: Reproduced for the pools tuple: refactor3.py introduces `class Pinned(NamedTuple): generation; pool; rows; size` on the scratch copy; 832 passed. The other sites are proven by reading the cited lines.
- Suggested fix: layout.py: `class Layout(NamedTuple): shards: int = 1; key_name: str | None = None; salt: bytes | None = None` with `@property def encrypted(self): return self.key_name is not None`. Return it from read_layout and create_layout and replace every `[1] is not None` with `.encrypted`. readers.py: the Pinned NamedTuple above. store.py: have merged_schema return a small NamedTuple (old, previous, metric, schema) and use `.schema` at line 407.

### [medium] Index-vs-scan equivalence helper catches Exception, so the comparison tests pass when every query is broken
- Where: reef/tests/test_index.py:60
- Verdict: unverified
- Status (2026-12-19): open (tests/test_index.py still catches Exception)
- Scenario: `both()` runs a query through IndexedSource and ListSource and records `(type(error), str(error))` for any Exception. Tests then assert `indexed == exhaustive`. Any bug in code shared by both paths (query.py, ranking.py, models.search) that raises TypeError, KeyError or RuntimeError produces two identical tuples and the test passes. Nothing asserts that a minimum number of queries succeeded.
- Evidence: Reproduced. <scratch>/r2-quality/plug/r2_break_rank.py is a scratch pytest plugin that makes reef.query._page raise RuntimeError for every ranked query. With it loaded, test_indexed_source_equals_scan (6 params), test_lifecycle_trains_migrates_and_stays_consistent and test_attribute_planner_falls_back_for_corpus_unsafe_and_broad_filters still report `8 passed`. <scratch>/r2-quality/count_errors.py shows that in a normal run 8-10 of the 60 random queries per seed compare error against error, and all of those are ValueError.
- Suggested fix: In both(): `except ValueError as error:` (the only class the API maps to 400). In test_indexed_source_equals_scan add `assert sum(isinstance(i, str) for i, _ in outcomes) >= 40` or similar, so the test fails if most queries stop returning results. Both changes keep today's suite green, because count_errors.py found only ValueError.

### [medium] 22 environment variables are read in 7 modules at different times; a mistyped integer starts cleanly and returns HTTP 400 to clients
- Where: reef/reef/models.py:239
- Verdict: unverified
- Status (2026-12-19): partly fixed: 16b0e2a adds config.env_int and most integer settings fail at startup; settings are still read in several modules
- Scenario: Read once at startup: REEF_API_KEY, REEF_DB, REEF_REGION, REEF_REQUIRE_KNN_FILTERS (api.py:133-142), REEF_READ_KEY, REEF_ACCESS_FILE (access.py:122-124), REEF_KEYS_FILE (layout.py:18), REEF_WRITE_BYTES_PER_SECOND (store.py:188). Read on every call: REEF_INDEX (index.py:100, every write and query), REEF_ANN_PROBES (index.py:547), REEF_LEGACY_I8 (query.py:280, per encoded vector), REEF_EMBED_URL / _MODELS / _MODEL / _DIMS (models.py:34-44), REEF_EMBED_MAX_INPUTS (163), REEF_EMBED_CONCURRENCY (168), REEF_EMBED_MAX_BATCH_SIZE (239), REEF_RERANK_MODEL / _URL (322-323), and REEF_EMBED_TOKEN / REEF_RERANK_TOKEN via an f-string (models.py:76-78), which a grep for the names will not find. REEF_DB's default "data/reef.sqlite3" is repeated at api.py:135, backup.py:30 and index.py:823. README mentions all 22, but in prose spread over lines 20-257 with no table. The 11 tunables in `index.settings` (index.py:29-41) are neither env-settable nor mentioned in README, and have no comments or units.
- Evidence: Reproduced. <scratch>/r2-quality/env_400.py sets REEF_EMBED_MAX_BATCH_SIZE=lots: create_app starts without error, then a write to an embedding namespace returns `400 {"status":"error","error":"invalid literal for int() with base 10: 'lots'"}`. README coverage checked by grep for each name.
- Suggested fix: Behaviour-preserving step: add reef/config.py with one small accessor per variable (`index_enabled()`, `ann_probes()`, `embed_max_batch()`, `db_path()`, ...) and a module docstring table (name, default, when it is read). Replace each os.getenv / os.environ call with the accessor and the three REEF_DB defaults with `config.db_path()`. Copy the table into README. Turn `index.settings` into a dataclass with a comment per field. Follow-up for the owner to decide, since it changes behaviour: validate the integer variables once in create_app so a typo fails at startup.

### [medium] create_app is one 307-line function (complexity 53); search_admitted threads four flags through two phases
- Where: reef/reef/api.py:132
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: create_app defines the auth middleware, 10 exception handlers and 17 route closures in one body. The handlers (164-211) do not use `store` or `cache`. search_admitted (359-403) sets `indexed`, `split`, `future`, `hit`, `rows`, `size` inside the transaction and then branches on the same flags again outside it, including an `if indexed: pass` arm with a comment (375-376). A reader must trace which of total/examined/size/hit/model_stats each arm sets. `poll` (270-285) embeds two raw SQL statements that repeat the expiry predicate of operations.expire (operations.py:55).
- Evidence: Measured with `ruff --select C901,PLR0915`: create_app has 152 statements and complexity 53. Reproduced the first step: refactor3.py moves the 10 handlers into a module-level `install_error_handlers(app)` on the scratch copy; 832 passed and complexity drops to 42.
- Suggested fix: (1) `install_error_handlers(app)` as verified. (2) In search_admitted introduce `class Outcome(NamedTuple): result; model_stats; total; examined; size; hit` and three helpers: `_search_indexed(db, info, body)`, `_search_partitioned(split)` and `_search_cached(rows, size, hit, future, info, body)`. The handler becomes: pick the path inside the transaction, obtain an Outcome, attach billing and performance. Keep the future.result() call outside the transaction as today. (3) Move poll's two SELECTs into `operations.lookup(db, name, token) -> (row, stale)`.

### [medium] The dense-vector type regex is written four times with different group conventions; `dim` means a Match in one function and an int in the next
- Where: reef/reef/ranking.py:197
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: schema.py:15 `_DENSE` (named groups multi/dims/dtype), index.py:90 `DENSE` (positional groups, `\d+`), ranking.py:197 (inline copy of index.DENSE) and models.py:290 (`\[(\d+)\](f16|f32)`). Callers use `dense.group(1)`, `dense.group(2)`, `dense["dims"]` and `match[1]` for the same things. `dense_query(query, vector_type, dim)` (ranking.py:151) takes a regex Match or None as `dim` and calls `dim.group(2)` (170), while the function directly above, `_late_interaction(..., dim)` (118), takes an int. index.py:640 passes `DENSE.fullmatch(kind)` as that argument.
- Evidence: Proven by reading the four definitions and their uses (index.py:108-116 and 640; ranking.py:151-172 and 197-200; models.py:290-299; writes.py:62-70).
- Suggested fix: Export one helper from schema.py: `def dense_shape(kind) -> DenseShape | None` returning NamedTuple (multi: bool, dims: int, dtype: str) built from _DENSE. Use it in index.columns, ranking._dense, models._resolve (keep its extra `dtype != "i8"` check) and writes._documents. Change the signature to `dense_query(query, dtype, dims=None)`. Stored schemas were already validated by schema._DENSE in merge_schema, so the stricter dims pattern does not change which types match.

### [medium] Rank-expression shape checks are copy-pasted across six modules
- Where: reef/reef/text_index.py:122
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: "Is this a BM25 leaf" (`len(expr) in (3, 4) and expr[1] == "BM25"`) appears at ranking.py:304, text_index.py:136 and 286, and attributes.py:50. "Is this a vector ranking" (3 items, op in ANN/kNN[/VectorDist]) appears at admission.py:15, index.py:629, readers.py:49, recall.py:31, ranking.py:360 and models.py:276. The Sum/Max/Product tree walk in text_index._leaves (122-139) re-implements the structure rules of ranking._score (251-263). The nesting limit 64 is a literal at ranking.py:240, text_index.py:123 and filters.py:48. If the grammar changes (for example a 5-element BM25 form), six places must change together.
- Evidence: Proven by reading; line list produced by grep for `"BM25"`, `("ANN", "kNN"` and `>= 64` in reef/reef.
- Suggested fix: Add to ranking.py: `MAX_EXPRESSION_DEPTH = 64`, `is_bm25_leaf(expr)`, `is_vector_rank(expr, ops=("ANN", "kNN"))` and `product_operands(expr) -> (weight, operand)` (the logic at ranking.py:259). Use them at the listed sites. Have text_index._leaves call is_bm25_leaf and product_operands rather than repeating the type checks.

### [medium] Three candidate planners use three conventions for "not applicable"; the candidate cap is computed twice; settings reach them three different ways
- Where: reef/reef/source.py:70
- Verdict: unverified
- Status (2026-12-19): partly fixed: 16b0e2a computes the candidate cap once (attributes.candidate_cap); the three 'not applicable' conventions remain
- Scenario: IndexedSource.select (70-94) chains three planners. attributes.candidates returns keys or None. text_index.select returns (rows, corpus) or None and uses a private `_Fallback` internally. index.select returns rows or raises the public `index.Fallback`. The same cap `min(attribute_cap, max(1, count // 4))` is computed at source.py:73 and text_index.py:290, with an unexplained `// 4`. text_index.select receives `posting_budget` and `attribute_cap` as arguments (source.py:84-85), index.select reads `settings.filter_budget` from module state (index.py:695), and source.py reads `index.settings.attribute_cap`. select() returns a pair `(rows, corpus)` whose second element is either the same row list or a BM25Corpus. `_bm25` switches on `isinstance(corpus, BM25Corpus)` (ranking.py:80) and no docstring says so.
- Evidence: Proven by reading source.py:70-94, attributes.py:115-127, text_index.py:114-119 and 265-319, index.py:95 and 647-676, query.py:326, ranking.py:78-89.
- Suggested fix: Give all three planners the same contract: `select(source, part, schema, metric) -> Selection | None` with `class Selection(NamedTuple): rows: list; corpus: list | BM25Corpus`. Wrap index.select's body so Fallback is caught inside it and None is returned. Each planner reads its own limits from settings. IndexedSource.select becomes a loop over (attributes.select, text_index.select, index.select) that returns the first non-None result, otherwise Selection(self.all(), self.all()). Add `def candidate_cap(count)` next to the settings with a comment explaining the quarter-of-namespace rule.

### [medium] text_index.select: 55 lines of nested try/except/else with three flags; _stream passes anonymous 4-tuples
- Where: reef/reef/text_index.py:265
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: select() has an outer try (275-317), an inner try/except/else (303-314), an if/else inside the else, and the flags `stream_terms`, `filtered`, `stream_filter` that together encode four execution strategies (bounded load, bounded load restricted to filter keys, unfiltered stream, stream over an equality filter). `_lookup` (142-160) has two unrelated bodies selected by `filtered is None` and returns the remaining budget as a third tuple element. `_stream` builds `(key, score, words, length)` tuples and unpacks them as `key, score, _, _` (245-262), and uses `for key in (row["id"],)` (257) as an assignment trick. The literal 500 for the IN-list batch is repeated at 158 and 216. 256, 1024 and 64 are unexplained.
- Evidence: Proven by reading text_index.py:122-319. ruff C901 reports complexity 16 for select.
- Suggested fix: Split into `_plan(source, part, schema, budget, cap) -> Plan` (NamedTuple: expr, field_terms, stream_terms, filtered, stream_filter, needed; raises _Fallback) and `_execute(source, plan, schema, metric)` with one early-return branch per strategy. Keep the single `except (_Fallback, ValueError): return None` around both calls so behaviour is unchanged. Split _lookup into `_lookup_all` and `_lookup_keys`. In _stream use `class Hit(NamedTuple): key; score; words; length` and a plain loop instead of the single-element `for`. Name the constants: `IN_BATCH = 500`, `MAX_STREAM_TERMS = 256`, `MIN_STREAM_BATCH = 1024`.

### [medium] index.update: 10 positional parameters, the training-due rule written twice, the same count queried up to three times, and a hidden work queue on the connection
- Where: reef/reef/index.py:415
- Verdict: unverified
- Status (2026-12-19): fixed in 16b0e2a (IndexedWrite, single training rule)
- Scenario: `update(store, db, name, codec, before, schema, metric, deleted, changed, removed)`: `codec` is used only for `codec.cipher is not None` (422), and `before` is a (schema, metric) tuple or None that is splatted (`signature(*before)`, `columns(*before)`) and indexed (`before[0]`, 449). The "should we train" rule is written at 455-456 as `newest is None or count >= growth * newest[2]` then `count >= train_min`, and again in the negative at 295 (`count < train_min or count < growth * trained`). Lines 455-456 call `_count()` (one SQL query each) up to twice per column on every write, on top of the count _apply already knows. `_training_state` (289-292) repeats the `_newest` query with a different column list. Maintenance is requested through `db.index_work.add(name)` (457, 512, 528, 543), an attribute attached to an empty `_Connection` subclass (store.py:86-87, 215) that has no comment.
- Evidence: Proven by reading index.py:282-303 and 415-457, and store.py:86-87 and 211-223.
- Suggested fix: (1) Pass `encrypted: bool` instead of `codec`, and `old_schema, old_metric` (or None) instead of `before`. (2) Add `def _training_due(count, trained): return count >= settings.train_min and count >= settings.growth * trained` and use it at 295 and 455 with `trained = newest.trained if newest else 0`. For newest None this equals today's expression because growth * 0 is 0. (3) Read `count = _count(db, name, col)` once. (4) Have _training_state call _newest. (5) Add a docstring to `_Connection`: "Connection carrying index_work, the namespaces whose index needs post-commit maintenance", and add `def request_maintenance(db, name)` in index.py so the four call sites say what they do.

### [medium] Unnamed numeric limits in the planners and stores; repeated literals for the same limit
- Where: reef/reef/index.py:314
- Verdict: unverified
- Status (2026-12-19): partly fixed: 16b0e2a names them in the index, storage and admission modules; query, ranking, api, models, schema and writes keep literals
- Scenario: index.py: 189 `4_000_000 // len(centroids)` (block size), 308 `range(3)` (training retries), 314 `min(4096, max(16, round(2 * math.sqrt(count))))` (k rule), 504 `batched(..., 1000)`, 614 `1e-9` / `1e-12` (tie margin), 642 `1e100`, 682 `max(4 * needed, 256)`. source.py:73 and text_index.py:290 `count // 4`. ranking.py: 51-52 `8192` (twice), 302 `709`, 323 `8`. query.py: 111 `8`, 290 `256`, 431 `16`. api.py: 57 `96`, 69 `512_000_000`. store.py: 213 `timeout=15`, 363-365 `1000` / `500` (backpressure window in ms), 418 `range(3)`. admission.py:26 `timeout=0.8`. layout.py: nonce length `12` at 65, 82, 89, 96 and `b"reef-key-check"` at 66 and 82. The maximum vector dimension `10752` is a literal at models.py:58-59, schema.py:175 and 302, writes.py:69. The valid-metric tuple is repeated at query.py:319, store.py:375, index.py:115, ranking.py:124 and 201. The read-only error string is repeated at api.py:308 and store.py:451. The operation TTL `3600` appears in three SQL strings (api.py:273 and 277, operations.py:55).
- Evidence: Proven by reading; line numbers collected by grep. `ruff --select PLR2004` counts 87 magic-value comparisons in reef/reef.
- Suggested fix: Give each a module-level name with a one-line reason, for example `KMEANS_BLOCK_ELEMENTS = 4_000_000`, `TRAIN_RETRIES = 3`, `MIN_CLUSTERS, MAX_CLUSTERS = 16, 4096`, `TIE_MARGIN = (1e-9, 1e-12)`, `MAX_QUERY_COMPONENT = 1e100`, `MAX_FTS_QUERY_CHARS = 8192`, `EXP_OVERFLOW_GUARD = 709`, `MAX_SORT_ATTRIBUTES = 8`, `MAX_SUBQUERIES = 16`, `MAX_JSON_DEPTH = 96`, `MAX_WRITE_BODY = 512_000_000`, `BUSY_TIMEOUT_SECONDS = 15`, `BACKPRESSURE_WINDOW_MS = 1000`, `NONCE_BYTES = 12`, `KEY_CHECK_AAD`. Put `MAX_VECTOR_DIMS = 10752`, `METRICS` and `READ_ONLY_MESSAGE` in schema.py / store.py and import them. Add `OPERATION_TTL_SECONDS = 3600` in operations.py, interpolated into the three statements.

### [medium] writes.apply() silently mutates the caller's schema and Store.write depends on it
- Where: reef/reef/writes.py:262
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: apply's docstring says it returns "final upserts, physical deletes, and write response". It also does `schema.update(working_schema)` on the dict the caller passed in. Store.write relies on that side effect: after the call at store.py:474-476 it re-checks `vector_columns(schema)` (477), reads `schema` for the id-type rule (480), the ann/metric rule (484-487), the tightened-filterable scan (490-497), and persists `json.dumps(schema)` (512). Read top to bottom, lines 477-478 look like an exact duplicate of the check at store.py:381-382 unless one knows that `schema` changed in between.
- Evidence: Proven by reading writes.py:103-105 and 262, and store.py:381-382 and 458-512. `apply(` has one production caller (store.py:474).
- Suggested fix: Zero-risk step: add to the apply docstring "Extends `schema` in place with attribute types inferred from the written rows". Add a comment at store.py:477: "apply() may have inferred new attributes into `schema`; re-check vector columns". Cleaner follow-up, still under an hour: have apply return the schema as a 4th element (`upserts, deletes, schema, response`), have Store.write pass `deepcopy(schema)` in, and update the callers in tests/test_writes.py.

### [medium] Store.write is 95 lines doing eight jobs, with an and/or conditional and a call kept only for its side effect
- Where: reef/reef/store.py:437
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: One method does: request validation (438-448), read-only and copy dispatch (449-453), backpressure window (457), schema merge and embedding staleness (458-460), dropped-column rewrite (461-473), apply (474-476), post-apply schema rules (477-488), tightened-filterable validation scan (490-502), namespace upsert (504-513), layout and codec (514-515), document persistence (516-523), index update (524-525) and window accounting (526-530). Line 529 uses `prepared and prepared.size or len(encode(body))`. In prepare(), line 406 calls `self.window(db, name, body)` and discards the result: it is there only so Backpressure is raised before the embedding provider is called, and nothing says so. `window` is a noun for a method that raises.
- Evidence: Proven by reading store.py:358-367, 387-414 and 437-531. ruff C901: complexity 25, 57 statements.
- Suggested fix: Extract without changing order: `_rewrite_dropped(rows, dropped) -> changed`, `_check_schema_after_apply(info, schema, old, metric, result, create, name)`, `_check_tightened_filterable(db, name, old, schema, upserts, deletes)`, `_persist(db, name, codec, changed, deletes) -> removed` and `_charge_window(db, name, started, used, prepared, body)`. Replace line 529 with `size = prepared.size if prepared and prepared.size is not None else len(encode(body))`. Rename window() to `check_backpressure` and comment line 406: "Raises Backpressure before we spend provider calls".

### [medium] 125 of 165 public functions and classes have no docstring, including the main entry points; two entry points name a parameter `rows` that also accepts a source
- Where: reef/reef/models.py:400
- Verdict: unverified
- Status (2026-12-19): partly fixed: 16b0e2a adds docstrings in the index and storage modules; others remain
- Scenario: No docstring on: models.search (400), Store and Store.write / copy / transaction / info / scan / window / merged_schema (store.py:183-437), text_index.fields / entries / insert / update / select (38, 46, 63, 83, 265; every public function in the module), attributes.fields / entries / insert / filter_keys, admission.is_knn / slots / QueryGate / admit (the slot-weight rule "kNN costs 2" is only in code), index.enabled / signature / valid / indexed / drop / probes, IndexedSource.select / lookup / all / count, readers.configure / scan / Readers.*, operations.enqueue / complete / run / recover, api.create_app / payload / metadata. `query(rows, body, ...)` (query.py:409-411) and `search(rows, body, ...)` (models.py:400-403) both start with `source = ListSource(rows) if isinstance(rows, list) else rows`. `IndexedSource.count` is a property that runs a SQL query per access, or a full namespace scan when not indexed (source.py:117-122).
- Evidence: Measured by <scratch>/r2-quality/survey.py (AST walk): 125 of 165 public defs lack a docstring; store.py 25, models.py 12, source.py 9, operations.py 9, index.py 8, readers.py 8, text_index.py 5, admission.py 5.
- Suggested fix: Write one-line docstrings, starting with the roughly 25 functions that other modules call: say what is returned, what None means, and which exceptions signal fallback. Examples: text_index.select: "Return (rows, BM25Corpus) holding every row that can reach the page, or None when the query needs the scan". admission.slots: "Concurrency slots a request costs: 1 per query, 2 per exact kNN". Rename the first parameter of query() and search() to `source` and document "a row source, or a plain list of rows". Add a class docstring to Store listing its transaction rules.

### [medium] operations.complete handles two unrelated job kinds in one function; the failure payload is built two ways; loggers are inconsistent
- Where: reef/reef/operations.py:90
- Verdict: unverified
- Status (2026-12-19): partly fixed: 851e6fd builds the failure payload in one place (_mark_failed); complete still handles two job kinds
- Scenario: complete() (90-154) opens a write transaction to publish progress. If the job is a recall it runs a read transaction, seals the result and finishes in a third transaction, then returns from the middle (135). Otherwise it falls through to a copy path that re-runs the same `SELECT name,result,body ...` (94-96 and 138-140) and uses a savepoint. `_failure(exc)` (85-87) builds `{"error": {"status_code": ..., "detail": {...}}}`, and run() builds the same structure by hand for 500 (168-171). run() calls `logging.getLogger("reef")` inline twice (163, 167) while index.py:26 uses a module-level `logging.getLogger(__name__)`.
- Evidence: Proven by reading operations.py:80-185.
- Suggested fix: Split into `_publish_progress(store, token) -> (name, state, body) | None`, `_complete_recall(store, token, name, state, body)` and `_complete_copy(store, token)`. complete() becomes four lines that dispatch on `"recall" in body`. Change `_failure(exc, status=None)` so run() can call `_failure(exc, 500)`. Add `logger = logging.getLogger(__name__)` at module top; if log routing by the name "reef" matters to the owner, keep the name but as a single module constant.

### [medium] Tests: no conftest.py, the same fixture and helpers redefined per file, files named after review rounds, and one 1,068-line file for three index structures
- Where: reef/tests/test_index.py:1
- Verdict: unverified
- Status (2026-12-19): partly fixed: 16b0e2a adds tests/conftest.py for shared fixtures; review-round file names and the large index test file remain
- Scenario: There is no tests/conftest.py. A `client` fixture is defined 6 times, and `TestClient(create_app(...))` with a bearer header is built 23 times across 16 files with different keys ("k", "local", "test", "test-key"). `write` helpers exist with three signatures (test_index.py:44, test_review_fixes.py:17, test_compat_coverage.py:24). File names describe when tests were written, not what they test: test_review_fixes.py (schema inference, duplicate ids, ann config), test_reader_fixes.py, test_operation_fixes.py, test_storage_edges.py, test_compat_coverage.py, test_local_extensions.py. To find the tests for store.copy one must search five files. tests/test_index.py covers IVF lifecycle, crash recovery, attribute postings and BM25 postings, and imports constants from another test module (`from tests.test_crash import EXIT_AT_CRASH, WRITER`, line 425).
- Evidence: Counted with grep: `def client(` 6 times; `TestClient(` 23 times in 16 files; `ls tests/conftest.py` fails. Suite size: 36 files, 6,746 lines, 832 tests.
- Suggested fix: Add tests/conftest.py with `client` (TestClient plus auth header), `store` (Store(tmp_path / "reef.db")), `write(store_or_client, name, body)` and the `small` index-settings fixture, and delete the per-file copies. Move EXIT_AT_CRASH and WRITER into tests/crash_helpers.py. Split test_index.py along the module split into test_vector_index.py, test_attribute_index.py and test_text_index.py (test functions move unchanged). Rename the *_fixes / *_edges files after the unit they exercise (test_schema_inference.py, test_readers.py, test_operations_retry.py, test_copy.py).

### [low] index.verify is a 101-line function that checks three structures through one closure
- Where: reef/reef/index.py:713
- Verdict: unverified
- Status (2026-12-19): fixed in 16b0e2a
- Scenario: verify() builds five expected sets in one pass over the documents (728-745), then compares vectors (749-760), attribute postings (761-765), three text tables (766-776), stray columns (777-780), cluster placement (781-798), drained generations (799-806) and counts (807-812), reporting through a nested `report` closure. Adding a check for one structure means reading all of it.
- Evidence: Proven by reading index.py:713-813. ruff: complexity 16, 55 statements.
- Suggested fix: Keep the single document pass, but collect into a small `Expected` dataclass (vectors, attrs, postings, lengths, totals, docs). Then call `_verify_vectors(db, name, expected, found, report)`, `_verify_clusters(db, name, actual, report)`, `attributes.verify(db, name, expected.attrs, report)` and `text_index.verify(db, name, expected, report)`. Pass `report` as a parameter instead of closing over `problems`.

### [low] Planner fallbacks swallow ValueError from execution as well as validation, with no log line
- Where: reef/reef/text_index.py:315
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: text_index.select wraps planning and execution (275-314, including _stream, _load and rank) in `except (_Fallback, ValueError): return None`. index.select converts ValueError from plan() and from the filter predicate into Fallback (653-655, 705-707). readers.partitioned returns None on ValueError (readers.py:159-162) and Store.prepare returns None (store.py:410-413). The intent, stated in comments, is to let the exhaustive engine raise the client error in its own order. The side effect is that a ValueError raised by a defect inside the indexed path (for example `int(key)` at text_index.py:192 or a `zip(strict=True)` mismatch) becomes a silent full scan: correct results, an unexplained slowdown, and nothing in the logs. Separately, index.maintain's `except Exception` (411) is logged and intended, but its guard is named `_training_lock` / `_training` although it covers draining as well.
- Evidence: Proven by reading the cited lines. No logging call exists in text_index.py, source.py or attributes.py (grep getLogger: only index.py:26 and operations.py:163, 167).
- Suggested fix: Behaviour-preserving: add `logger.debug("%s: BM25 index not used: %r", source.name, exc)` in the except at text_index.py:315 and `logger.debug(...)` at source.py:92 where index.Fallback is caught, so a fallback rate is observable at DEBUG. Rename `_training_lock` / `_training` to `_maintenance_lock` / `_maintaining`. A later step the owner can weigh: narrow the try to the planning half once item 13's _plan/_execute split exists.

### [low] Fetch-by-key with lazy scan fallback is implemented twice (Rows and IndexedSource), and IndexedSource has an attribute born outside __init__
- Where: reef/reef/source.py:51
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: store.Rows.get (store.py:141-154) and IndexedSource.fetch (source.py:51-68) both run `SELECT body FROM docs JOIN payloads USING(pid) WHERE name=? AND key=?`, open with the codec, json.loads, memoise in `self.fetched`, and switch to `self.scanned` after a scan. The docs/payloads join is spelled out six times (api.py:92 and 349; source.py:58; store.py:147, 162, 239). The "scan and sum sizes" loop is written three times (readers.py:32-38, readers.py:75-78, source.py:108-112). IndexedSource.by_key is created only inside all() (source.py:113) but read in fetch() (54); lookup() rebuilds a `by_id` dict on every call (98) although ListSource caches the same thing.
- Evidence: Proven by reading the cited lines; the join occurrences were found with grep.
- Suggested fix: Add `Store.get(db, name, codec, key) -> (row, size) | None` and use it in Rows.get and IndexedSource.fetch. Have IndexedSource.all() call `readers.scan` (or move that helper to Store as `scan_all(db, name) -> (rows, size)` and use it in all three places). Initialise `self.by_key = {}` in __init__ and build `self._by_id` once alongside it in all().

### [low] Eight underscore-private names are imported across modules
- Where: reef/reef/text_index.py:9
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: `_bm25_query` (text_index.py:9, from ranking), `_scalar` (attributes.py:6 and filters.py:9, from schema), `_vector_values` (recall.py:7 and writes.py:10, from schema), `_DENSE` (writes.py:9, from schema), `_documents` (store.py:18, from writes), `_parse_limit` (readers.py:9, models.py:13, index.py:619, text_index.py:272, from query), `_page` and `_project_attributes` (models.py:13, from query). The underscore tells a reader these are safe to change locally, which is not true. `_bm25_query` also returns an anonymous 6-tuple that text_index unpacks as `_, terms, prefix, *_` (text_index.py:278).
- Evidence: Found with grep for `^from \.[a-z_]+ import .*\b_` in reef/reef plus the multi-line import in writes.py.
- Suggested fix: Rename to public names where they are defined and update the importers: parse_limit, page, project_attributes (in the paging module from item 1), coerce_scalar, decode_vector_values, DENSE, request_documents, bm25_query. Make bm25_query return `class BM25Query(NamedTuple): config; terms; prefix; k1; b; k3`. This is rename-only, and ruff's F-rules will flag any missed site.

### [low] Test-only hooks live in production classes
- Where: reef/reef/store.py:132
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: `Rows._eager = False` (store.py:132, 138-139) is never set by production code; only tests/test_write_path.py:230 patches it to True to get a reference implementation. `IndexedSource.vectors` (source.py:47, incremented at index.py:676) is never read by production code; only tests/test_index.py:264 and 672 read it. Both look like features to someone reading the class.
- Evidence: Verified with grep: `_eager` has 2 references in reef/reef and 1 in tests; `.vectors` on a source has 1 write site in reef/reef (index.py:676) and 2 reads in tests.
- Suggested fix: For _eager: in the test define `class EagerRows(Rows)` whose __init__ calls `self.scan()` and patch `reef.store.Rows` with it, then delete the flag. For vectors: either report it (for example in the debug log proposed above) and document it as "vectors scored by the ANN planner" in the class docstring, or add the comment "Instrumentation read by tests".

### [low] Dead and duplicate helpers: tokenize_positions is never called; query._attribute_type duplicates schema.type_of; ranking re-exports tokenize
- Where: reef/reef/text.py:183
- Verdict: unverified
- Status (2026-12-19): open (text.tokenize_positions is still unused)
- Scenario: `tokenize_positions` (text.py:183-189) has no caller in reef, tests, benchmarks or scripts. `_attribute_type(name, schema)` (query.py:441-443) sits after the public `query()` at the bottom of the file, is used only by models.py:289 and 377, and is equivalent to `type_of(schema.get(name))`. `from .text import tokenize as tokenize` (ranking.py:13) exists only so filters.py:319 and tests/test_ranking.py:5 can import it from ranking.
- Evidence: Verified. A scratch AST/grep script found tokenize_positions referenced once in reef/reef (its definition) and zero times elsewhere; docs/REVIEW-FINDINGS.md:354 also notes it "exists but is never called". refactor1.py replaces _attribute_type with type_of on the scratch copy and the suite passes (832 passed after refactor3.py).
- Suggested fix: Delete tokenize_positions, or leave it with a comment pointing at the open phrase-position finding in docs/REVIEW-FINDINGS.md:354 if the owner plans to use it for that fix. Replace the two _attribute_type calls with `type_of(schema.get(...))` and delete the function. After item 1, import tokenize from reef.text in tests/test_ranking.py and drop the re-export.

### [low] Wall-clock assertions, one sleep-based ordering, and assertions on private state in tests
- Where: reef/tests/test_reader_fixes.py:85
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: tests/test_reader_fixes.py:85 uses `time.sleep(0.1)` to give a second thread time to reach the shared-load wait before unblocking the first. If the second thread is slower than 100 ms it would see an installed pool and return hit=True, failing the assertion at line 88. Wall-clock bounds: tests/test_highlight_limits.py:100-102 (`< 0.5` s over 200k characters, 5 parametrisations), tests/test_limits.py:35-38 and 70-76 (`< 1` s). tests/test_admission.py:14-20, 26 and 46-50 monkeypatch `gate._changed.wait` and assert on `gate._active`, so renaming a private attribute breaks the tests. Slowest tests: test_index.py::test_recall_and_probe_budget 6.4 s (about 12% of the suite) and six test_oracle vector-exhaustive cases at 1.3-3.1 s each.
- Evidence: Measured with `pytest --durations`: the timing-bounded cases take 0.03 s against a 0.5 s limit and 0.11 s against 1 s on this loaded 4-core machine, so the margins are wide and I did not observe a flake. The sleep race is proven by reading readers.py:156-172 with the test.
- Suggested fix: test_reader_fixes.py:85: replace the sleep with an Event set from a wrapper around `cache.loads.get`, or poll `second.running()` and then wait on the load Future, so ordering is explicit. Timing tests: assert on operation counts (for example a counter passed to _fragment_ranges, or `len(ranges)`) or raise the bounds to 5 s and mark them `@pytest.mark.timing`. test_admission: add a public `QueryGate.active(name)` read accessor and assert through it. Mark the 6 s recall test `@pytest.mark.slow` in pyproject so the default developer loop can deselect it.

### [low] Additive schema migrations are hand-rolled in two modules with the same PRAGMA pattern
- Where: reef/reef/store.py:199
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: Store.__init__ checks `PRAGMA table_info(docs)` for `shard` and `PRAGMA table_info(namespaces)` for `last_write_at` (store.py:199-209). index.install checks `PRAGMA table_info(index_meta)` for `changes` and `identity` (index.py:136-143). Each has its own follow-up UPDATE. There is no single place that lists which columns were added after the first release. index.install runs `executescript("BEGIN IMMEDIATE;\n" + DDL)` inside `with db:` (134-135) with no comment explaining why BEGIN is embedded in the script.
- Evidence: Proven by reading store.py:193-209 and index.py:132-143; grep finds `PRAGMA table_info` at index.py:136 and store.py:199, 203.
- Suggested fix: Add to store.py `def add_column(db, table, column, ddl, backfill=None)` that runs the PRAGMA check, the ALTER and the optional backfill statement, and call it four times (twice from index.install). Add the comment at index.py:135: "executescript commits first; BEGIN IMMEDIATE takes the write lock so concurrent startups do not race on CREATE".

### [low] Older long functions with clearly separable blocks (apply 182 lines, merge_schema 140, compile_expression 81, _score 81)
- Where: reef/reef/writes.py:89
- Verdict: unverified
- Status (2026-12-19): open
- Scenario: These predate the 36 commits but dominate the complexity report: writes.apply (182 lines, complexity 44, five nested closures), schema.merge_schema (140 lines, complexity 48), aggregate_expr.compile_expression (81 lines, four nested closures, complexity 24), ranking._score (81 lines, one if-chain over nine operators, complexity 23). In each, some blocks do not depend on the surrounding closure state.
- Evidence: Measured with survey.py and `ruff --select C901,PLR0915`. Blocks identified by reading: writes.py:232-260 (response counts and billing; uses only affected, body, working_schema, rows, read_ids, schema); schema.py:300-327 (dense/ann validation; uses only spec, prior, kind, metric, name); aggregate_expr.py:92-121 (Cast and DateTrunc/DatePart nodes); ranking.py:288-303 (Saturate/Decay).
- Suggested fix: One extraction per function, moving code verbatim: writes.py `_summarise(affected, body, working_schema, rows, read_ids, schema, conditions) -> response fields`; schema.py `_validate_ann(name, spec, prior, kind, metric)`; aggregate_expr.py module-level `_compile_cast(first, second, compile_node)` and `_compile_date(op, first, second, compile_node)`; ranking.py `_saturate_or_decay(op, values, options)`. Run tests/test_writes.py, test_schema*.py, test_aggregate_expr.py and test_ranking.py after each.
