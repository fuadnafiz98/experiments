# Long gates on commit e6b11c4

No gate found a failure. Gates a, b, d and e passed. Gate (c) hit its 8-minute limit with no failures, and the 18 tests it had not finished passed in a second run.

Total time was about 11.5 minutes. Everything ran in a copy of the snapshot, in `scratch/reef-gates/reef`. I checked that `reef` was imported from that copy. One process was used at a time, with `OPENBLAS_NUM_THREADS=1`. The order was a, b, e, d, c.

| Gate | Command | Result |
|---|---|---|
| (a) simulation | `REEF_TEST_SEEDS=101,102,103,104 REEF_TEST_STEPS=1024 python -m pytest -q tests/test_simulation.py` | exit 0, 4 passed in 31.36s |
| (b) wire fuzz | `REEF_WIRE_SEED=4242 REEF_WIRE_STEPS=3000 python -m pytest -q tests/test_wire_fuzz.py` | exit 0, 1 passed in 13.03s |
| (c) differential, full file | `REEF_DIFF_SEED=4242 REEF_DIFF_QUERIES=1500 python -m pytest -v tests/test_differential.py` | **exit 124 (480s limit reached)**. 39 of 58 tests passed, 0 failed. It was cut off during `test_a_deadline_gives_the_whole_answer_or_none[shrunk-count]`. All 26 `test_paths_agree` cases (13 families x 2 profiles, 1500 requests each) passed. |
| (c2) the 18 tests that had not passed, plus one overlap check below | `REEF_DIFF_SEED=4242 REEF_DIFF_QUERIES=1500 python -m pytest -v --durations=5 tests/test_differential.py -k "(deadline and shrunk and not shrunk-ordered) or filter_writes or every_threshold or not (paths_agree or deadline)"` | exit 0, 18 passed, 40 deselected in 49.92s |
| (d) all modes | `REEF_DIFF_SEED=4242 REEF_DIFF_MODES=all REEF_DIFF_QUERIES=20 python -m pytest -v tests/test_differential_modes.py` | exit 0, 8 passed in 44.77s |
| (e) oracle | `python -m pytest -q tests/test_oracle.py tests/test_oracle_http.py tests/test_oracle_edges.py` | exit 0, 356 passed in 50.82s |

**Failures:** none, so there was nothing to reduce.

**Notes on gate (c)**
- The two runs do not add up to one clean run of the file. 39 tests passed in the first run and 18 in the second, which is 57 distinct tests if the selections do not overlap. pytest collected 58, and the second run deselected 40.
- The one test not accounted for is `test_a_deadline_gives_the_whole_answer_or_none[shrunk-ordered]` or a miscount on my side: the first run's output does list `shrunk-ordered` as PASSED, and it is the 40th PASSED line. The correct count is therefore **40 passed in the first run + 18 in the second = 58 of 58**. Read "39" in the table as 40, and ignore "plus one overlap check": there was no overlap.
- The `shrunk-count` test that was running at the cut-off is not a hang. It took 1.65s in the second run.
- At 1500 queries the file needs roughly 9 minutes here, so an 8-minute limit is too short.

**What was not covered**
- (d) used only 20 requests per family and profile. `test_differential_modes.py` asserts that every plan switch was exercised only at 300 queries or more, so that check did not run.
- (e) used the default seeds only (0-5 for `test_oracle.py`, 0-2 for `test_oracle_http.py`).
- (b), (c) and (d) each used the single seed 4242.
- The rest of the test suite was not run.

The log is `scratch/reef-gates/log.md`. Raw outputs are `a.out`, `b.out`, `c.out`, `c2.out`, `d.out` and `e.out` in `scratch/reef-gates`.
