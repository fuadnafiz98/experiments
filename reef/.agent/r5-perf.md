# r5-perf: independent reproduction of PERF.md read-latency comparison

BASE 80231e2 (exported via git archive to scratch), CANDIDATE c3fd98b (/home/user/wt/perf/reef). Both checkouts read-only.
Scratch: /tmp/claude-0/s/917863154995/scratchpad/r5-perf

## Item 6: environment (recorded first)
- nproc 4; CPU "Intel(R) Xeon(R) Processor @ 2.30GHz" (firecracker VM); memory 16087 MiB, no swap.
- Python 3.12.3 (venv /home/user/experiments/reef/.venv); numpy 2.3.5; sqlite3 library 3.45.1; FastAPI 0.141.1; Uvicorn 0.52.1; httpx 0.28.1.
- PERF.md used CPython 3.12.14 and SQLite 3.53.1 -> this machine differs (3.12.3 / 3.45.1).
- k6: /home/user/tools/k6/k6 present, `k6 version` = v1.3.0 (commit 5870e99ae8, go1.25.1). The given sha256 is for the release tarball; the tarball is not on disk, so I could not verify it against that hash (binary sha256 ff13de59...b3b2).
- requirements-dev.txt identical in BASE and CANDIDATE; nothing installed.
- Note: /home/user/tools/checkpoint.sh (git snapshot + push) runs periodically on this machine; it is a possible noise source I did not control.
- Env for all runs: OPENBLAS_NUM_THREADS=1 GOMAXPROCS=2 (as in PERF.md Reproduction).

## Harness notes (from reading benchmarks/read_perf)
- run.py accepts only --runs 1 or 2 (argparse choices). One invocation = fresh seeded DB + fresh uvicorn + lock check of 192 cases + N k6 runs on the same server.
- "errors" in summary = count of k6 iterations whose status/Content-Type/Retry-After/body digest differed from the lock (i.e. response mismatches); expected 4xx probes are not counted as errors. There is no separate HTTP-error counter, so error count == mismatch count.
- compare.py fails an op only if min(candidate p99 of 2 runs) > max(reference p99 of 2 runs).

## Items 1-3: k6 series (in progress)
- Command: /tmp/claude-0/s/917863154995/scratchpad/r5-perf/series.sh -> for i in 1..5, for r in base cand: bench.sh r r-i, i.e. `cd <checkout reef/> && python -m benchmarks.read_perf.run --runs 2 --out <scratch>/out/<r>-<i>` with PATH including k6, OPENBLAS_NUM_THREADS=1, GOMAXPROCS=2. Order B C B C ... (each invocation = 2 k6 runs on one fresh server), so 10 runs per revision.
- run.py restricts --runs to 1 or 2, so >2 runs need multiple invocations; I used --runs 2 so each invocation is exactly the CI unit.
- base-1: lock "192 contract cases passed" on this machine despite Python 3.12.3/SQLite 3.45.1 (PERF.md used 3.12.14/3.53.1). 87 s per invocation. cand-1: 86 s, lock passed.
- base-1 runs: count p99 78.39/111.73, mixed p99 55.16/85.64; cand-1: count p99 33.00/11.26, mixed 18.15/13.26 (full table below once complete).

### Observed during series 1: two BASE invocations failed the k6 thresholds (exit 99)
- base-2 run-1 (started ~16:35:02): at 16:35:14 k6 warned "Insufficient VUs, reached 16 active VUs", then many requests got HTTP 429 instead of 200/400 -> counted as errors (mismatches), run.py raised CalledProcessError. Log: /tmp/claude-0/s/917863154995/scratchpad/r5-perf/out/base-2.log
- base-4 run-0 (16:39:53-16:40:45): same pattern at 16:40:13 (16 VUs saturated, then 429s). Only run-0.json written; invocation stopped (run.py does check_returncode after each run). Log: .../out/base-4.log
- Likely cause (correlation, not proven): a coordinator loop on this machine runs /home/user/tools/checkpoint.sh roughly every 4 min (sleep 240; git add -A + commit-tree + git push). reflog of claude/reef-wip shows commits at 16:30:54 and 16:34:56. base-2's stall at 16:35:14 follows the 16:34:56 snapshot. I cannot stop that loop (not mine). From 16:43 I log git/checkpoint process activity once per second to .../out/mon.log to correlate.
- The 429s are Reef's admission/load shedding once 16 VUs back up; under a stall the harness cannot distinguish noise from a regression, and one bad run makes compare.py raise ValueError (pair() refuses runs with dropped/errors). Candidate invocations 1-4 happened not to straddle a checkpoint. This is a harness robustness issue (CI flakiness), not a Reef correctness defect; not client-visible except as 429 under overload, which is the designed behaviour.

Correction/extra detail on the two failed BASE runs (checked after series 1):
- Failed runs were a latency collapse, not just a blip: base-2 run-1 p99 ~1988 ms (count) / 2155 ms (mixed), 96 mismatches (all HTTP 429 "Namespace query concurrency limit reached"-type admission rejections; reef/admission.py waits 0.8 s then 429), 154 dropped arrivals. base-4 run-0: mixed p99 2117 ms, 146 x 429, 239 dropped. Metadata had 0 errors in both (p99 ~80 ms).
- The checkpoint loop correlation is WEAK: per git reflog / mon.log the snapshots ran ~16:30:54, 16:34:56, (16:38:5x, 16:42:5x no-change), 16:46:59 and each takes ~1 s locally; cand-3 and base-5 straddled snapshots and passed; base-4's stall (16:40:13) is not next to one. Root cause of the stalls is NOT established. What is established: at the PERF.md rate (24/s, 16 VUs) BASE went into collapse in 2 of its first 10 runs on this 4-vCPU VM; CANDIDATE did not in its first 10.
- CI effect: run.py raises after a failing k6 run, so the reference job itself fails; compare.py also raises ValueError for any directory containing such a run (verified: `python -m benchmarks.read_perf.compare out/base-2 out/cand-2` -> ValueError ".../base-2: dropped arrivals or changed responses", exit 1).
- compare.py as CI would run it on the first invocation of each (base-1 vs cand-1): exit 0 (pass). base-3 vs cand-3: exit 0.
