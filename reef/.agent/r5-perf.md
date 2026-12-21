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

## Items 2-4: results of 20 invocations (10 BASE, 10 CANDIDATE)
- Series 1 (16:31-16:45): B C B C ... invocations 1-5 (series.sh). Series 2 (16:47-17:01): C B C B ... invocations 6-10 (series2.sh). Each invocation = --runs 2.
- Lock check (192 contract cases) passed in all 20 invocations: no response digest mismatch before load, so no field-level diff needed.
- CANDIDATE: 10/10 invocations exit 0, 20/20 runs with 0 errors, 0 dropped.
- BASE: 4/10 invocations failed (k6 exit 99): base-2 run-1, base-4 run-0, base-9 run-0, base-10 run-1 (the invocation stops after a failing run, so base-4 and base-9 have no run-1). 18 BASE runs executed, 14 clean, 4 failed (failure rate 4/18 runs, 4/10 invocations); each failure is a collapse: mixed p99 1988-2318 ms, 52-146 HTTP 429 (admission timeout) mismatches, 74-239 dropped arrivals. Stalls at 16:35:14, 16:40:13, 16:58:26, 17:01:07; mon.log shows no git/checkpoint activity at 16:58 or 17:01, so the external checkpoint loop is not the explanation. Root cause not established.
- Stats below exclude the 4 failed BASE runs (14 BASE runs = 12 from the 6 complete invocations + run-0 of base-2 and base-10; 20 CANDIDATE runs). Excluding them flatters BASE.

Full per-run table (all runs incl. failed): /tmp/claude-0/s/917863154995/scratchpad/r5-perf/out/analysis.txt (generated by analyze.py); raw k6 summaries out/<rev>-<i>/run-<n>.json.

