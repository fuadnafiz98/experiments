# r7-write report (write path, admission, robustness)

Base c55ad2d. Scratch: (session scratch)/r7-write.

## A1 admission under burst - no defect, no change
Reading: ticket() is taken on the event loop before to_thread (limiter size = executing+waiting = 24 = max tickets,
so a ticket holder never waits for a query worker unless async recall operations occupy query_workers - they take no
ticket; that only adds latency, the 0.8 s deadline starts inside the worker thread so it cannot cause a 429).
All three holds (ticket, gate.admit, execute) release in `finally` of a contextmanager; the gate/execute waits use
Condition.wait_for with the timeout; anyio run_sync is not abandoned on cancel, so a client disconnect keeps the
ticket until the thread finishes (correct, prevents over-subscription). Waiting is not FIFO: Condition.notify_all
lets a newly arriving thread barge ahead of a woken waiter, but every waiter is bounded by the 0.8 s deadline, so
the worst case is a 429, not starvation; throughput is unchanged. Not changed (policy, not a defect).
With k6 at 16 VUs, at most 16 requests are in flight, so ticket exhaustion (24) cannot happen and the 16-slot
namespace gate needs 8 concurrent kNN on one namespace; the 429s seen in r5 therefore come from execute(): 8
executing queries held all slots for longer than 0.8 s, i.e. the server was not completing work fast enough.
Experiment (scratch a1_sim.py): real QueryLimit+QueryGate, 12 namespaces, open-loop 24/s, 16 "VUs", 10% of queries
raise, GIL-bound fake queries (CPU cost via thread_time), optional global stall (all queries blocked) at t=2 s:
  cost 10/25/35 ms (util .24/.60/.84), no stall: 0 x 429, 0 dropped, p99 15/32/52 ms
  cost 45 ms (util 1.08): 4 x 429, 11 dropped, p99 1049 ms; cost 60 ms (util 1.44): 15 x 429, 25 dropped, p99 1277 ms
  cost 25 ms + 1.0 s stall: 3 x 429, 10 dropped, p99 1185 ms; cost 35 ms + 0.5 s stall: 1 x 429
  every run ended with stats {'tickets': 0, 'executing': 0} and gate {} (no counter drift, exceptions included).
Conclusion: the collapse signature (p99 ~1-2 s, 429s from the execute wait, dropped arrivals) is exactly what the
admission produces under overload or a ~1 s process-wide stall at moderate load; the slower base was close to
saturation (util near 1 per GIL), the faster candidate (= this revision) has headroom. Admission correct; no change.

## A2 validate before load (REEF_INDEX=0 / pinned) - not done, reasoning
The validation order lives in query._single/models._search (not my files). The first data-independent checks in
models._search are "Query request must be an object" (unreachable: payload already rejects non-objects - checked 5
non-object bodies x 8 routes, all 400 "Expected a JSON object") and "Expected one to sixteen queries". Everything
after that (aliases, rerank options, _resolve of rank_by with embeddings, per-row filter evaluation, then limits)
either may call providers or is interleaved with data-dependent errors ("Incompatible values ..."), so a pre-check in
api.py cannot be shown to preserve the winning error except for the queries-count shape, which is a negligible share
of invalid bodies. A lazy ListSource (scan on first select) would extend E3 to REEF_INDEX=0, but needs the search
moved inside the read transaction and changes billing size when the engine never calls select; that is a query/source
change outside my files. Left as is.

## B ingest profile and change
Scratch ingest.py: 20,000 docs (384-dim f32 vectors, one FTS text field, category/price/tags), 20 batches of
1,000 through TestClient, REEF_INDEX default (on), OPENBLAS_NUM_THREADS=1, 4 vCPU shared with other agents
(load ~2, so wall numbers are noisy).
Baseline c55ad2d: 1225 / 1157 / 1262 / 1148 / 828(loaded) rows/s. cProfile top cumulative (35.7 s profiled):
 store.submit 27.0, Store.write 24.7, writes.apply 13.9, schema.validate_row 13.1, _normalize_value 11.8,
 schema._dense_vector 11.3, schema._precision (7.68M calls) 9.8, store.encode 8.3 (json iterencode 7.0),
 api.parse_body 7.0, index.update 6.0, sqlite executemany 5.2, text_index.update 3.8, schema._finite 3.6.
Wall breakdown without profiler (wrapped timers, per 20 batches) before -> after:
 Store.write 9.78 -> 7.78 s, writes.apply 2.77 -> 1.13 s, parse_body 5.43 -> 5.08 (noise; = json.loads +
 encode(body) validation, both C), index.update 3.27 -> 3.15 (not my files), row encode 3.19 -> 2.98
 (float repr of 17-digit doubles; unavoidable without changing stored bytes).
