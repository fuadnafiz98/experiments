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

## Item 3: disk space (done, with limits stated below)

Reproduced (scratch scripts `pages_repro.py`, `full_repro.py`):
- `PRAGMA max_page_count=600` on every Store connection (SQLITE_FULL, "database or disk is
  full"): the write got 503 "Storage unavailable", `/healthz` said `x-reef-writable: true`,
  `DELETE /v2/namespaces/n0` returned 200 (deleting needs no new pages), a following write
  succeeded, and the file kept every page: page_count 594 with 156 free pages, auto_vacuum 0.
- `RLIMIT_FSIZE=4,000,000` in a subprocess (a file-size cap, closest to a full volume without
  root): SQLite reports `disk I/O error` (EFBIG maps to SQLITE_IOERR_WRITE, not SQLITE_FULL), the
  write and the namespace DELETE both got 503 because the WAL itself had reached the cap. A real
  ENOSPC maps to SQLITE_FULL in SQLite's unix VFS (short write or ENOSPC), which the review
  observed on a 40 MB tmpfs; I could not mount one here.

Changed:
- `reef/store.py`: `AUTO_VACUUM_INCREMENTAL`; `Store.__init__` sets `PRAGMA auto_vacuum=2` only
  when the file has no tables yet (existing databases keep their mode); `is_full(exc)` checks
  `exc.sqlite_errorcode == SQLITE_FULL`; `Store.full` is set by the API on SQLITE_FULL and cleared
  after any committed write.
- `reef/api.py`: the OperationalError handler answers SQLITE_FULL with HTTP 507 and a message
  naming the remedies, logs `database or disk is full on METHOD /route: database PATH, N bytes free
  on its volume`, and counts `reef_storage_full_total`. Other storage errors keep 503.
  `/healthz`: `x-reef-writable` is false while `store.full` is set; new header
  `x-reef-disk-free-bytes` (computed on the probe thread, cached with the probe). Namespace DELETE
  (v1 and v2) and `DELETE /v1/namespaces/{name}/index` schedule `maintenance.reclaim` as a
  background task (after the response, outside the write transaction).
- `reef/maintenance.py`: `reclaim(path)` runs `PRAGMA incremental_vacuum(REEF_RECLAIM_PAGES)`
  (default 2048 pages) steps until the freelist is empty, each its own short write transaction
  with a 1 s lock timeout and a 10 ms pause between steps; does nothing on non-incremental files;
  one reclaim at a time per process; errors are logged and stop it. `python -m reef.maintenance
  stats [--db]` prints database/WAL/freelist/free-disk bytes, the auto_vacuum mode and per-namespace
  document counts (read-only connection, safe beside the server). `python -m reef.maintenance
  vacuum [--db]` takes the server's `<db>.lock` (refuses with exit 1 if a server holds it),
  checks free disk against live data + WAL, checkpoints, sets auto_vacuum=INCREMENTAL, `VACUUM
  INTO <db>.vacuum` beside the database (not the 128 MB container /tmp), integrity-checks the copy,
  keeps the file mode, fsyncs, removes the old -wal/-shm and renames the copy over the original.
  This also converts older databases to incremental mode. Measured: 4,517,888 -> 151,552 bytes
  after deleting a 3,000 x 1 KB namespace; data intact.

Tests: page-limited database: a write gets 507 with "full" in the message, the log line has the
path and free bytes, `/healthz` reports `x-reef-writable: false` and a positive
`x-reef-disk-free-bytes`, `reef_storage_full_total` is exported, DELETE of a namespace succeeds,
the freelist is then 0 and page_count is lower, and a later write succeeds and `/healthz` is
writable again; dropping an index returns its pages; new databases are auto_vacuum=2 and a
pre-existing table-holding database stays 0; vacuum refuses while a subprocess holds `<db>.lock`,
then compacts an old database to under a quarter of its size, `stats` shows incremental mode,
zero free pages and the kept namespace's count, and the documents read back.

What works and what does not (honest):
- At a page limit (SQLITE_FULL inside SQLite), namespace DELETE works and now frees file space.
- On a truly full volume the WAL cannot grow; DELETE needs WAL frames, so it may still fail
  with 507 until some disk space is freed. Deleting does not need new database pages, so a few
  MB of headroom is enough. The RLIMIT_FSIZE case (WAL at the cap) shows this: DELETE got 503.
- Incremental reclaim only shrinks databases created by this version or vacuumed once; older
  databases need one offline `python -m reef.maintenance vacuum`.
- `x-reef-writable: false` is driven by an observed SQLITE_FULL; a disk that fills while no write
  is attempted is visible only through `x-reef-disk-free-bytes` and the `reef_disk_free_bytes`
  gauge. Backup still needs a full copy's worth of free space.
- RLIMIT_FSIZE / EFBIG ("disk I/O error") stays 503: I did not map SQLITE_IOERR to 507 because it
  also covers real I/O faults.

## Item 4: graceful shutdown (done)

Measured with a real server subprocess (uvicorn 0.52.1, free port, `uvicorn.run(factory=True)`):
on SIGTERM uvicorn stops accepting, logs "Waiting for connections to close", lets the in-flight
request (including its BackgroundTasks, e.g. reclaim or an async copy's `operations.run`) finish,
then runs the lifespan shutdown. Before this change the lifespan only shut the reader pools; the
startup thread did not exist (work was synchronous) and there was no final checkpoint.

Changed:
- `reef/api.py` lifespan exit order: reader pools (`Readers.lifespan`), then
  `startup.stop(5 s)` (Event + join), then `store.final_checkpoint()`, both via
  `asyncio.to_thread` so the loop is not blocked.
- `reef/store.py`: `Store.final_checkpoint()` runs `PRAGMA wal_checkpoint(TRUNCATE)` on its own
  connection with a 2 s busy timeout (`FINAL_CHECKPOINT_TIMEOUT_SECONDS`), logs frames copied, or
  a warning when another connection blocked it or it failed; never raises.

Test `test_sigterm_finishes_in_flight_writes_and_checkpoints_the_wal`: a server subprocess whose
`Store.write` for namespace `slow` touches a marker file and holds the write lock 0.2 s; the test
waits for the marker, sends SIGTERM, and checks that the in-flight write returns 200, the log has
"Application shutdown complete" and "final WAL checkpoint", the `-wal` file is absent or at most
64 KiB, and after reopening both namespaces have all 500 documents.

Deviation from the brief (exit code 0): uvicorn 0.29+ re-raises the captured SIGTERM after a
complete graceful shutdown (`uvicorn/server.py` `capture_signals`), so the process ends by
SIGTERM (returncode -15, shell 143) even though shutdown finished cleanly. Docker and systemd
treat that as a normal stop. The test accepts 0 or -SIGTERM and asserts the shutdown log lines
instead. Making the exit code literally 0 needs a custom entry point around uvicorn (not in my
files).

Doubts: SQLite already checkpoints and deletes the WAL when the last connection closes, so the
final checkpoint usually copies 0 frames; it matters when a connection was left open (e.g. a
stuck reader) and then reports that it was blocked. uvicorn waits for in-flight requests without
limit by default; a write stuck behind the 15 s busy timeout delays exit accordingly. Compose's
`stop_grace_period` (item 5) bounds that from outside; a killed write rolls back atomically.

## Item 5: Dockerfile and compose (done, statically; no Docker daemon)

`docker info`: the CLI (29.9.3, compose v5.7.1) is installed but there is no daemon
(`/var/run/docker.sock` missing), so no image was built or run.

Changed:
- `Dockerfile`: `COPY reef/ reef/` without `--chown`, so the code is root-owned and the service
  user 10001 can write only `/data` (created and chowned in the RUN step, a volume in compose) and
  `/tmp` (compose tmpfs; the root fs is `read_only: true` in compose). CMD adds `--no-access-log`
  (Reef's `reef.access` line replaces uvicorn's, with timestamp and duration) and
  `--timeout-graceful-shutdown 20`.
- `compose.yaml`: `REEF_RECLAIM_PAGES:` in the environment list; `stop_grace_period: 30s` (above
  the 20 s uvicorn grace, so the final checkpoint runs before SIGKILL); json-file log rotation
  `max-size: 10m`, `max-file: "3"` (review: healthcheck lines grow logs without rotation).
- `README.md` settings table: one row for `REEF_RECLAIM_PAGES` (validated at startup:
  `create_app` calls `maintenance.reclaim_pages()`).

Validation:
- `python3 -c yaml.safe_load` on compose.yaml, compose.access.yaml, compose.keys.yaml: all parse
  with service `search`. `docker compose -f compose.yaml -f compose.access.yaml -f
  compose.keys.yaml config -q` (works without a daemon): ok.
- Ran the exact CMD arguments locally on a free port (`python -m uvicorn reef.api:create_app
  --factory --host 127.0.0.1 --port $PORT --limit-concurrency 64 --no-access-log
  --timeout-graceful-shutdown 20`, script `cmdcheck.sh` in scratch): `/healthz` 200 with
  `x-reef-writable: true`, `x-reef-startup: done`, `x-reef-disk-free-bytes`; the HEALTHCHECK
  python one-liner succeeded; `/metrics` 401 without a key, 45 `reef_` samples with the admin
  key; SIGTERM: "Application shutdown complete", final checkpoint logged, exit status 143 (uvicorn
  re-raises SIGTERM, see item 4).
- Container user: by reading the Dockerfile, only `/data` is chowned to 10001; everything else
  in the image is root-owned; compose adds `read_only: true`, a `/tmp` tmpfs, `cap_drop: ALL`
  and `no-new-privileges`. `maintenance vacuum` writes its copy beside the database (in `/data`),
  not in the 128 MB `/tmp`. Test `test_container_files_match_the_server` pins these lines.

Tests: `test_malformed_reclaim_pages_fails_at_startup`, `test_container_files_match_the_server`.

Doubts: not built under Docker; the `HEALTHCHECK` start period (5 s) is now enough because
startup work no longer blocks the port. `python -m reef.maintenance vacuum` must be run with the
container stopped (e.g. `docker compose run --rm search python -m reef.maintenance vacuum` after
`docker compose stop search`); not added to README prose because README is not my file beyond
the settings row.

## Final verification

- `ruff check .`: all checks passed. `ruff format .`: 120 files left unchanged.
- `python -m pytest -q` (whole suite, including the other agent's work in progress):
  936 passed, 12 subtests passed in 68 s. Baseline at start was 895 passed.
- `REEF_TEST_SEEDS=0,1,2,3,4,5,6,7 REEF_TEST_STEPS=256 python -m pytest -q tests/test_simulation.py`:
  8 passed.
- tests/test_operability.py: 17 tests.

Files touched outside my list (minimal, recorded above): `reef/access.py` (/metrics grant, 5
lines), `README.md` (one settings row), `tests/test_index.py` and `tests/test_request_limits.py`
(start-and-wait for background startup, 2-3 lines each). Not committed, per instructions.
