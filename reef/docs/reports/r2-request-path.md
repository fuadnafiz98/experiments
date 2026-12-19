# R2 request-path fixes (report)

Owner files: reef/reef/api.py, admission.py, operations.py, recall.py, legacy.py. Tests: reef/tests/test_request_limits.py.
Method: reproduce (test against a scratch copy of HEAD sources), fix, regression test, run affected files.

## 1. Global query cap + /healthz off the worker pool (findings: "Admission waits inside the shared 40-thread worker pool...", "/healthz shares the request thread pool...", "No global bound on scan-query concurrency...")
- Reproduced: yes. New tests run against a scratch copy with HEAD versions of the source files:
  `test_global_query_cap_across_namespaces_keeps_writes_and_health` (5 queries on 5 namespaces all entered execution, no 429)
  and `test_healthz_answers_when_request_thread_pool_is_exhausted` (anyio default thread limiter shrunk to 1 token,
  one blocked query -> /healthz never answered: TimeoutError). Both pass after the fix.
- Changes:
  - admission.py: new `QueryLimit` (process-wide): `ticket()` bounds executing+waiting threads in the query path
    (immediate QueryBusy/429 when full), `execute(deadline)` bounds concurrently executing queries, waiting until the
    same 0.8 s admission deadline. `QueryLimit.from_env()` reads REEF_MAX_CONCURRENT_QUERIES (default 8) and
    REEF_MAX_QUEUED_QUERIES (default 16); bad values raise ValueError at startup (`env_count`).
    `QueryGate` (Lean-checked per-namespace gate) is unchanged.
  - store.py (NOT an owned file; minimal edit): `Store.__init__` creates `self.query_limit`; `Store.admit_query` is now a
    contextmanager composing ticket -> per-namespace QueryGate -> execute(deadline); optional `weight=` parameter;
    `_pinned()` helper. Pinned namespaces still bypass the per-namespace gate (Lean model) but now go through the
    global ticket/execute limit, which also bounds finding 2.
  - api.py: `/healthz` and `/` are `async def`, using `HealthProbe`: result cached 1 s (HEALTH_CACHE_SECONDS), probe
    runs on a dedicated single-thread executor with a 1 s timeout; `probe_storage` does a short read plus
    `BEGIN IMMEDIATE; ROLLBACK` with 0.2 s busy timeout. Response body stays exactly `{"status":"ok"}` (benchmarks/harness.py compares it), and the write-lock result is in the `x-reef-writable: true|false` header; 503 JSON
    error if the read fails. Probe failures are logged (warning). `app.state.query_limit` exposed for tests.
  - README: one line in "Storage and access".
- Tests added: test_query_limit_unit_bounds_tickets_and_execution, test_query_limit_rejects_bad_environment,
  test_global_query_cap_across_namespaces_keeps_writes_and_health, test_healthz_answers_when_request_thread_pool_is_exhausted,
  test_healthz_reports_write_lock_and_caches.
- Existing test changed: tests/test_admission.py::test_v2_legacy_and_async_recall_share_query_admission now sets
  REEF_MAX_CONCURRENT_QUERIES=32, because it holds 8 queries on one namespace while querying another and isolates the
  per-namespace gate (the global cap of 8 would otherwise return 429 for the other namespace). Nothing else changed.
- scripts.check_refinement: passes (7203 / 2187 / 1248).
- Unsure: total wait may slightly exceed 0.8 s (pin lookup + gate + execute share one deadline computed before the
  ticket). With the default 40 anyio threads, queries hold at most 24 threads; if REEF_MAX_* are raised above ~40 total,
  starvation returns (documented implicitly; could add a startup warning). /healthz "writable" false is reported with
  status 200 (liveness), not 503, so a long write transaction does not restart the container.

## 2. Pinned namespaces bypass admission and queue without bound inside worker threads
- Reproduced: yes. `test_pinned_namespace_burst_is_bounded_and_gets_429` (pinned namespace, 1 replica, reader search
  blocked, burst of 10) against HEAD sources: 0 requests rejected, all 10 sat in worker threads.
- Change: none beyond finding 1. Pinned queries still skip the per-namespace 16-slot QueryGate (that is part of the
  Lean-checked model and asserted by tests/test_admission.py), but Store.admit_query now takes the global ticket and
  executing slot for them too, so a pinned burst occupies at most executing+waiting threads and the rest get 429.
- Test added: test_pinned_namespace_burst_is_bounded_and_gets_429 (also checks a write to another namespace and
  /healthz succeed during the burst).
- Unsure: a pinned query holds an executing slot while it waits on `future.result()` for the reader pool; with 1
  replica and 8 global slots, 7 slots can be spent waiting on that pool. No per-pinned-namespace queue bound was
  added (would need a QueryGate change); the global bound removes the starvation.

