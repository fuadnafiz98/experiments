# Round r8: scan-shaped reads, multi-term BM25, gzip and early rejection

- **Base:** commit `cc982be` (`master`), exported with `git archive cc982be reef`, with the candidate's
  `benchmarks/read_perf` (including the extended `shapes.py`) copied over its own.
- **Candidate:** the `reef-scan-performance` working tree on top of `cc982be`, introduced by the same commit as
  these results.
- **Host:** 4 vCPU Intel Xeon (VM), 16 GB RAM, Linux 6.18; Python 3.12.3, NumPy 2.3.5, SQLite 3.45.1, FastAPI
  0.141.1, Uvicorn 0.52.1, k6 v1.3.0; `OPENBLAS_NUM_THREADS=1`, `GOMAXPROCS=2`.
- **When:** 2026-12-22, 10:35 to 11:21 UTC. No other test or benchmark ran. A periodic job takes a git snapshot of
  the worktree every 4 minutes; it was not stopped.

One invocation of [`run.sh`](run.sh), from `reef/` with k6 on `PATH`:

```bash
(cd "$base" && python -m benchmarks.read_perf.shapes seed "$work/big.db")   # once
benchmarks/read_perf/results/r8-master-vs-tree/run.sh "$base" "$work" "$work/big.db"
python -m benchmarks.read_perf.shapes summary benchmarks/read_perf/results/r8-master-vs-tree
```

| File | Content |
| --- | --- |
| `base/run-N.json`, `candidate/run-N.json` | k6 summaries, one valid run per revision and round, order alternating. All 10 runs were valid at the first attempt and printed "207 contract cases passed" (candidate strict, base `--lock report`). |
| `compare-base-vs-candidate.txt` | `benchmarks.read_perf.compare` of the two directories and its exit code. |
| `shapes/{base,candidate}-N.json` | `shapes.py measure` over the same 50,000-document database, three alternating rounds. |
| `shapes-no-index/{base,candidate}-N.json` | The invalid query against a server started with `REEF_INDEX=0`. |
| `summary.txt` | Medians over the rounds; the last two lines are the `REEF_INDEX=0` medians, computed the same way from `shapes-no-index/`. |
| `gzip-levels.txt` | Time (median of 5) and size of `gzip.compress` at each level for the two 1,000-row bodies. |
| `equivalence.txt` | Output of the response comparisons between the two revisions (see `PERF.md`, round r8). |
| `k6-recheck/` | Five more k6 runs per revision with the same commands, candidate first in even rounds, run after the main runs because the BM25 p99 looked worse in the main runs; `recheck.log` is their output. All 10 were valid. |
| `runs.log` | Output of `run.sh`. |

**Sample counts.** Each shape gets up to 30 timed requests but stops after 25 seconds (at least 5 requests). The base
takes about 5 seconds for a scan, so its scan shapes have 5 or 6 requests per round, 15 to 17 in all, and its gzip page
with vectors 11 per round; every candidate shape has 30. The base's p95 for those shapes is therefore close to its
maximum. Shapes with fewer than 30 requests list their counts in `summary.txt`.
