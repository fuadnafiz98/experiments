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

