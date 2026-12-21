# REVIEW-2 index maintenance findings: work report

Owner files: reef/reef/index.py, store.py, backup.py, text_index.py, attributes.py.
Test file: reef/tests/test_index_maintenance.py. Baseline before any change: 832 passed, 12 subtests.

## 1. Training never publishes while another writer changes the namespace's row count (HIGH)

- Reproduced: yes. New test `test_training_publishes_while_another_writer_changes_the_row_count`
  patches `index._kmeans` so every k-means run is overlapped by a one-row insert from a second
  `Store` on the same file. Before the fix: 3 k-means runs, `centroids` empty (assert [] == [40]).
- Change (reef/reef/index.py): new helper `_publication_key(state)` = (identity, metric, column
  tuple, newest generation). `_train` now samples once and publishes when the publication key is
  unchanged and training is still due (`_training_state` not None), storing the sampled count as
  `trained`. The row count and unrelated schema parts are no longer compared; the 3-attempt retry
  loop is gone. Rows written meanwhile stay in the previous newest generation and migrate as usual
  (gen 0 is drained right after by `maintain`). The stale-index rule is unchanged: `valid()` and
  the identity (randomised on rebuild/clone) are still checked inside the publishing write txn.
- Existing test changed: tests/test_index.py
  `test_stalled_training_allows_other_writes_and_refreshes_sample` asserted the old retry
  behaviour (`sizes == [40, 41]`, `trained == 41`). Changed to `sizes == [40]`, `trained == 40`;
  its other assertions (other writes proceed during training, gen 0 drained, verify == []) kept.
  The test name still says "refreshes_sample", which is no longer what happens.
- Tests: test_index_maintenance.py, test_index.py, test_oracle.py, test_crash.py: 194 passed.

## 2. Generation-0 drain starves other writers / failed drain is not resumed (MEDIUM + LOW)

- Reproduced: yes for both.
  - Resume: `test_interrupted_generation_zero_drain_resumes_on_the_next_write` injects an
    `OperationalError` on the 2nd drain chunk (100 rows, chunk 16). Before the fix the next write
    left 68 rows in generation 0 (`assert 68 == 0`).
  - Starvation: `test_generation_zero_drain_yields_the_write_lock_between_chunks` failed before the
    fix (no pause hook existed). Scratch measurement (60k x 32 dims, unrelated single-row writer
    every 20 ms, 4-core machine): pause=0 -> 44 writes, max 1043 ms; pause=20 ms -> 54 writes,
    max 743 ms, drain 2.1 s -> 2.7 s. Smaller effect than the reviewer's 300k case; not re-run at
    that size.
- Change (reef/reef/index.py):
  - `_env_int(name, default, minimum)` helper: malformed values raise ValueError at import.
  - `settings.drain_pause` from `REEF_INDEX_DRAIN_PAUSE_MS` (default 20; 0 disables).
  - `_pause_between_chunks(held)`: after each drain chunk commits, sleep min(drain_pause, time
    the chunk held the lock) with no transaction open. Bounding by hold time keeps tiny test
    chunks fast (index suites stayed ~30 s; an unconditional 20 ms pause made them 94 s).
  - `_has_generation_zero(db, name, col)` helper used by `_drain_initial` and `update`.
  - `update()`: when centroids exist and a generation-0 row remains after the per-write migrate,
    add the namespace to `db.index_work`, so the next write resumes the whole drain.
    Startup already resumed it (`backfill` queues every valid namespace);
    `test_startup_backfill_resumes_an_interrupted_drain` guards that (it passed before too).
- Docs: one line for REEF_INDEX_DRAIN_PAUSE_MS in README "Index operation" (see end).
- Not done: moving maintenance off the request thread (separate finding, not assigned).

## 3. WAL is never explicitly checkpointed (MEDIUM)

