# r2-ops: operability fixes (startup, metrics, disk, shutdown, container)

Agent report, written incrementally. Tests: `reef/tests/test_operability.py`.
Baseline: HEAD 484a94d, branch reef-self-hosted.

## Item 1: open the port before long startup work (done)

Measured: a database with 4 namespaces x 25,000 docs (32-d vectors) whose `index_meta.version`
was set back by one: `create_app` took 2.21 s before returning (all of it backfill), i.e. before
uvicorn could bind. Scratch script: `startup_repro.py` (scratchpad, not committed).

Changed:
- `reef/maintenance.py` (new): `Startup` runs `operations.recover` then `index.backfill` on one
  daemon thread `reef-startup`; `state` (running|done), `wait(timeout)`, `stop(timeout)` (sets an
  Event, joins). Failures are logged with `logger.exception`, never raised.
- `reef/api.py`: `create_app` no longer calls recover/backfill. A composed lifespan starts
  `Startup` and on exit stops it (`STARTUP_STOP_TIMEOUT_SECONDS = 5`) after the reader-pool
  lifespan. `app.state.startup` exposes it. `/healthz` adds `x-reef-startup: running|done`.
  `index_status()` makes metadata report `{"status": "updating", "unindexed_bytes": <logical
  bytes>}` when the index is enabled, the namespace is unencrypted and `index.valid` is false
  (the shape the SDK models, per the verifier note in REVIEW-2); otherwise `up-to-date`.
- `reef/index.py` (backfill only): `backfill(store, stop=None)` checks `stop` between
  namespaces, one write transaction (commit) per namespace as before; `_backfill_one` logs
  "index backfill i of n: rebuilding namespace X" and "... done in S s" for every rebuilt
  namespace, plus a summary line. Namespaces whose index is already valid only queue
  maintenance and are logged at no level (3,000 small namespaces would otherwise print 3,000
  lines on every start). Counts `reef_index_rebuilds_total`.
- `reef/operations.py`: `recover(store, stop=None)` logs the pending count and checks `stop`
  between operations; unstarted operations stay pending.

Choice for tests: production and tests take the same path (lifespan starts the thread). Tests
that relied on create_app finishing the work call `app.state.startup.start()` and
`assert app.state.startup.wait(30)`. Two existing tests needed that (only that line changed):
`tests/test_index.py::test_disabled_index_is_dropped_and_backfilled` and
`tests/test_request_limits.py::test_failing_pending_operation_does_not_stop_startup`.

Tests (tests/test_operability.py): healthz answers with `x-reef-startup: running` while the
backfill is blocked, metadata says `updating`, a tag filter on a database with an older index
format examines all 200 docs (scan fallback) and returns the same rows as the indexed query after
the backfill (which examines fewer); backfill logs progress and stops after the first of three
namespaces; recovery with a set stop event leaves all operations pending; leaving the app
lifespan stops a backfill that has not started a namespace; metadata stays `up-to-date` with
`REEF_INDEX=0`. All fail before (no header, no `stop` parameter, synchronous work).

Doubts: a single huge namespace still rebuilds in one write transaction (the review's "commit in
batches" idea is not done; it would change the index lifecycle). While it rebuilds, writers wait
on the SQLite lock (15 s busy timeout) exactly as before, but now the port is open so clients see
503s instead of a closed port. Pending recalls queued by read keys are still re-run (now in the
background, under query admission), not marked interrupted.

## Item 2: metrics and access logging (done)

Measured before: `GET /metrics` returned 401/403 path errors (no route); the only access line was
uvicorn's, without timestamp or duration; Reef's own INFO logs (`reef.*`) had no handler under
uvicorn, so only WARNING+ reached stderr via logging's last-resort handler.

Changed:
- `reef/metrics.py` (new): `Registry` (thread-safe counters and fixed-bucket histograms,
  `render(gauges)` in Prometheus text 0.0.4), process-wide `REGISTRY` and `inc()`.
  `AccessMiddleware` (pure ASGI, outermost): counts `reef_http_requests_total{route,method,
  status=2xx|4xx|5xx|disconnected}`, observes `reef_http_request_duration_seconds{route}`
  (buckets 5 ms .. 30 s), and logs one line per request on logger `reef.access`:
  `METHOD /route/template/with/namespace STATUS 12.3ms BYTES`. Labels use the route template
  only (namespace names never become label values); the log line fills in only `{name}`; no
  query string, body, header or key is logged; unmatched paths log as `<unmatched>` (this
  includes 401/403 answered by the auth middleware before routing). A client disconnect is
  detected by a watcher that waits for `http.disconnect` once the request body has been read
  and is logged as status `disconnected` with size `-`.
- `reef/api.py`: `GET /metrics` with gauges computed at scrape: `reef_queries_executing`,
  `reef_queries_waiting` (from `store.query_limit.stats()`), `reef_startup_running`,
  `reef_database_bytes`, `reef_wal_bytes`, `reef_freelist_bytes`, `reef_disk_free_bytes`
  (`maintenance.storage_stats`, read-only connection). Counters `reef_queries_rejected_total`
  (QueryBusy handler, 429) and `reef_queries_timed_out_total` (QueryTimeout handler, 503).
  `configure_logging()` gives the `reef` logger a timestamped stderr handler at INFO when neither
  root nor `reef` has handlers (so a `--log-config` or pytest wins).
- `reef/store.py`: one line each: `reef_queries_admitted_total` when an executing slot is taken
  in `admit_query`, `reef_index_maintenance_runs_total` per post-commit `index.maintain` call.
  `reef/index.py` backfill counts `reef_index_rebuilds_total`. Rebuilds triggered by a write
  (`index.update` -> `rebuild`) and k-means runs inside ivf.py are not counted (not my files).
- `reef/access.py` (minimal edit outside my list, recorded): `/metrics` is allowed for a grant
  with prefix "" and `metrics` or `read` (admin passes the existing admin shortcut), and
  `metrics` is accepted as a permission name in the access file (4 + 1 lines).

Tests: metrics text after one write and one query (request counter with template label,
histogram +Inf bucket and count, admitted 1, rejected 0, executing 0, startup 0, storage gauges
present, namespace not in labels); a 429 increments `reef_queries_rejected_total`; /metrics auth
matrix (admin, metrics, global read 200; scoped read, write 403; wrong key 401; a metrics key gets
403 on namespace routes); access log lines for a write, a list with a query string and an unknown
path contain route, status, duration and size but not the document value, query string, path
data or key; a pure-ASGI disconnect test logs `disconnected ... -`. Real uvicorn run checked the
log format and /metrics output by hand.

Doubts: counters are process-wide (tests swap `metrics.REGISTRY`). Query timeouts inside async
recalls and pinned reader pools are counted only when they reach the HTTP handler. The
disconnect watcher only starts after the body is read, which covers the slow-query case the
review measured (aborted scans).