```
failed runs excluded from stats: ['base-2/r1', 'base-4/r0', 'base-9/r0', 'base-10/r1']
## Per-run results (ms)

| run | op | p50 | p95 | p99 | errors | samples | dropped |
|---|---|---:|---:|---:|---:|---:|---:|
| base-1/r0 | count | 32.66 | 45.23 | 78.39 | 0 | 163 | 0 |
| base-1/r0 | ann | 7.71 | 13.61 | 41.16 | 0 | 162 | 0 |
| base-1/r0 | bm25 | 10.04 | 25.04 | 48.70 | 0 | 162 | 0 |
| base-1/r0 | metadata | 4.89 | 8.19 | 10.79 | 0 | 162 | 0 |
| base-1/r0 | mixed | 9.37 | 37.42 | 55.16 | 0 | 649 | 0 |
| base-1/r1 | count | 33.62 | 59.78 | 111.73 | 0 | 163 | 0 |
| base-1/r1 | ann | 8.15 | 30.11 | 79.90 | 0 | 162 | 0 |
| base-1/r1 | bm25 | 10.51 | 21.85 | 48.91 | 0 | 162 | 0 |
| base-1/r1 | metadata | 5.13 | 7.85 | 10.30 | 0 | 162 | 0 |
| base-1/r1 | mixed | 9.68 | 39.16 | 85.64 | 0 | 649 | 0 |
| base-2/r0 | count | 30.99 | 36.73 | 77.57 | 0 | 162 | 0 |
| base-2/r0 | ann | 7.51 | 11.17 | 39.64 | 0 | 162 | 0 |
| base-2/r0 | bm25 | 9.32 | 13.01 | 42.37 | 0 | 162 | 0 |
| base-2/r0 | metadata | 4.70 | 6.11 | 7.68 | 0 | 162 | 0 |
| base-2/r0 | mixed | 8.56 | 33.83 | 45.97 | 0 | 648 | 0 |
| base-2/r1 | count | 86.87 | 1770.88 | 1987.92 | 40 | 134 | 154 |
| base-2/r1 | ann | 49.85 | 1867.28 | 2108.53 | 27 | 134 | 154 |
| base-2/r1 | bm25 | 22.10 | 2055.37 | 2225.14 | 29 | 134 | 154 |
| base-2/r1 | metadata | 8.88 | 76.85 | 80.38 | 0 | 133 | 154 |
| base-2/r1 | mixed | 34.12 | 1897.36 | 2155.02 | 96 | 535 | 154 |
| base-3/r0 | count | 30.50 | 39.32 | 66.89 | 0 | 162 | 0 |
| base-3/r0 | ann | 7.01 | 9.40 | 28.59 | 0 | 162 | 0 |
| base-3/r0 | bm25 | 9.20 | 35.30 | 40.83 | 0 | 162 | 0 |
| base-3/r0 | metadata | 4.33 | 6.06 | 11.00 | 0 | 162 | 0 |
| base-3/r0 | mixed | 8.65 | 33.15 | 46.82 | 0 | 648 | 0 |
| base-3/r1 | count | 32.19 | 45.58 | 81.35 | 0 | 163 | 0 |
| base-3/r1 | ann | 7.65 | 16.34 | 47.38 | 0 | 162 | 0 |
| base-3/r1 | bm25 | 10.00 | 23.87 | 49.59 | 0 | 162 | 0 |
| base-3/r1 | metadata | 4.89 | 7.23 | 9.29 | 0 | 162 | 0 |
| base-3/r1 | mixed | 9.09 | 38.68 | 65.73 | 0 | 649 | 0 |
| base-4/r0 | count | 1094.16 | 1894.57 | 2013.92 | 44 | 118 | 239 |
| base-4/r0 | ann | 855.21 | 1822.96 | 1983.87 | 52 | 118 | 239 |
| base-4/r0 | bm25 | 1114.22 | 2081.63 | 2412.50 | 50 | 117 | 239 |
| base-4/r0 | metadata | 27.13 | 75.70 | 85.62 | 0 | 117 | 239 |
| base-4/r0 | mixed | 813.45 | 1922.28 | 2116.68 | 146 | 470 | 239 |
| base-5/r0 | count | 33.35 | 58.48 | 87.86 | 0 | 163 | 0 |
| base-5/r0 | ann | 8.30 | 27.57 | 52.29 | 0 | 162 | 0 |
| base-5/r0 | bm25 | 10.51 | 24.73 | 52.64 | 0 | 162 | 0 |
| base-5/r0 | metadata | 5.36 | 8.99 | 13.73 | 0 | 162 | 0 |
| base-5/r0 | mixed | 9.48 | 39.16 | 65.48 | 0 | 649 | 0 |
| base-5/r1 | count | 33.21 | 43.09 | 76.60 | 0 | 163 | 0 |
| base-5/r1 | ann | 7.85 | 13.30 | 38.57 | 0 | 162 | 0 |
| base-5/r1 | bm25 | 10.06 | 17.27 | 48.36 | 0 | 162 | 0 |
| base-5/r1 | metadata | 4.92 | 7.66 | 11.22 | 0 | 162 | 0 |
| base-5/r1 | mixed | 9.10 | 37.40 | 52.98 | 0 | 649 | 0 |
| base-6/r0 | count | 31.14 | 39.51 | 67.78 | 0 | 163 | 0 |
| base-6/r0 | ann | 7.24 | 13.45 | 39.29 | 0 | 162 | 0 |
| base-6/r0 | bm25 | 9.37 | 15.76 | 39.46 | 0 | 162 | 0 |
| base-6/r0 | metadata | 4.54 | 7.11 | 9.68 | 0 | 162 | 0 |
| base-6/r0 | mixed | 8.72 | 35.25 | 47.42 | 0 | 649 | 0 |
| base-6/r1 | count | 32.56 | 46.54 | 143.66 | 0 | 162 | 0 |
| base-6/r1 | ann | 7.70 | 14.18 | 75.74 | 0 | 162 | 0 |
| base-6/r1 | bm25 | 9.75 | 39.92 | 66.08 | 0 | 162 | 0 |
| base-6/r1 | metadata | 4.89 | 9.13 | 13.29 | 0 | 162 | 0 |
| base-6/r1 | mixed | 9.35 | 39.60 | 85.19 | 0 | 648 | 0 |
| base-7/r0 | count | 30.61 | 37.63 | 78.76 | 0 | 163 | 0 |
| base-7/r0 | ann | 6.79 | 22.73 | 41.62 | 0 | 162 | 0 |
| base-7/r0 | bm25 | 8.80 | 12.91 | 34.33 | 0 | 162 | 0 |
| base-7/r0 | metadata | 4.30 | 6.09 | 7.32 | 0 | 162 | 0 |
| base-7/r0 | mixed | 8.31 | 33.53 | 57.48 | 0 | 649 | 0 |
| base-7/r1 | count | 31.03 | 41.82 | 94.24 | 0 | 162 | 0 |
| base-7/r1 | ann | 7.21 | 19.55 | 61.15 | 0 | 162 | 0 |
| base-7/r1 | bm25 | 9.30 | 35.90 | 49.09 | 0 | 162 | 0 |
| base-7/r1 | metadata | 4.46 | 6.32 | 9.95 | 0 | 162 | 0 |
| base-7/r1 | mixed | 8.67 | 35.39 | 73.21 | 0 | 648 | 0 |
| base-8/r0 | count | 31.24 | 38.90 | 49.36 | 0 | 162 | 0 |
| base-8/r0 | ann | 7.16 | 11.34 | 34.26 | 0 | 162 | 0 |
| base-8/r0 | bm25 | 9.04 | 31.90 | 35.74 | 0 | 162 | 0 |
| base-8/r0 | metadata | 4.33 | 6.37 | 8.06 | 0 | 162 | 0 |
| base-8/r0 | mixed | 8.52 | 34.39 | 39.53 | 0 | 648 | 0 |
| base-8/r1 | count | 30.92 | 37.05 | 50.83 | 0 | 162 | 0 |
| base-8/r1 | ann | 6.67 | 10.76 | 33.89 | 0 | 162 | 0 |
| base-8/r1 | bm25 | 9.00 | 14.88 | 39.13 | 0 | 162 | 0 |
| base-8/r1 | metadata | 4.09 | 6.52 | 7.30 | 0 | 162 | 0 |
| base-8/r1 | mixed | 8.36 | 34.05 | 40.66 | 0 | 648 | 0 |
| base-9/r0 | count | 36.98 | 1673.86 | 2004.65 | 21 | 149 | 74 |
| base-9/r0 | ann | 9.99 | 1490.87 | 1880.71 | 18 | 149 | 74 |
| base-9/r0 | bm25 | 12.73 | 1794.03 | 2157.80 | 13 | 149 | 74 |
| base-9/r0 | metadata | 6.17 | 69.66 | 79.73 | 0 | 148 | 74 |
| base-9/r0 | mixed | 13.95 | 1603.12 | 1988.42 | 52 | 595 | 74 |
| base-10/r0 | count | 33.14 | 53.14 | 86.25 | 0 | 163 | 0 |
| base-10/r0 | ann | 7.97 | 25.90 | 58.25 | 0 | 162 | 0 |
| base-10/r0 | bm25 | 10.38 | 18.31 | 54.91 | 0 | 162 | 0 |
| base-10/r0 | metadata | 5.04 | 7.50 | 14.42 | 0 | 162 | 0 |
| base-10/r0 | mixed | 9.71 | 38.62 | 74.28 | 0 | 649 | 0 |
| base-10/r1 | count | 809.62 | 1972.43 | 2096.53 | 34 | 128 | 187 |
| base-10/r1 | ann | 808.06 | 1965.78 | 2068.73 | 42 | 127 | 187 |
| base-10/r1 | bm25 | 809.10 | 2212.09 | 2525.31 | 42 | 127 | 187 |
| base-10/r1 | metadata | 28.21 | 79.08 | 81.19 | 0 | 127 | 187 |
| base-10/r1 | mixed | 68.49 | 1987.48 | 2318.41 | 118 | 509 | 187 |
| cand-1/r0 | count | 6.56 | 9.82 | 33.00 | 0 | 162 | 0 |
| cand-1/r0 | ann | 9.24 | 13.67 | 15.88 | 0 | 162 | 0 |
| cand-1/r0 | bm25 | 9.22 | 13.55 | 40.28 | 0 | 162 | 0 |
| cand-1/r0 | metadata | 5.54 | 8.06 | 9.24 | 0 | 162 | 0 |
| cand-1/r0 | mixed | 8.15 | 12.37 | 18.15 | 0 | 648 | 0 |
| cand-1/r1 | count | 5.57 | 8.00 | 11.26 | 0 | 162 | 0 |
| cand-1/r1 | ann | 7.85 | 9.90 | 11.14 | 0 | 162 | 0 |
| cand-1/r1 | bm25 | 7.82 | 9.92 | 34.77 | 0 | 162 | 0 |
| cand-1/r1 | metadata | 4.66 | 6.37 | 8.20 | 0 | 162 | 0 |
| cand-1/r1 | mixed | 7.19 | 9.45 | 13.26 | 0 | 648 | 0 |
| cand-2/r0 | count | 5.31 | 7.39 | 15.58 | 0 | 163 | 0 |
| cand-2/r0 | ann | 7.65 | 9.68 | 11.98 | 0 | 162 | 0 |
| cand-2/r0 | bm25 | 8.00 | 11.48 | 37.39 | 0 | 162 | 0 |
| cand-2/r0 | metadata | 4.49 | 5.91 | 7.84 | 0 | 162 | 0 |
| cand-2/r0 | mixed | 6.83 | 9.59 | 12.70 | 0 | 649 | 0 |
| cand-2/r1 | count | 5.01 | 6.79 | 15.47 | 0 | 163 | 0 |
| cand-2/r1 | ann | 7.13 | 8.74 | 10.24 | 0 | 162 | 0 |
| cand-2/r1 | bm25 | 7.47 | 9.58 | 25.69 | 0 | 162 | 0 |
| cand-2/r1 | metadata | 4.16 | 5.24 | 7.21 | 0 | 162 | 0 |
| cand-2/r1 | mixed | 6.65 | 8.67 | 10.44 | 0 | 649 | 0 |
| cand-3/r0 | count | 6.47 | 10.95 | 16.76 | 0 | 163 | 0 |
| cand-3/r0 | ann | 9.18 | 14.25 | 48.52 | 0 | 162 | 0 |
| cand-3/r0 | bm25 | 9.35 | 13.00 | 18.12 | 0 | 162 | 0 |
| cand-3/r0 | metadata | 5.38 | 8.09 | 9.05 | 0 | 162 | 0 |
| cand-3/r0 | mixed | 8.23 | 12.58 | 18.02 | 0 | 649 | 0 |
| cand-3/r1 | count | 6.32 | 8.67 | 23.92 | 0 | 163 | 0 |
| cand-3/r1 | ann | 9.26 | 12.89 | 16.27 | 0 | 162 | 0 |
| cand-3/r1 | bm25 | 9.37 | 13.69 | 53.71 | 0 | 162 | 0 |
| cand-3/r1 | metadata | 5.34 | 7.94 | 14.20 | 0 | 162 | 0 |
| cand-3/r1 | mixed | 8.22 | 12.04 | 20.16 | 0 | 649 | 0 |
| cand-4/r0 | count | 5.78 | 8.66 | 13.78 | 0 | 163 | 0 |
| cand-4/r0 | ann | 8.38 | 11.25 | 25.88 | 0 | 162 | 0 |
| cand-4/r0 | bm25 | 8.42 | 11.90 | 39.94 | 0 | 162 | 0 |
| cand-4/r0 | metadata | 5.11 | 7.49 | 8.42 | 0 | 162 | 0 |
| cand-4/r0 | mixed | 7.67 | 10.72 | 17.19 | 0 | 649 | 0 |
| cand-4/r1 | count | 5.73 | 8.18 | 9.90 | 0 | 163 | 0 |
| cand-4/r1 | ann | 8.17 | 11.60 | 14.11 | 0 | 162 | 0 |
| cand-4/r1 | bm25 | 8.43 | 13.26 | 41.28 | 0 | 162 | 0 |
| cand-4/r1 | metadata | 4.96 | 6.86 | 8.02 | 0 | 162 | 0 |
| cand-4/r1 | mixed | 7.46 | 10.67 | 26.72 | 0 | 649 | 0 |
| cand-5/r0 | count | 6.41 | 10.02 | 17.92 | 0 | 163 | 0 |
| cand-5/r0 | ann | 9.60 | 14.50 | 46.06 | 0 | 162 | 0 |
| cand-5/r0 | bm25 | 9.44 | 13.23 | 27.16 | 0 | 162 | 0 |
| cand-5/r0 | metadata | 5.60 | 8.21 | 11.18 | 0 | 162 | 0 |
| cand-5/r0 | mixed | 8.25 | 12.52 | 19.27 | 0 | 649 | 0 |
| cand-5/r1 | count | 5.71 | 7.78 | 12.84 | 0 | 163 | 0 |
| cand-5/r1 | ann | 8.12 | 10.60 | 23.24 | 0 | 162 | 0 |
| cand-5/r1 | bm25 | 8.13 | 10.24 | 21.30 | 0 | 162 | 0 |
| cand-5/r1 | metadata | 4.86 | 7.08 | 8.46 | 0 | 162 | 0 |
| cand-5/r1 | mixed | 7.43 | 9.66 | 13.14 | 0 | 649 | 0 |
| cand-6/r0 | count | 5.28 | 8.15 | 10.21 | 0 | 163 | 0 |
| cand-6/r0 | ann | 7.49 | 11.91 | 15.31 | 0 | 162 | 0 |
| cand-6/r0 | bm25 | 7.36 | 10.84 | 29.98 | 0 | 162 | 0 |
| cand-6/r0 | metadata | 4.37 | 6.30 | 7.68 | 0 | 162 | 0 |
| cand-6/r0 | mixed | 6.78 | 9.95 | 14.59 | 0 | 649 | 0 |
| cand-6/r1 | count | 5.46 | 9.08 | 13.37 | 0 | 163 | 0 |
| cand-6/r1 | ann | 7.72 | 11.10 | 16.64 | 0 | 162 | 0 |
| cand-6/r1 | bm25 | 7.67 | 11.28 | 14.72 | 0 | 162 | 0 |
| cand-6/r1 | metadata | 4.64 | 7.39 | 8.91 | 0 | 162 | 0 |
| cand-6/r1 | mixed | 6.93 | 10.03 | 14.79 | 0 | 649 | 0 |
| cand-7/r0 | count | 5.41 | 8.43 | 14.22 | 0 | 163 | 0 |
| cand-7/r0 | ann | 7.81 | 11.14 | 12.42 | 0 | 162 | 0 |
| cand-7/r0 | bm25 | 7.91 | 12.79 | 40.80 | 0 | 162 | 0 |
| cand-7/r0 | metadata | 4.71 | 8.01 | 11.73 | 0 | 162 | 0 |
| cand-7/r0 | mixed | 7.13 | 10.97 | 16.27 | 0 | 649 | 0 |
| cand-7/r1 | count | 5.59 | 8.45 | 11.07 | 0 | 162 | 0 |
| cand-7/r1 | ann | 8.16 | 11.57 | 25.64 | 0 | 162 | 0 |
| cand-7/r1 | bm25 | 8.23 | 13.14 | 36.72 | 0 | 162 | 0 |
| cand-7/r1 | metadata | 4.86 | 6.94 | 7.81 | 0 | 162 | 0 |
| cand-7/r1 | mixed | 7.28 | 10.97 | 20.62 | 0 | 648 | 0 |
| cand-8/r0 | count | 6.53 | 9.48 | 21.16 | 0 | 163 | 0 |
| cand-8/r0 | ann | 9.17 | 13.46 | 16.47 | 0 | 162 | 0 |
| cand-8/r0 | bm25 | 9.30 | 13.33 | 50.88 | 0 | 162 | 0 |
| cand-8/r0 | metadata | 5.52 | 8.47 | 11.22 | 0 | 162 | 0 |
| cand-8/r0 | mixed | 8.26 | 12.77 | 27.55 | 0 | 649 | 0 |
| cand-8/r1 | count | 4.97 | 7.91 | 9.47 | 0 | 162 | 0 |
| cand-8/r1 | ann | 7.36 | 10.78 | 12.43 | 0 | 162 | 0 |
| cand-8/r1 | bm25 | 7.73 | 11.70 | 35.30 | 0 | 162 | 0 |
| cand-8/r1 | metadata | 4.20 | 7.31 | 8.41 | 0 | 162 | 0 |
| cand-8/r1 | mixed | 6.58 | 10.32 | 13.24 | 0 | 648 | 0 |
| cand-9/r0 | count | 5.60 | 8.80 | 13.32 | 0 | 162 | 0 |
| cand-9/r0 | ann | 8.47 | 12.02 | 20.22 | 0 | 162 | 0 |
| cand-9/r0 | bm25 | 8.50 | 12.92 | 24.58 | 0 | 162 | 0 |
| cand-9/r0 | metadata | 5.02 | 7.81 | 9.22 | 0 | 162 | 0 |
| cand-9/r0 | mixed | 6.89 | 11.31 | 16.50 | 0 | 648 | 0 |
| cand-9/r1 | count | 6.46 | 9.23 | 11.89 | 0 | 162 | 0 |
| cand-9/r1 | ann | 9.12 | 12.26 | 15.35 | 0 | 162 | 0 |
| cand-9/r1 | bm25 | 9.20 | 13.00 | 46.65 | 0 | 162 | 0 |
| cand-9/r1 | metadata | 5.48 | 7.79 | 8.90 | 0 | 162 | 0 |
| cand-9/r1 | mixed | 8.23 | 11.79 | 24.94 | 0 | 648 | 0 |
| cand-10/r0 | count | 5.94 | 8.98 | 15.43 | 0 | 162 | 0 |
| cand-10/r0 | ann | 8.45 | 14.68 | 32.18 | 0 | 162 | 0 |
| cand-10/r0 | bm25 | 8.23 | 16.39 | 38.29 | 0 | 162 | 0 |
| cand-10/r0 | metadata | 4.99 | 8.65 | 11.16 | 0 | 162 | 0 |
| cand-10/r0 | mixed | 7.34 | 12.39 | 29.47 | 0 | 648 | 0 |
| cand-10/r1 | count | 6.16 | 9.50 | 11.17 | 0 | 163 | 0 |
| cand-10/r1 | ann | 8.95 | 11.96 | 14.34 | 0 | 162 | 0 |
| cand-10/r1 | bm25 | 8.71 | 13.18 | 55.48 | 0 | 162 | 0 |
| cand-10/r1 | metadata | 5.26 | 8.43 | 15.13 | 0 | 162 | 0 |
| cand-10/r1 | mixed | 7.34 | 11.58 | 24.16 | 0 | 649 | 0 |

## Min / median / max across runs (ms)

| op | stat | base min | base med | base max | cand min | cand med | cand max | change of medians |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| count | p(50) | 30.50 | 31.71 | 33.62 | 4.97 | 5.72 | 6.56 | -81.9% |
| count | p(95) | 36.73 | 42.46 | 59.78 | 6.79 | 8.67 | 10.95 | -79.6% |
| count | p(99) | 49.36 | 78.57 | 143.66 | 9.47 | 13.57 | 33.00 | -82.7% |
| ann | p(50) | 6.67 | 7.58 | 8.30 | 7.13 | 8.27 | 9.60 | +9.2% |
| ann | p(95) | 9.40 | 13.90 | 30.11 | 8.74 | 11.76 | 14.68 | -15.4% |
| ann | p(99) | 28.59 | 41.39 | 79.90 | 10.24 | 16.08 | 48.52 | -61.2% |
| bm25 | p(50) | 8.80 | 9.56 | 10.51 | 7.36 | 8.32 | 9.44 | -13.0% |
| bm25 | p(95) | 12.91 | 22.86 | 39.92 | 9.58 | 12.96 | 16.39 | -43.3% |
| bm25 | p(99) | 34.33 | 48.53 | 66.08 | 14.72 | 37.06 | 55.48 | -23.6% |
| metadata | p(50) | 4.09 | 4.79 | 5.36 | 4.16 | 4.97 | 5.60 | +3.7% |
| metadata | p(95) | 6.06 | 7.17 | 9.13 | 5.24 | 7.64 | 8.65 | +6.5% |
| metadata | p(99) | 7.30 | 10.13 | 14.42 | 7.21 | 8.90 | 15.13 | -12.1% |
| mixed | p(50) | 8.31 | 8.91 | 9.71 | 6.58 | 7.34 | 8.26 | -17.6% |
| mixed | p(95) | 33.15 | 36.40 | 39.60 | 8.67 | 10.97 | 12.77 | -69.9% |
| mixed | p(99) | 39.53 | 56.32 | 85.64 | 10.44 | 17.60 | 29.47 | -68.7% |

runs: base 14, cand 20
all-pairs gate base->cand: 1606/17290 combinations fail; per op {'count': 0, 'ann': 28, 'bm25': 396, 'metadata': 1430, 'mixed': 0}
all-pairs gate cand->base (reverse): 17290/17290 combinations fail; per op {'count': 17290, 'ann': 14162, 'bm25': 7873, 'metadata': 4527, 'mixed': 17290}
all-pairs gate base->base (A/A): 1944/6006 combinations fail; per op {'count': 1001, 'ann': 1001, 'bm25': 1001, 'metadata': 1001, 'mixed': 1001}
all-pairs gate cand->cand (A/A): 14210/29070 combinations fail; per op {'count': 4845, 'ann': 4845, 'bm25': 4845, 'metadata': 4845, 'mixed': 4845}
within-invocation pairs base->cand: 10/60 fail; per op {'count': 0, 'ann': 0, 'bm25': 1, 'metadata': 9, 'mixed': 0}

## Slower-run p99 change (PERF.md method) for each base-inv x cand-inv
count: min -90.7% median -82.5% max -35.1% (n=60)
ann: min -85.0% median -58.9% max +41.6% (n=60)
bm25: min -58.9% median -17.3% max +41.8% (n=60)
metadata: min -42.9% median -7.3% max +87.6% (n=60)
mixed: min -85.2% median -69.0% max -27.5% (n=60)
```

