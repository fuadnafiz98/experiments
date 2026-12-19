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
    `BEGIN IMMEDIATE; ROLLBACK` with 0.2 s busy timeout. Response is `{"status":"ok","writable":bool}`; 503 JSON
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