Change B1 (reef/reef/schema.py): `_f32_fast` - when dtype is f32 and every coordinate is exactly a float,
round the whole vector through numpy float32 at once; if any rounded value is not finite (NaN, inf, beyond
float32 range) or any coordinate is not a float (int, bool, other), fall back to the unchanged per-coordinate
`_precision` loop so the first failing coordinate's error message wins exactly as before.
Microbench _dense_vector 384-dim: 154 -> 25 us/vector. Ingest: 1157/1262 -> 1284/1305/1337 rows/s
(about +10%; same-load paired run 828 -> 943 rows/s, +14%).
Second improvement: none worth it. Per-row INSERTs cost ~27 ms/batch of ~390 ms; check_circular=False in
encode measured no gain (216-222 vs 222-224 ms/1000 rows); parse_body's encode(body) defines error messages
(lone surrogates, non-finite) so replacing it is not provably identical. Remaining cost is JSON in/out and
index maintenance in index.py/text_index.py (not my files).
Proof of identical content: same ingest on before/after into fresh DBs, every table compared row by row
(scratch cmpdb.py): all tables SAME except index_meta.identity (randomblob) and namespaces timestamps;
index_meta without identity and namespaces without timestamps are identical (md5 equal).
`python -m reef.index_cli --db <after.db> check` -> "1 namespaces checked, 0 problems".
Test: tests/test_r7w_schema_vectors.py (11 tests): differential fast vs per-coordinate over 300 random vectors
spanning 1e-45..1e38 plus edge values (-0.0, subnormals, FLT_MAX, just below the overflow half-ulp), fallback
cases keep the reference result/error (ints, bools, NaN, inf, overflow, 10**400, mixed invalid order), f16/i8
unaffected. Mutations: float16 cast -> 1 fail; dropping the isfinite fallback + accepting ints -> 5 fail.

- equiv driver (r5 equiv_driver.py, before vs after): fixed 815 queries cross-mismatch 0 internal 0; random seed 7 x600 cross 0 internal 0.
## A3 concurrency / robustness experiments
Real uvicorn on 127.0.0.1:19611/19612 (scratch serve.py, a3.py, a3c.py), in-process for a3b/a3d.
1. 8 threads x 30 upserts of 20 overlapping ids into one namespace: 240 x 200, count 446 == distinct ids, every
   rows_affected == 20. 2. 8 namespaces x 20 batches in parallel: 160 x 200, every count 1000.
3. 8 concurrent delete_by_filter over overlapping ranges of 1000 docs: all 200, sum rows_deleted 1000, 0 left
   (no double counting). 4. one request with upsert+patch_rows+delete_by_filter+patch_by_filter+deletes:
   applied delete_by_filter -> patch_by_filter -> upserts -> patches -> deletes; a patch of an id deleted earlier
   in the same request is skipped; upsert and patch of the same id -> 400 "duplicate document ID in write
   request". Consistent with documented order; no change. 5. schema updates (POST /v1 schema, 15) racing 4
   writer threads: 135 x 200, no 5xx. 6. copy_from/branch_from during 20 x 100-row writes: all 200, every copy
   count a multiple of 100 (snapshot-consistent). 7. backup_to_file 64 times while 60 x 50-row writes commit:
   every backup integrity ok, docs count a multiple of 50, docs == payloads.
Operations crash recovery: covered by tests/test_crash.py and test_operation_fixes.py (run below); not re-done.
BUG FOUND (metrics/access log): an unhandled exception (500) is recorded as status "disconnected" in the
access log and reef_http_requests_total{status="disconnected"}, so 5xx are invisible to operators. Reproduced
(scratch a3d.py): run_search patched to raise -> client gets 500, access log "POST ... disconnected 2.5ms -",
no 5xx counter. Cause: AccessMiddleware is the outermost user middleware, but Starlette's ServerErrorMiddleware
wraps it and sends the 500 after the exception passed through. Fix (reef/reef/metrics.py): when the app raised
an Exception before any response started and the client did not disconnect, record status 500
(UNHANDLED_ERROR_STATUS); size stays "-". A response that already started keeps its sent status.
Test tests/test_r7w_metrics.py (2 tests): full app 500 -> access line "500", 5xx counter +1, query slots back
to 0 (fails on c55ad2d metrics.py: verified); exception after response start keeps "200".
Behaviour change (operator-visible only, not client-visible): 500s logged/counted as 500/5xx not "disconnected".

## C cleanup - Store.write (reef/reef/store.py)
Extracted three named helpers with docstrings from Store.write, same order of operations and same code:
`_without_dropped(rows, dropped)` (strip removed attributes, return changed rows), `_check_tightened_strings`
(validate kept documents when a string attribute becomes filterable again), `_save_namespace` (namespace upsert
with last_write_at rule). Store.write drops from ~105 to ~80 lines; no signature, name or import changes.
Not touched: create_app (long, but a flat list of route closures sharing `store`/`cache`; splitting would need
passing those around or moving code - more churn than clarity), writes.apply (not reviewed in time),
models.py split (would move code between modules - forbidden).

## Final runs (worktree with all changes)
- python -m pytest -q: 991 passed, 12 subtests passed (79.7 s), rc 0.
- REEF_TEST_SEEDS=0..15 REEF_TEST_STEPS=256 tests/test_simulation.py + tests/test_crash.py: 19 passed, rc 0.
- REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000 tests/test_wire_fuzz.py: 1 passed, rc 0.
- python -m scripts.check_refinement: Lean/SQLite 7203 traces, Lean/query gate 2187, Lean/aggregate 1248 agree; rc 0.
- ruff 0.17.7 format + check clean on store.py, schema.py, metrics.py and both new test files.
Existing tests edited: none.