- Reproduced: yes. Scratch script (3 threads opening overlapping 30 ms read transactions, one
  writer of 200 x 500-byte rows per txn through `Store`): WAL reached 544 MB in 10 s
  (923 writes). After the fix: peak 67.1 MB (limit 64 MiB), 829 writes in 10 s (~10% fewer,
  noisy machine). With REEF_WAL_CHECKPOINT_BYTES=0 (disabled) it again grew to 270 MB in 5 s.
- Change (reef/reef/store.py):
  - Constants `BUSY_TIMEOUT_SECONDS = 15` (now also used by `Store.__init__`, which used
    sqlite's 5 s default), `WAL_CHECKPOINT_WAIT_SECONDS = 0.1`, `WAL_CHECKPOINT_RETRY_SECONDS = 1.0`.
  - `Store.wal_limit` from `REEF_WAL_CHECKPOINT_BYTES` (default 64 MiB, 0 disables), parsed with
    `index.env_int` (renamed from the private helper added in section 2).
  - Write connections set `PRAGMA journal_size_limit=<limit>`.
  - New `Store.checkpoint_wal()`, called after every committed write transaction (before index
    maintenance): if the -wal file exceeds the limit and no retry pause is active, one thread
    (non-blocking Lock) runs `PRAGMA wal_checkpoint(TRUNCATE)` on its own connection with a
    0.1 s busy timeout. If readers keep it busy it logs at INFO and waits 1 s before retrying;
    sqlite errors are logged with a traceback and never raised.
- Trade-off / unsure: TRUNCATE holds off new writers for up to 0.1 s while it waits for readers,
  and runs on the request thread of the write that crossed the limit (adds up to ~0.1 s to it).
  With the 64 MiB default that happens about once per 64 MiB written. I chose this over a pure
  PASSIVE checkpoint because PASSIVE cannot restart the WAL while overlapping readers exist
  (which is exactly the failing scenario). Long readers (> 0.1 s, continuously overlapping)
  can still defeat it; the WAL then grows until a 0.1 s gap occurs.
- Test: `test_wal_stays_bounded_under_overlapping_readers` (80 writes, 3 reader threads; limit
  256 KiB): disabled -> ~12 MB peak (asserted > 8x limit), enabled -> < 4x limit. Before the fix
  the env var did nothing, so the second assertion failed. ~2 s runtime.

## 4. Long default-filterable strings are stored three times (MEDIUM, verified)

- Reproduced: yes. 500 docs with a 3.8 KB `chunk` and no schema: attrs held values up to 3,805
  bytes, 1.9 MB of posting values (stored again in attrs_keys). New tests failed before the fix.
- Change:
  - reef/reef/attributes.py: `MAX_POSTING_BYTES` from `REEF_ATTRIBUTE_POSTING_MAX_BYTES`
    (default 256, minimum 1; parsed by `_posting_limit()`), and `postable(encoded)` comparing the
    UTF-8 length of the JSON-encoded value. Applied identically on the write side (`entries`,
    which `insert` and `index.verify` both use) and the lookup side: `_Planner.keys` returns None
    for a leaf with any over-limit operand (And ignores it, Or falls back, superset preserved) and
    `scalar_equality_keys` returns None (mandatory: text_index treats that stream as exact).
  - reef/reef/index.py: `FORMAT = 4` (startup backfill rebuilds every unencrypted namespace's
    index once: vectors, IVF and text postings too; worth a release note), and the limit is part
    of `signature()` so changing the env var also invalidates and rebuilds the index.
- Tests: `test_long_strings_get_no_postings_and_filters_on_them_still_match_the_scan` (values
  with encoded length limit-2 .. limit+2 and 4000 bytes, with a 2-byte UTF-8 character; Eq, In,
  Contains, ContainsAny, array Eq, And, Or; each with ["id","asc"] and BM25 ranking; indexed ==
  exhaustive and non-empty; verify == []; planner None/not None at the boundary;
  scalar_equality_keys None over the limit) and
  `test_attribute_posting_limit_is_part_of_the_index_signature`.
- Behaviour note: an equality filter on a value over 256 bytes now scans (correct results,
  slower). README line added suggesting `filterable:false` for large text is still worth adding
  to docs; I added the env var line only.

## 5. In/ContainsAny list length is compared to the cap before de-duplication (LOW, verified)

- Reproduced: yes. `test_in_list_cap_counts_distinct_operands` (cap 30): `["id","In",[5]*50]`
  was not planned before the fix (verified by temporarily restoring the old check: test failed).
- Change (reef/reef/attributes.py `_Planner.keys`): the `None in values` check stays before
  encoding; the cap is now compared to `len(encoded)` (distinct encoded operands).
- Not done: the verifier's optional companion (set-based In membership in filters._prepare and a
  larger allowance for `id`); filters.py is not mine.