### ANN / metadata regression check (stats2.py -> out/stats2.txt; permutation test on median of runs, treats runs as independent although the 2 runs of an invocation share a server; 'adjacent' pairs each BASE invocation with the CANDIDATE invocation of the same index, run back-to-back)
```
ann      p(50)  median diff  +0.70 ms ( +9.2%), perm p=0.006; base IQR-ish spread (max-min) 1.63, cand 2.47; adjacent-invocation diffs cand>base in 7/8, median +0.76
ann      p(95)  median diff  -2.14 ms (-15.4%), perm p=0.043; base IQR-ish spread (max-min) 20.71, cand 5.94; adjacent-invocation diffs cand>base in 2/8, median -5.10
ann      p(99)  median diff -25.31 ms (-61.2%), perm p=0.001; base IQR-ish spread (max-min) 51.31, cand 38.27; adjacent-invocation diffs cand>base in 0/8, median -30.44
metadata p(50)  median diff  +0.18 ms ( +3.7%), perm p=0.242; base IQR-ish spread (max-min) 1.27, cand 1.44; adjacent-invocation diffs cand>base in 6/8, median +0.09
metadata p(95)  median diff  +0.47 ms ( +6.5%), perm p=0.340; base IQR-ish spread (max-min) 3.07, cand 3.41; adjacent-invocation diffs cand>base in 4/8, median +0.25
metadata p(99)  median diff  -1.22 ms (-12.1%), perm p=0.202; base IQR-ish spread (max-min) 7.12, cand 7.92; adjacent-invocation diffs cand>base in 3/8, median -0.72
count    p(50)  median diff -25.99 ms (-81.9%), perm p=0.000; base IQR-ish spread (max-min) 3.12, cand 1.60; adjacent-invocation diffs cand>base in 0/8, median -26.15
count    p(95)  median diff -33.79 ms (-79.6%), perm p=0.000; base IQR-ish spread (max-min) 23.05, cand 4.15; adjacent-invocation diffs cand>base in 0/8, median -33.52
count    p(99)  median diff -65.00 ms (-82.7%), perm p=0.000; base IQR-ish spread (max-min) 94.30, cand 23.53; adjacent-invocation diffs cand>base in 0/8, median -69.89
bm25     p(50)  median diff  -1.24 ms (-13.0%), perm p=0.000; base IQR-ish spread (max-min) 1.71, cand 2.08; adjacent-invocation diffs cand>base in 0/8, median -1.54
bm25     p(95)  median diff  -9.91 ms (-43.3%), perm p=0.000; base IQR-ish spread (max-min) 27.01, cand 6.80; adjacent-invocation diffs cand>base in 0/8, median -11.16
bm25     p(99)  median diff -11.48 ms (-23.6%), perm p=0.005; base IQR-ish spread (max-min) 31.75, cand 40.77; adjacent-invocation diffs cand>base in 1/8, median -10.06
mixed    p(50)  median diff  -1.57 ms (-17.6%), perm p=0.000; base IQR-ish spread (max-min) 1.39, cand 1.68; adjacent-invocation diffs cand>base in 0/8, median -1.63
mixed    p(95)  median diff -25.43 ms (-69.9%), perm p=0.000; base IQR-ish spread (max-min) 6.45, cand 4.10; adjacent-invocation diffs cand>base in 0/8, median -25.67
mixed    p(99)  median diff -38.71 ms (-68.7%), perm p=0.000; base IQR-ish spread (max-min) 46.11, cand 19.03; adjacent-invocation diffs cand>base in 0/8, median -44.96
```

