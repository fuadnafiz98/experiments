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
