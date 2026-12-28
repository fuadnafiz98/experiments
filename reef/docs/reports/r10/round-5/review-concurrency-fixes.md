# Review of the concurrency fixes (commit e6b11c4)

Independent adversarial review. Findings are open unless a later commit says otherwise.

Review B of the concurrency fixes (a43544c..e6b11c4), finished in about 11 of the 30 minutes. No wrong answer, deadlock or lost build found; four low-severity findings and one design consequence worth a decision. Nothing in the repository was edited except the log `.agent/round-5-review-B.md`. Scripts and logs are in `scratch/round5/reviewB/`. All runs were in-process, one process, corpora of 60 to 6,000 documents.

**Findings**

1. **B5-1, low (quality): two threads calling `Worker.start()` at once start two worker threads, and one can never be stopped.**
   - Evidence: `start_race_default.py` (log `start_race_default.log`), default switch interval: two `reef-worker` threads in 20 of 20 trials; 4 stray threads still alive after `stop()`. With a 1 µs switch interval (`start_race.py`) 40 of 40.
   - Cause: `reef/reef/worker.py:78-91` checks `self._thread is None`, then imports and builds the Sampler before assigning the thread, with no lock. The second caller overwrites `self._stop` (:84), `self._thread` and `self.sampler` (:81), so `stop()` only reaches the last thread.
   - By reading, not run: the stray thread keeps taking jobs from the shared queue after `stop()` set `store.worker = None`.
   - `Startup.start()` (`reef/reef/maintenance.py:91-99`) has the same shape; no double startup thread was seen in 20 trials, but stray worker threads grew from 4 to 10 through it.
   - In the server only the lifespan calls `start()`, so this needs embedding or tests to hit.

2. **B5-2, low (quality): stop during a retrying backfill is not prompt while the write lock is held elsewhere.**
   - Evidence: `backfill.py` case 1. Another connection holds `BEGIN IMMEDIATE`; `Startup.stop(5)` took 5.00 s, logged "startup work still running after 5.0 s; abandoning it", and `reef-startup` was still alive afterwards.
   - Cause: the thread sits in the write wait of `_backfill_one` (`reef/reef/index.py:393`; `BUSY_TIMEOUT_SECONDS = 15`, `reef/reef/store.py:122`), which does not look at `stop`. Only the pause between passes does (`index.py:371`).
   - The wait itself is as before the fix; the retry loop makes it more likely to be hit at shutdown.
   - Restart after releasing the lock worked: state done, 0 left, all three namespaces valid.

3. **B5-3, low (documentation/operability): a namespace that always fails keeps start-up at `running` for good.**
   - Evidence: `backfill.py` case 2, with `_backfill_one` raising for namespace b. Attempts at 0, 1, 3, 7 s (the pause doubles up to 60 s, `index.py:76`, `:364-372`); a and c were indexed.
   - What a client sees: `/healthz` 200 with `x-reef-startup: running` indefinitely, `reef_startup_running 1`, `reef_index_backfill_namespaces_left 1`, queries on b scan. The namespace name appears only in a logged traceback, repeated at most every 60 s without end.
   - `README.md:364` documents the retry and the gauge, but not that there is no give-up, nor where to find which namespace is at fault.
   - After `stop()`, `Startup.wait()` returns True while `state` stays `running` (`reef/reef/maintenance.py:82-84`, `:128-130`).
   - `benchmarks/read_perf/run.py:267` and `shapes.py:367` wait for `done`.

4. **B5-4, low to medium (quality, decision needed): the trial does not oscillate, but each passed trial opens a window of answers under the recall floor.**
   - Evidence: `test_alternate.py` (log `alternate.log`): 1,200 vectors, sample rate 1, contents replaced alternately by tight clusters and uniform vectors, 6 rounds.
   - Each clustered round: one trial of 50 samples, then probing (two `fewer`, 15 of 69 clusters). Each uniform round: one `more`, back to the scan. So one change per replacement, as the docstring says.
   - In each uniform round, 55 to 58 of the first 300 answers had fewer than 9 of the 10 right rows before the loop returned to the scan.
   - That was with every query sampled; at the default rate of 0.001 the same number of samples would take far more queries (not measured).
   - Before the B2 fix the column stayed scanned, so those answers were exact. The cluster count stayed 69 throughout: the replacement caused no retraining.
   - Relevant lines: `reef/reef/ann.py:176-199`, `reef/reef/sampler.py:393`.

5. **B5-5, low (quality, by reading): the trial's "changed" count is per namespace, not per column.**
   - `reef/reef/ann.py:197` compares the growth of `namespace_sizes.rev` with `CHANGED_SHARE` times the column's vector count.
   - `rev` rises for every stored or deleted document of the namespace (`reef/reef/index_meta.py:62-66`), including patches of other attributes; the engineer's own `change()` in `tests/test_recall_trials.py:48-50` patches only `cat`.
   - So attribute-only churn, or a column that few documents have, makes trials due again and again. Each costs up to 50 probing searches on the worker and two write transactions. No answer changes, because the trial fails.

**Checked, no defect**

6. **Many-operands rule, index against scan: no difference.**
   - `many_ops.py`, seeds 7, 1, 2, 3: 4 × 200 generated In / NotIn / ContainsAny / NotContainsAny filters, 1 to 50,000 operands, plain and nested in And / Or / Not, 8 query shapes, 1,500 documents. 0 differences; 58 to 80 of each 200 took the many-operands scan.
   - `malformed.py`: 25 malformed filters, with and without long lists, × 5 shapes: same error either way.
   - `long_time.py`: 1,500 / 1,501 / 50,000 operands × 6 shapes × string and int: same answers. At 50,000 operands the index side took 0.034-0.055 s against 0.017-0.029 s for the scan.

7. **A build that yields to maintenance resumes.** `yield_build.py`: 6,000-document text rebuild on the real worker while MAINTAIN for another namespace was queued every 5 ms. 21 turns of 0.23-0.32 s, 20 yields, ended in 6.4 s (6.0 s alone), `verified` clean, worker idle afterwards.

8. **Namespace deleted while it waits for backfill.** `backfill.py` case 3: state done, 0 left (`index.py:394-395` returns False for a missing namespace).

9. **CONC-5 hand-over.** `handover.py`: a schema change that commits while the worker stops leaves BUILD waiting on the stopped worker; the next write without a worker finishes the set inline, status up-to-date; the next start clears the queue.

10. **Lock order and the busy map, by reading only.**
    - `Worker._changed` is never held while a job runs or a transaction is open (`worker.py:95-110`, `:137-148`).
    - The sampler releases its lock before its write transaction (`sampler.py:383-394`).
    - `vector_cache.alone` removes the busy entry in `finally` only if it took it (`reef/reef/vector_cache.py:189-205`). A refused loader streams in batches (`reef/reef/ann.py:316-318`). The repository's `tests/test_vector_cache_loading.py:45-57` covers a loader that raises; I did not rerun it.

**Not checked**

- `operations.recover` failing while the backfill now runs anyway (`maintenance.py:107-112`; before, a failed recovery skipped the backfill).
- kill -9 during the new paths.
- Anything over HTTP.
- The binary body format that is in the same diff.
- Corpora above 6,000 documents.
- The trial at the real 0.001 sample rate.
- A concurrent abandoned-thread-plus-restart run beyond what the engineer's tests cover.