## Item 4: interpretation

Summary table (14 clean BASE runs / 20 CANDIDATE runs; ms; min / median / max):

| Workload | stat | BASE min/med/max | CAND min/med/max | median change |
|---|---|---|---|---|
| count | p50 | 30.50 / 31.71 / 33.62 | 4.97 / 5.72 / 6.56 | -81.9% |
| count | p95 | 36.73 / 42.46 / 59.78 | 6.79 / 8.67 / 10.95 | -79.6% |
| count | p99 | 49.36 / 78.57 / 143.66 | 9.47 / 13.57 / 33.00 | -82.7% |
| ann | p50 | 6.67 / 7.58 / 8.30 | 7.13 / 8.27 / 9.60 | +9.2% |
| ann | p95 | 9.40 / 13.90 / 30.11 | 8.74 / 11.76 / 14.68 | -15.4% |
| ann | p99 | 28.59 / 41.39 / 79.90 | 10.24 / 16.08 / 48.52 | -61.2% |
| bm25 | p50 | 8.80 / 9.56 / 10.51 | 7.36 / 8.32 / 9.44 | -13.0% |
| bm25 | p95 | 12.91 / 22.86 / 39.92 | 9.58 / 12.96 / 16.39 | -43.3% |
| bm25 | p99 | 34.33 / 48.53 / 66.08 | 14.72 / 37.06 / 55.48 | -23.6% |
| metadata | p50 | 4.09 / 4.79 / 5.36 | 4.16 / 4.97 / 5.60 | +3.7% |
| metadata | p95 | 6.06 / 7.17 / 9.13 | 5.24 / 7.64 / 8.65 | +6.5% |
| metadata | p99 | 7.30 / 10.13 / 14.42 | 7.21 / 8.90 / 15.13 | -12.1% |
| mixed | p50 | 8.31 / 8.91 / 9.71 | 6.58 / 7.34 / 8.26 | -17.6% |
| mixed | p95 | 33.15 / 36.40 / 39.60 | 8.67 / 10.97 / 12.77 | -69.9% |
| mixed | p99 | 39.53 / 56.32 / 85.64 | 10.44 / 17.60 / 29.47 | -68.7% |

