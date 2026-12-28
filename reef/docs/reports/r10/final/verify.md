# The complete verification of the final commit

25 December 2026, Reef commit `f63121a`, from a clean export of the commit. Python 3.12, Ruff 0.17.7, Lean 4.8.0, Node 22, k6 1.3.0, Blowfish `937ca88`.

**Result.** Every step passes. No product failure was found. Other checks used the same four-core machine, so no time on this page is a speed measurement.

## The Python environment

`python -m pip install -r requirements-dev.txt` changed one package: `turbopuffer` from 3.2.2 to 3.5.0. `pip check` finds no broken requirement.

## `scripts/verify.sh`

```sh
OPENBLAS_NUM_THREADS=1 PYTHON=python \
REEF_TEST_SEEDS=$(seq -s, 0 31) REEF_TEST_STEPS=512 \
REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000 \
scripts/verify.sh <blowfish checkout>
```

One command, exit code 0, 25 min 26 s.

| Step | Result | Count |
| --- | --- | --- |
| `ruff check .` | pass | no finding |
| `ruff format --check .` | pass | 267 files |
| `python -m pytest -q` | pass | 2,965 passed, 1 skipped, 12 subtests passed (24 min 13 s) |
| Lean and SQLite | pass | 7,203 traces |
| Lean and the Python query gate | pass | 2,187 traces |
| Lean and the Python aggregate evaluator | pass | 1,248 cases |
| Lean and the index read paths | pass | 20,000 filter traces |
| Lean and the deepening of `limit.per` | pass | 4,560 traces |
| Theorems of `WorkerStep.lean` and `ArrivalOrder.lean` | pass | 2 files |
| Exported contract equals `proofs/contract-v1.jsonl.gz` | pass | 10,638 lines, byte for byte |
| Python SDK 3.5.0, fixtures | pass | 121 of 121 |
| Python SDK 3.5.0, models | pass | 7 of 7 in both runs |
| Python SDK 3.5.0, retries | pass | 4 of 4 |
| TypeScript SDK 2.16.0, smoke tests | pass | 2 of 2 |

The test suite includes the state-machine simulation with 32 seeds of 512 steps and the wire fuzz test with seed 82 and 3,000 steps.

The skipped test is the replay test in `tests/test_sequence_fuzz.py`. It runs only when `REEF_SEQ_REPLAY` names a saved sequence. The suite ran without `-rs`, so the reason comes from a separate run of that test.

## Locked responses

`python -m benchmarks.read_perf.run --runs 1 --out <directory>`, with k6 on `PATH`: exit code 0.

- 207 of 207 responses equal `benchmarks/read_perf/responses.json`.
- The k6 run is valid: 649 requests, 0 errors, 0 dropped. Its latencies are not reported here.

A first attempt stopped after the 207 cases had passed, because `PATH` did not contain the k6 program. That was a mistake in the setup of the check, not a failure of Reef.

## Not run

Every check planned for this page ran.
