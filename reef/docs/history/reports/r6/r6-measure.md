# r6-measure report

## Setup
- Base: `git archive 80231e2 reef` into scratch, worktree's benchmarks/read_perf copied over it.
- Host: 4 vCPU Intel Xeon @ 2.30GHz, 16 GB RAM, Python 3.12.3, NumPy 2.3.5, SQLite 3.45.1, uvicorn 0.52.1, FastAPI 0.141.1, k6 v1.3.0.
- Noise source on host (not mine, not stopped): a checkpoint loop runs a git snapshot+push every 240 s (the "periodic git snapshot job" from the review). Recorded in the results README.

## M1 committed evidence (done)
- Driver (scratch, not committed): 3 rounds, order B C / C B / B C, each invocation `python -m benchmarks.read_perf.run --runs 2 --out <dir>`; base with `--lock report`, candidate strict. 18:44-18:52 UTC.
- All 12 runs valid (0 dropped, 0 errors); base passed all 207 locked contract cases too (no differences reported).
- Saved to benchmarks/read_perf/results/r6-80231e2-vs-review/{base,candidate}/run-0..5.json (run-(2*(round-1)+i)), runs.log (the driver's output; no paths in it).
- No base collapse this time (review saw 4 in 18).

## M2 compare (done)
- base vs candidate (6 v 6): exit 0. count p99 70.53 -> 9.93; mixed p99 53.07 -> 13.04; bm25 p99 38.45 -> 29.82 (-22.5%), bm25 p95 30.36 -> 11.53; ann p50 6.87 -> 7.86 (+14.5%), ann p99 35.18 -> 12.88; metadata p50 +9.5%, p99 +5.5%.
- A/A split even vs odd runs (3 v 3, compare prints the "sized for 5" note): base exit 0 (largest rise +9.2% count p95), candidate exit 0 (largest +22.5% metadata p95). Files compare-*.txt.

## M3 scale check (measured)
- docs/history/reports/r5/scale.py unchanged, SCALE_N=50000, order base-1 candidate-1 base-2 candidate-2, run from each checkout with PYTHONPATH set to it. Saved to benchmarks/read_perf/results/r6-scale-50000/{base,candidate}-{1,2}.json + scale.log.
- client p50: count 147.3/139.8 -> 9.4/11.8 ms; bm25 (2 rare terms) 7.0/7.2 -> 4.4/5.6; bm25_mid (18k postings) 97.3/88.8 -> 38.4/38.9; bm25_common (over budget) 201.6/221.4 -> 182.0/191.3 (unchanged path; difference within the base's own spread).
- Response digests differ between runs of the SAME revision because last_included_write_at is wall-clock at seed time; the count body apart from performance is identical in all four (n=50000, billable bytes 3905620), BM25 id lists identical.

## M3 PERF.md rewrite (done, reproduction being verified)
- Rewritten: stack = measured one; k6 table = median (min-max) of 6 runs per side from results/r6-80231e2-vs-review; 50k table from results/r6-scale-50000; Count/deadline one line; CI gate section describes new run.py/compare.py/CI job (margins stated; simulated rates referred to compare.py/gate_sim.py, not quoted, since they are not in a results file).
- Removed (no file behind the numbers): the old two-run table, the trace table, the trials narrative with its numbers, the structural-options estimate table, the old stack line (3.12.14 / SQLite 3.53.1), the reference-link section and the API-options paragraph.
- Corrected: BM25 p99 gain modest/noisy (-22%, overlapping ranges); ANN p99 improved, p50 +14% (cause unknown); metadata no improvement; 192 -> 207 locked cases; 50k gains measured.
- New results/README.md with revisions, host, versions, exact commands.
- Reproduction block extracted verbatim from PERF.md and run with TMPDIR in scratch (log: scratch repro.log).
- Reproduction block run verbatim (TMPDIR=scratch): exit 0; both revisions 5/5 valid, 207 contract cases passed x3, compare exit 0, trace run valid. Saved as results/r6-reproduction/ (reference, proposed, trace incl. 60 KB trace.jsonl, reproduction.log). In this sequential repeat ANN p50 was +2.1% and metadata -7.1%/-10.2% (p50/p99), so PERF.md says the ANN p50 rise is not established and metadata shows no reliable change.
- results total 244K; no absolute paths or emails in results or PERF.md (grep).

## M4 checks (done)
- `ruff check .`: 6 errors, all in docs/history/reports/r5/gate_sim.py and perf_analyze.py (committed in f4e93fc, the review record; not touched by r6). `ruff check . --exclude docs/reports`: clean.
- `ruff format --check .`: 5 files would be reformatted, all under docs/history/reports/r5; with `--exclude docs/reports`: 134 files already formatted.
- `python -m pytest -q` (default seeds, OPENBLAS_NUM_THREADS=1, run alone after all measurements): 978 passed, 12 subtests passed in 70.67 s. (The review's 998 came from scripts/verify.sh, which may collect more; not investigated.)
- Files I touched: PERF.md, benchmarks/read_perf/results/** (new). No code edited; no harness bug found.