All clean runs: errors 0, dropped 0; samples per run 162-163 per op and 648-649 mixed (k6 count).
Absolute numbers on this VM are ~10-50% higher than PERF.md's for BASE (e.g. BASE count p50 31.7 vs 30.2-30.8; BM25 p99 48.5 vs 34.6).

Claims:
- count p99 ~-67% (PERF.md slower-run method): REPRODUCES and is larger here. Slower-run p99 change over the 60 BASE-invocation x CAND-invocation pairings: median -82.5% (range -90.7% .. -35.1%); never worse.
- BM25 p99 ~-31%: DIRECTION REPRODUCES, MAGNITUDE IS WEAKER AND NOT RELIABLE. Median of medians -23.6%; slower-run method median -17.3% (range -58.9% .. +41.8%); in 396 of 17290 all-pairs combinations the CI gate fails on bm25 (CANDIDATE both runs slower than slower BASE). CAND bm25 p99 spread (14.7-55.5) is wider than BASE's. p50 (-13%) and p95 (-43%) improvements are consistent (0/8 adjacent pairs worse).
- mixed p99 ~-56%: REPRODUCES (median -68.7%; slower-run method median -69.0%, range -85.2% .. -27.5%).
- PERF.md "even the slower final result beat the faster reference" for count/BM25/mixed: holds for count and mixed in my data (CAND max p99 33.00 < BASE min 49.36; CAND max mixed 29.47 < BASE min 39.53); does NOT hold for BM25 (CAND max 55.48 > BASE min 34.33).
- ANN: p50 rose +0.70 ms (+9.2%), consistently (7/8 adjacent invocation pairs, permutation p=0.006 treating runs as independent). This is less than BASE's own p50 range (1.63 ms) but systematic, so it is a small repeatable p50 regression. Tails improved strongly (p99 -61%, 0/8 adjacent pairs worse), unlike PERF.md which saw no reliable tail change; plausibly because BASE ANN tails are dominated by queueing behind slow counts. CI gate failed on ann in 28/17290 combinations.
- metadata: p50 +0.18 ms (+3.7%), p95 +6.5%, p99 -12%; none distinguishable from run-to-run spread (perm p 0.20-0.34, adjacent pairs 6/8, 4/8, 3/8). No repeatable regression. BUT metadata is the op that trips the CI gate most (1430/17290 all-pairs; 9/60 within-invocation), because its p99 is small (7-15 ms) and the gate has no tolerance.

