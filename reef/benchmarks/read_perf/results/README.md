# Read benchmark results

Outputs quoted by [`PERF.md`](../../../PERF.md). Every file is the unedited output of the command shown below;
only run files were renumbered when the per-invocation directories were merged.

## Revisions

- **Base:** commit `80231e2` (`reef-self-hosted`), exported with `git archive 80231e2 reef` (the `reef` package
  only), with the candidate's `benchmarks/read_perf` copied beside it, as the CI job does.
- **Candidate:** the `reef-read-performance-review` working tree after the r6 fixes (`c3fd98b` plus the
  engine and harness fixes that the same commit as these results introduces).

## Host and software

- 4 vCPU Intel Xeon @ 2.30GHz (VM), 16 GB RAM, Linux 6.18
- Python 3.12.3, NumPy 2.3.5, SQLite 3.45.1, FastAPI 0.141.1, Uvicorn 0.52.1, k6 v1.3.0
- `OPENBLAS_NUM_THREADS=1`, `GOMAXPROCS=2`
- No other benchmark or test ran at the same time. A periodic job on the host takes a git snapshot of the
  worktree every 4 minutes; it was not stopped.

## `r6-80231e2-vs-review/`: k6 read benchmark

Run from `reef/` (candidate) or the exported base directory, alternating revisions so drift is shared, three rounds
of two valid runs each (one server per invocation), 2026-12-21 18:44 to 18:52 UTC:

```bash
# round 1: base then candidate; round 2: candidate then base; round 3: base then candidate
(cd "$base" && python -m benchmarks.read_perf.run --lock report --runs 2 --out "$raw/base-r$round")
python -m benchmarks.read_perf.run --runs 2 --out "$raw/candidate-r$round"
```

- `base/run-N.json`, `candidate/run-N.json`: the k6 summaries, `N = 2 * (round - 1) + i` for the invocation's
  `run-i.json`. All 12 runs were valid: zero dropped arrivals and zero errors. No run was retried.
- `runs.log`: the output of all six invocations, including the per-run JSON and "207 contract cases passed" for both
  revisions (the base matched every locked response).
- `compare-base-vs-candidate.txt`:
  `python -m benchmarks.read_perf.compare benchmarks/read_perf/results/r6-80231e2-vs-review/base benchmarks/read_perf/results/r6-80231e2-vs-review/candidate`
  followed by `echo "exit $?"`.
- `compare-base-even-vs-odd.txt`, `compare-candidate-even-vs-odd.txt`: the same revision against itself, runs 0, 2
  and 4 copied to a directory `even` and runs 1, 3 and 5 to `odd`, then `python -m benchmarks.read_perf.compare even
  odd`.

## `r6-scale-50000/`: one namespace of 50,000 documents

[`docs/history/reports/r5/scale.py`](../../../docs/history/reports/r5/scale.py), unchanged, in the order base-1, candidate-1,
base-2, candidate-2, each from its own checkout:

```bash
SCALE_N=50000 PYTHONPATH="$checkout" python docs/history/reports/r5/scale.py "$work/$label" "$label"
```

It seeds one namespace with one full-text field, starts Uvicorn with `--port`, then sends 5 warm-up and 30
sequential timed requests per query on one keep-alive connection. `p50`, `p95`, `mean` and `max` are client wall
times in ms; `*_server_total_ms` is the response's own timer. `<label>.json` is the script's `result.json`;
`scale.log` is its output. The `digest` field differs between runs of the same revision because
`last_included_write_at` is the seeding time; the count bodies otherwise match (n 50,000, 3,905,620 billable bytes)
and the BM25 ID lists are identical across all four runs.

## `r6-reproduction/`: the Reproduction block of `PERF.md`

The `bash` block in `PERF.md`'s Reproduction section, run verbatim from `reef/` with `TMPDIR` set to a scratch
directory, after the runs above (2026-12-21). Unlike them, all base runs come before all
candidate runs on one server each.

- `reference/run-*.json` (base) and `proposed/run-*.json` (candidate): 5 valid runs each, no retries.
- `trace/run-0.json` and `trace/trace.jsonl`: the `--trace` run; each line is the operation and its server phase
  times in ms.
- `reproduction.log`: the output, including the compare table (exit 0) and "207 contract cases passed" three times.

## `r7-c55ad2d-vs-tree/`: round r7

- **Base:** commit `c55ad2d`, exported with `git archive c55ad2d reef`, with the candidate's `benchmarks/read_perf`
  (including the new `shapes.py`) copied beside it.
- **Candidate:** the `reef-read-performance-review` working tree after the r7 changes (single-term BM25 stream,
  f32 vector rounding, the 500-status access-log fix and a `Store.write` refactor), introduced by the same commit as these results.
- Same host and software as above, 2026-12-21 22:02 to 22:27 UTC, nothing else running.

Everything except `shapes-recheck/` comes from one invocation of [`run.sh`](r7-c55ad2d-vs-tree/run.sh), run from
`reef/` with k6 on `PATH`:

```bash
python -m benchmarks.read_perf.shapes seed "$work/big.db"          # with the candidate, once
benchmarks/read_perf/results/r7-c55ad2d-vs-tree/run.sh "$base" "$work" "$work/big.db"
python -m benchmarks.read_perf.shapes summary benchmarks/read_perf/results/r7-c55ad2d-vs-tree > summary.txt
```

- `base/run-N.json`, `candidate/run-N.json`: k6 summaries, one valid run per invocation, round `N` in the order
  base-candidate for even and candidate-base for odd rounds; base with `--lock report`, candidate strict. All 10
  runs were valid on the first attempt and every invocation printed "207 contract cases passed".
- `compare-base-vs-candidate.txt`: `python -m benchmarks.read_perf.compare` of the two directories, then the exit.
- `shapes/{base,candidate}-N.json`: `shapes.py measure` over the same seeded 50,000-document database (written
  once by the candidate; the r7 write change keeps stored rows byte-identical), Uvicorn on port 19581, three rounds
  alternating as above.
- `ingest/{base,candidate}-N.json`: `shapes.py ingest`, 20,000 documents in batches of 1,000 into an empty
  database per round, port 19582.
- `summary.txt`: medians over rounds and whether every round returned the same body.
- `runs.log`: the output of `run.sh`.
- `shapes-recheck/`: the same alternation once more for only `b_bm25_common_and_rare` and `bm25_mid_term`
  (`--only`, port 19583), run because those unchanged paths looked slower in `shapes/`; `recheck.log` is its
  output, prefixed with revision and round.