## 3. Legacy GET/HEAD /v1/namespaces/{name} load the whole namespace with no admission (+ hint_cache_warm)
- Reproduced: yes. `test_legacy_full_namespace_reads_share_the_global_query_cap` (global cap 1, queue 0, one blocked v2
  query holding the slot) against HEAD sources: legacy export GET returned 200 instead of 429.
- Changes:
  - legacy.py: `SCAN_WEIGHT = 1` constant; `export` wraps `store.snapshot` in `store.admit_query(name, {}, weight=SCAN_WEIGHT)`;
    `head` is admitted the same way and no longer decodes the namespace: `count(*)` from docs plus the first decoded
    document for the dimension header (same headers and values as before).
  - api.py: `hint_cache_warm` is admitted with `legacy.SCAN_WEIGHT`.
  - Legacy `/query` already used admit_query, so it gets the global cap through finding 1.
- Test added: test_legacy_full_namespace_reads_share_the_global_query_cap (also checks HEAD headers and export output).
- Unsure: export still loads and sorts the whole namespace per page (ids may be ints, so SQL ORDER BY key on the
  text column would change ordering); only its concurrency is bounded now. The reviewer's "slot weights" finding
  (aggregates = 4) is not mine and was not changed.

## 4. _debug/recall amplification ("_debug/recall lets a read-only key produce a 385 MB response..." and "/_debug/recall decodes the whole namespace")
- Reproduced: yes (small scale). Against HEAD sources: unknown 1 KB field accepted (200), a 4x4 ground-truth result
  is not size-bounded, a second pending recall on one namespace is accepted without limit. The 385 MB case was not
  re-run at full size; num=100, top_k=3000 is now rejected up front.
- Changes:
  - recall.py: `validate(body)` (run before any work or storage): only {num, top_k, filters, rank_by,
    include_ground_truth}; num 1..100 (unchanged); top_k int 1..10,000 (query limit); num*top_k <= REEF_RECALL_MAX_ROWS
    (default 10,000). `evaluate` raises 400 when the encoded result exceeds REEF_RECALL_MAX_RESULT_BYTES (default 4 MiB),
    which bounds both the sync response and the stored async result.
  - api.py: `evaluate_recall` validates before choosing sync/async, so invalid async requests return 400 at once and
    nothing is written to `operations`/`pending`.
  - operations.py: `schedule_recall` validates; `_check_pending_recalls` caps queued recalls per namespace at
    REEF_MAX_PENDING_RECALLS (default 4) -> QueryBusy (429). Uses json_extract on the pending body.
  - Recall request body size is also bounded by the query-route body limit added in finding 6.
- Tests added: test_recall_rejects_unknown_and_oversized_requests_before_storing,
  test_recall_result_size_is_bounded_for_sync_and_async, test_pending_recalls_per_namespace_are_capped.
- Existing test changed: tests/test_contract.py::test_async_recall_and_polling expected an invalid async recall
  ({"num":0}) to return 202 and a stored 400 error; it now expects an immediate 400 with no Location (the reference
  says Prefer: respond-async is only a hint). Only those two lines changed.
- NOT fixed: "/_debug/recall decodes the whole namespace". I tried computing ground truth through IndexedSource
  (vector sidecar + exact kNN) but tests/test_index.py::test_indexed_recall_uses_the_index requires ground truth to be
  independent of IndexedSource (otherwise an index bug would be invisible to recall). I reverted that and kept the
  independent row scan. Its cost is now bounded by the global query cap (finding 1), num*top_k and the result cap.
  A memory-light independent ground truth (stream rows once, keep per-sample top-k heaps) would be the follow-up.

## 5. Pending operation failure crashes startup ("A pending async operation that fails with a storage error stops the server from starting" + "Pending operations are re-run synchronously inside create_app at startup with no error guard")
- Reproduced: yes. `test_failing_pending_operation_does_not_stop_startup` (pending copy whose Store.write raises
  "database or disk is full"): against HEAD sources create_app raises sqlite3.OperationalError.
- Changes (operations.py): `recover()` wraps each token: any exception is logged with `logger.exception` and the
  operation is finished with an error result (503 for OperationalError, 500 otherwise) via new `_mark_failed()`,
  which `run()` now also uses (same payload as before). If even the failure write fails, it is logged and the row stays
  pending; startup continues. Module-level `logger = logging.getLogger("reef")`.
- Test added: test_failing_pending_operation_does_not_stop_startup (also checks a later pending recall still completes
  and the failure is logged).
- Not changed: recovery still runs synchronously in create_app before the port opens (tests/test_contract.py
  test_async_recovery_and_encrypted_results relies on recover() completing recalls). Moving it to a background thread
  after startup is the remaining part of the reviewer's suggestion.