Two-run CI gate flip rate (rule: fail op if min(cand two p99) > max(ref two p99)):
- Within-invocation pairs (exactly what CI does: run-0/run-1 of one invocation), 6 complete BASE invocations x 10 CAND invocations = 60: 10 fail (9 metadata, 1 bm25), 50 pass -> 16.7% false-fail rate on a change that is clearly an improvement overall.
- All pairs of clean runs (C(14,2)=91 BASE pairs x C(20,2)=190 CAND pairs = 17290): 1606 fail (9.3%); per op count 0, ann 28, bm25 396, metadata 1430, mixed 0.
- A/A (same revision on both sides, disjoint runs): BASE vs BASE 1944/6006 (32%) fail, CAND vs CAND 14210/29070 (49%) fail. Analytically, for exchangeable runs the gate fails each op with probability exactly 1/6 (the two largest of four values both fall on the candidate side), so with five ops an unchanged revision fails roughly a third to a half of the time. The gate is a weak/noisy regression detector at this sample size.
- In addition, any BASE run that collapses (4/18 here) fails the job outright (run.py raises; compare.py ValueError).
- CI as specified (first invocation of each, base-1 vs cand-1): `python -m benchmarks.read_perf.compare out/base-1 out/cand-1` -> exit 0, all ops pass.