## 6. Index CLI `check` migrates the database it inspects / needs the write lock (LOW + LOW)

- Reproduced: yes. On a minimal older-style file (only a `namespaces` table), constructing
  `Store(path)` as the old `check` did created 33 schema objects and then crashed with
  `OperationalError: no such column: updated`. Write-lock dependence by reading
  (`index.install` runs `BEGIN IMMEDIATE`); not timed before the fix.
- Change:
  - reef/reef/store.py: `Store(path, read_only=True)` raises FileNotFoundError for a missing
    file and skips mkdir, DDL, `index.install` and migrations. New `Store._connect(write)` opens
    `file:...?mode=ro` for read-only stores and refuses write transactions. Writable stores also
    now use the 15 s busy timeout in `__init__` (was sqlite's 5 s default).
    Note: SQLite still creates `-wal`/`-shm` side files next to a WAL database when opened
    read-only, if they are missing; the main database file is not modified.
  - reef/reef/index.py: `main` dispatches `check` to new `_check(store, namespace)` on a read-only
    store and reports `sqlite3.DatabaseError` (corrupt / not a database) as
    "<path>: cannot be checked: ..." with exit 1. `_outdated_tables(db)` reports missing index
    tables/columns ("index tables predate this version ... start the server once or run
    rebuild"), exit 1, without touching the file. `_selected_namespaces` shared by check and
    rebuild. A missing path is still a usage error (exit 2) and is not created. `rebuild`
    behaviour unchanged (one write transaction per namespace, blocks other writers meanwhile).
- Tests: `test_index_check_is_read_only_and_reports_an_outdated_database` (schema and file bytes
  identical after check), `test_index_check_runs_while_a_writer_holds_the_lock` (returns 0 in
  < 5 s while another connection holds BEGIN IMMEDIATE), `test_index_check_rejects_missing_and_corrupt_files`,
  `test_index_rebuild_cli_still_rebuilds` (there was no CLI test before).

## 7. An interrupted backup leaves a full-size snapshot directory in the data volume (MEDIUM)

- Reproduced: yes. HEAD's backup.py run as `python old_backup.py | sleep 3` on a 300 KB
  database, SIGTERM after 1.5 s: `tmp3qyrnnrg/snapshot.sqlite3` remained beside the database.
- Change (reef/reef/backup.py, rewritten, same default behaviour of streaming to stdout):
  - Staging directories are named `.reef-backup-<pid>-<random>` (`STAGING_PREFIX`).
  - `remove_stale_staging(directory)` runs at the start of every backup and deletes staging
    directories whose owning pid no longer exists (`_process_alive` via `os.kill(pid, 0)`);
    a concurrent live backup's directory is kept.
  - `main()` installs a SIGTERM handler raising `SystemExit(143)` (`TERMINATED_EXIT_CODE`) so the
    TemporaryDirectory context manager cleans up. Broken pipes already raised and cleaned up.
  - New `--output PATH` (`backup_to_file`): writes `PATH.partial` next to the destination,
    integrity-checks, fsyncs, then `os.replace`s; a failure removes the partial file, so a failed
    run never leaves a plausible-looking backup and nothing is staged on the data volume.
  - A missing REEF_DB file is now an argparse usage error (exit 2) instead of a sqlite traceback.
- Tests: `test_backup_removes_stale_staging_but_not_live_ones`,
  `test_sigterm_during_backup_removes_the_staging_directory` (subprocess; stdout pipe never read
  so the copy blocks with the snapshot staged; exit 143 and no staging dir left),
  `test_backup_to_output_file_is_atomic` (success and corrupt-source failure). The existing
  tests/test_api.py backup test still passes.
- Unsure / not done: staging directories left by older versions (`tmpXXXX/snapshot.sqlite3`) are
  not cleaned automatically, since their owner cannot be identified; operators should delete
  them once. No `VACUUM INTO` compaction. README backup section now mentions `--output`.

## 8. Running more than one process on a database is not prevented (LOW)

- Reproduced: by reading only (`create_app` took no lock); did not run `uvicorn --workers 2`
  (fixed ports are off-limits). The new test fails before the change (no `exclusive` option).
- Change:
  - reef/reef/store.py: `claim_database(owner, path)` takes a non-blocking `fcntl.flock` on
    `<db>.lock` before any DDL/migration and raises `DatabaseInUse` ("Another Reef process is
    using <path>; run one server process per database"). Stores in one process share the claim
    (reference count in `_claimed`); `weakref.finalize` releases it and closes the file when the
    last owning store is collected. `Store(..., exclusive=True)` opts in.
  - reef/reef/api.py (not my file; one-line edit): `create_app` now constructs
    `Store(..., exclusive=True)`. CLI tools (`reef.index`, `reef.backup`, plain `Store(path)`)
    do not take the lock, so `check`/`rebuild`/backup still work beside a running server.
- Tests: `test_second_server_process_on_a_database_fails_with_a_clear_error` (subprocess holds
  the claim; a second exclusive store raises; plain and read-only stores still open; claim
  reusable after the holder exits) and
  `test_process_lock_is_released_when_the_last_server_store_is_collected`.
- Unsure: flock is advisory and only works on filesystems with lock support (NFS may not); the
  `.lock` file is left in the data directory (harmless, by design). With `--workers 2` the second
  worker now fails at startup with that message instead of silently doubling per-process state.

## Docs

README.md edits (shared file, three small Edits): "Index operation" now says `check` is
read-only and `rebuild` holds the write lock per namespace, and has one line each for
REEF_INDEX_DRAIN_PAUSE_MS, REEF_ATTRIBUTE_POSTING_MAX_BYTES (with the filterable:false advice)
and REEF_WAL_CHECKPOINT_BYTES. "Backup and recovery" mentions `--output` and `.reef-backup-*`
cleanup. "Operational limits" mentions the `<database>.lock` startup check.

## Final verification

- `ruff check .`: all checks passed. `ruff format --check .`: 105 files already formatted
  (no reformatting needed, so I did not run a writing `ruff format` over other agents' files).
- Whole suite: 863 passed, 12 subtests passed (48.9 s). An earlier whole-suite run had 1 failure,
  `tests/test_benchmarks.py::test_harness_smoke` ("Server never became healthy"), while the machine
  was loaded; it passed alone (3 passed) and in the rerun. Treat it as timing flakiness, but it
  starts a real server process, so the reviewer may want to confirm it is unrelated to the new
  `.lock` claim (each harness run uses its own work directory).
- `REEF_TEST_SEEDS=0..7 REEF_TEST_STEPS=256 tests/test_simulation.py`: 8 passed.
- `tests/test_index.py tests/test_oracle.py tests/test_crash.py`: 193 passed.
- New file tests/test_index_maintenance.py: 17 tests.
- Other agents were editing store.py, api.py and README.md at the same time; I used exact-match
  edits there. Nothing committed; git state untouched.