## 6. Decoded-body JSON amplification ("A 61 KB gzip request from a read-only key makes the server allocate 3 GB")
- Reproduced: yes, in-process: `api.parse_body` on a 7.8 KB gzip body decoding to 8 MB of `[],` accepted it,
  peak traced allocation 350 MB, 10.5 s. (Not re-run at 60 MB.)
- Changes (api.py): `body_limits(route)`: write routes (POST /v1|v2/namespaces/{name}) keep 512,000,000 decoded bytes,
  now configurable as REEF_MAX_WRITE_BODY_BYTES; every other body route (query, explain, recall, schema, metadata
  PATCH, /v2 async copy) gets REEF_MAX_QUERY_BODY_BYTES (default 4 MiB, was 64 MiB) and REEF_MAX_QUERY_JSON_CONTAINERS
  (default 100,000). `parse_body(..., max_containers)` counts `[` and `{` bytes in the decoded data before json.loads
  (brackets inside strings count too, which only makes it stricter). Removed the now-unused MAX_BODY constant.
- Tests added: test_query_route_rejects_amplified_gzip_bodies_before_parsing (200k containers rejected without the big
  body ever reaching json.loads; 5 MiB decoded query rejected; recall route covered; env override works; write route
  has no container cap). Fails on HEAD (the nested body reaches query validation instead).
- Existing test changed: tests/test_limits.py::test_body_parsed_off_event_loop sends 1M empty arrays to /query to
  make parsing slow; it now sets REEF_MAX_QUERY_JSON_CONTAINERS=2000000 so it still exercises the off-loop parse.
- Not done: no semaphore on concurrent large parses; write routes can still be amplified up to 512 MB by a write key
  (only the read-key/query path was in scope). The second `encode(body)` validation pass was left as is.
- README: two lines (body limits; recall limits).

## 7. Legacy SDK 0.1.x recall() gets 405
- Reproduced: yes. GET /v1/namespaces/r/_debug/recall?num=2&top_k=2 -> 405 {"detail":"Method Not Allowed"} on HEAD.
- Changes (api.py): `@app.get(V1 + "/_debug/recall")` `evaluate_recall_legacy` converts num/top_k query parameters to
  int (400 for non-integers), runs `recall.validate`, and shares the new `run_recall()` helper (admission + read
  transaction) with the POST route. access.py already treats GET as a read, so read keys can use it.
- Test added: test_legacy_sdk_recall_uses_get_with_query_parameters.
- Unsure: not re-run against the real turbopuffer==0.1.39 SDK (no network venv here); shape follows the reviewer's
  reading of the SDK (GET with query params, no body). FastAPI 404/405 bodies still use {"detail"} (separate gap).

## 8. Observability: storage errors not logged (partial)
- Reproduced: yes. A write whose Store.submit raises "database is locked" returned 503 with no log line on HEAD.
- Changes (api.py): `log_storage_error()` called from the sqlite3.OperationalError handler: logs at ERROR on logger
  "reef" with method, route template (e.g. `/v2/namespaces/{name}`), `namespace=<name>`, exception class and message.
  Never logs bodies, headers or keys. Startup recovery and health-probe failures are also logged (findings 1 and 5).
- Test added: test_storage_errors_are_logged_with_route_and_namespace (also asserts neither the key nor body text is logged).
- Not done: access-log timestamps/durations, abandoned-request logging, /metrics, catch-all JSON 500 handler.

## Final run
- `ruff check .` -> All checks passed; `ruff format .` -> 105 files unchanged.
- `python -m pytest -q` (whole suite) -> 863 passed, 12 subtests passed in 51.5 s.
  (One earlier full run showed many transient failures while another agent was mid-edit on index.py/store.py and a
  test_benchmarks failure caused by my first /healthz body change; both resolved, see finding 1.)
- `python -m scripts.check_refinement` -> 7203 / 2187 / 1248 agree.
- tests/test_request_limits.py: 14 tests, ~3 s.

## Files touched
- Owned: reef/api.py, reef/admission.py, reef/operations.py, reef/recall.py, reef/legacy.py.
- Not owned, minimal: reef/store.py (Store.query_limit, Store.admit_query as composed contextmanager with weight=,
  Store._pinned) and README.md (four setting lines).
- Existing tests adjusted (each recorded above): tests/test_admission.py (+1 setenv), tests/test_contract.py
  (invalid async recall now immediate 400), tests/test_limits.py (+1 setenv).
- New: tests/test_request_limits.py.

## Open points for the reviewer
- HealthProbe's single-thread executor is per app and never shut down (thread created lazily on first /healthz).
- Admission deadline is shared across pin lookup, namespace gate and global execute wait; total can slightly exceed 0.8 s.
- Recall ground truth still decodes the whole namespace (kept for independence from the index; see finding 4).
- Startup recovery still runs synchronously before the port opens (finding 5 only removes the crash).
- Write routes keep the 512 MB decoded limit with no container cap.
