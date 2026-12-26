# Round 3, lane c: vector recall and concurrency

## C1 recall
- Started. Benchmark script: benchmarks/vector_recall.py (build, measure). Data under the scratchpad.
- Reproduced (200,000 x 128, default settings, database at scratch big.db, output before.json): recall@10 unfiltered 1.000 (84 ms p50, 131 p99),
  30 % 1.000 (97), 10 % 0.9995 (107/148), 1 % 0.971 (113/159). The required cases already pass. Weak: filter on far topics 10 % 0.884,
  30 % 0.9575; limit 1000 unfiltered 0.977 (102), limit 100 with 10 % 0.977 (97), limit 1000 with 10 % 0.770 (204). kNN from memory: 63 ms.
- Finding: recall is about 0.97 wherever the probed rows that pass the filter are about 18 times the page.
- Plan (ann.py only): selective filter -> score its members exactly; otherwise probe until passing rows are about 20 times the page
  (density estimated by the walk), above a quarter of the column scan exactly. REEF_ANN_PROBES set: unchanged fixed probing.
- Implemented in reef/ann.py, tests/test_r3c_recall.py passes (7 of 14 failed before). Next: measure after.json, neighbour tests, refine_vector_cache, docs (PERF).
- Measured alternating base/new, 3 rounds (scratch base-*.json, new-*.json): 1 % 0.971 -> 1.000 with p50 126 -> 33 ms; unfiltered and 10 % same recall and
  latency within noise; far 10 % 0.884 -> 0.930 (p50 129 -> 134, p99 214 -> 314). limit 1000 with 10 % 0.770 -> 1.000 (262 -> 425 ms).
- test_recall_sampler fixture sets ann.OVERSAMPLE to 1 (its searches must stay inaccurate); assertions unchanged.
- DONE except: refine_vector_cache, differential tests, PERF.md section (write at the end with C2).

## C3 test_differential_modes format2
- Cause: a world has 0 to 400 documents at random and only two worlds are built, so both can be small. Fix: go on with further worlds until more
  than 100 binary documents exist (threshold and comparison kept). Then check seeds 1-12.
- DONE: seeds 1-12 pass.
- C1: refine_vector_cache passes (1000 traces). tests/test_r3c_recall.py has 16 tests, also exact agreement of the member path with the scan. Only PERF.md is left.

## C2 concurrency
- Script benchmarks/concurrency_limit.py (seed, sweep), two namespaces of 50,000 because one namespace has only 16 slots.
- Measured (scratch limits.json): throughput flat from 8 to 24, default stays 8. Left: PERF.md, benchmarks/README.md, results files, clean-up.
- C2 DONE (default unchanged, table in PERF.md). C1 DONE (PERF.md, results/r3c-recall-200k.json). Scratch databases deleted.

## Needs
- source.py _indexed_rows: a probing search that ended in the exact scan or in the exact ranking of its matches is still recorded as "vector-probe".
- README.md: recall monitoring paragraph and "A filtered search that probes stays approximate however many candidates"; COMPATIBILITY.md P32 row;
  API-MAP rows V5 and F106; COMPAT-ROUNDS state of lane C.