## Item 5: scale check, 50,000 docs, one text field
Script: /tmp/claude-0/s/917863154995/scratchpad/r5-perf/scale.py (run from each checkout's reef/ with PYTHONPATH=<that reef/>). Seeds namespace "big" via reef.store.Store.submit in 10 batches of 5,000: text = "common " + ("mid " for i%50<18) + 10 words drawn from w0..w999 (seed 5). Starts `uvicorn reef.api:create_app --factory --host 127.0.0.1 --port <p>`, 5 warm-up + 30 sequential timed requests per query over one keep-alive http.client connection; records client wall time and the response's server_total_ms. Order BASE, CAND, BASE, CAND (out/scale4-*.json, log out/scale4.log). Responses identical across revisions (count 50000, billable_logical_bytes_queried 3905620, exhaustive_search_count 50000; identical BM25 id lists).

| query | BASE client p50/p95 (2 runs) | CAND client p50/p95 (2 runs) | BASE server_total_ms p50/p95 | CAND server_total_ms p50/p95 |
|---|---|---|---|---|
| Count (unfiltered) | 145.7/161.7, 145.6/164.5 | 11.9/17.4, 12.1/18.6 | 138.5/152.1, 138.5/155.0 | 9/13.6, 10/16.1 |
| BM25 "w17 w523" top_k 10 (~1,000 postings) | 7.5/10.4, 6.7/10.5 | 5.2/5.4, 5.0/6.3 | 5/8, 5/7 | 4/4, 4/4 |
| extra: BM25 "mid" (18,000 postings, inside 20k budget) | 92.4/113.8, 92.4/107.7 | 43.3/81.1, 40.1/73.2 | 89.5/109.2, 89.5/105.6 | 39.5/78.7, 37/70.6 |
| extra: BM25 "common w17" (~50,500 postings, over budget) | 214.4/239.8, 207.4/234.3 | 214.5/237.0, 216.0/244.3 | 211.5/237.0, 205/231 | 211/234, 213.5/240.1 |

Earlier scale3 run without the "mid" term (out/scale3.log) agrees: Count 152/140 -> 11.0/10.1 ms p50; simple BM25 ~6 -> ~5-6 ms; common ~190-212 both.
Reading: the count gain grows with size (~12x at 50k vs ~5.5x at 1.4k p50). Simple selective BM25 was already cheap; small gain. Heavy in-budget BM25 ~2.2x faster at p50 but CAND p95 is ~2x its p50 (bimodal). Over-budget BM25 (a term in every doc) takes the unchanged streaming path: ~210 ms in both, no gain - at real sizes, common-term queries fall outside the optimised path.

Measurement artefact found on the way (not a Reef defect introduced by this change, and not client-visible in the shipped Dockerfile which uses --port): when uvicorn is started with `--fd <socket>` (as run.py does), keep-alive Python clients (httpx and http.client) saw a constant ~+44 ms per request (e.g. 2 ms server time, 46-48 ms client time); the same server started with --port gave 2.7-3.3 ms. Repro: /tmp/claude-0/s/917863154995/scratchpad/r5-perf/fdtest.py <db> fd|port (output: "fd httpx keepalive ms [8.0, 46.0, 47.9, ...]" vs "port ... [7.7, 3.3, 5.3, 3.2, ...]"). Consistent with Nagle/delayed-ACK (TCP_NODELAY apparently not applied to connections accepted on an --fd socket); cause not verified. k6 (Go) numbers in the main benchmark were not affected (p50 3-8 ms). My first two scale attempts (out/scale.log, out/scale2.log) used --fd and are superseded; their server_total_ms values agree with the final run.

## Defects / issues found (none are correctness defects in CANDIDATE)
1. BASE (reference) collapses intermittently at the benchmark's 24 arrivals/s: 4 of 18 BASE runs (4/10 invocations) had p99 ~2 s, 52-146 HTTP 429 and 74-239 dropped arrivals; CANDIDATE 0/20. Client-visible on BASE as 429s/2 s latencies under this load. Root cause not established (not the checkpoint loop for 2 of 4). Impact on the PR job: reference run fails -> job fails regardless of candidate. Repro: /tmp/claude-0/s/917863154995/scratchpad/r5-perf/series.sh (needs several invocations; logs out/base-{2,4,9,10}.log).
2. CI two-run gate is noisy: 10/60 CI-like comparisons of this (strongly improving) change would fail, mostly on metadata p99 (no tolerance on a 7-15 ms tail); A/A false-fail ~1/6 per op by construction. Not client-visible.
3. PERF.md BM25 claim (-31%, "slower final beat faster reference") only partially reproduces: median p99 -24%, slower-run method median -17% with pairings from -59% to +42%; CAND worst p99 55.5 > BASE best 34.3.
4. ANN p50 small repeatable rise (+0.7 ms / +9%); metadata no repeatable change. ANN tails improve.
5. Harness: run.py --fd startup makes Python keep-alive clients see +44 ms (affects only ad-hoc Python probing of the benchmark server). run.py also emits a DeprecationWarning ('?1' named-parameter binding with a sequence; an error from Python 3.14) at run.py:54.
6. run.py --runs is limited to {1,2}; more runs need separate invocations (separate servers), which I used.

Not done: no --trace run (not required); I did not investigate the BASE collapse root cause beyond timing correlation.
