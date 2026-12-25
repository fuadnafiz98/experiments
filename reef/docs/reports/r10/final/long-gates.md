# Long checks on the final commit

25 December 2026, Reef commit `f63121a` (exported copy, no product code changed), Python 3.12.3, SQLite 3.45.1, `OPENBLAS_NUM_THREADS=1`. The machine was shared with three other agents: no time here is a speed measurement.

**Result: not green.** Two defects in the product, neither a wrong row or lost data. The sequence and concurrency fuzzers and the campaign fail on every fresh seed. The evidence points to the tests, not the product: they do not know the background worker and the build of text options beside the old ones.

| # | Check | Seeds | Size | Result |
| --- | --- | --- | --- | --- |
| 1 | Old against new, `tests/test_differential.py` | 9137 | 5,000 per family and profile (130,000 requests) | pass, 58 of 58 tests |
| 1 | the same | 9421 | 1,500 (39,000 requests) | pass, 58 of 58 |
| 1 | the same | 9803 | 1,000, then requests 1,000 to 1,499 of the path comparison by a script (39,000 requests) | **57 of 58**: defect 2. Path comparison: no difference |
| 1 | the same, first a trial of the run time | 9001 | 300 (7,800 requests) | **57 of 58**: defect 1 |
| 2 | All harness modes, `tests/test_differential_modes.py` | 1 (default) | `REEF_DIFF_MODES=all`, 300 | pass, 12 of 12 |
| 3 | `scripts/fuzz_campaign.sh 9701 2` | 9701, 9702 | shortened, see below | **4 of 8 runs fail** (sequence and concurrency, both seeds); wire and simulation pass |
| 4 | Oracle, `tests/test_oracle*.py` | 0, 1, 2 (default) | default | pass, 374 of 374 |
| 5 | `tests/test_sequence_fuzz.py` | 9511, 9512 | 1,000 requests each | **both seeds fail** |
| 5 | `tests/test_concurrency_fuzz.py` | 9611, 9612 | 10 rounds, 80 steps | **both tests with seeds fail on both seeds**; the planted fault is found |

## Defect 1: an invalid filter in a score formula answers 500 instead of 400

    REEF_DIFF_SEED=9001 REEF_DIFF_QUERIES=300 python -m pytest -q "tests/test_differential.py::test_paths_agree[default-formula]"

Request 197, reproduced on its own. On an indexed namespace whose attributes `body` and `words` have full-text search:

    {"rank_by": ["Sum", [["body", "BM25", "o"], ["words", "ContainsAllTokens"]]], "top_k": 5}

* Without the index (`REEF_INDEX=0`) and in release `08db7a8`: 400, "Invalid logical filter". At `f63121a` with the index: an unhandled `IndexError`, which is a 500. So it is a regression against the release.
* Cause: `text_index._matching_ids` hands the clause to `source._predicate`, which calls `attributes.many_operands` before `predicate.compile` validates the filter. `many_operands` expects a valid filter and reads `node[2]`.
* Also with `["And", [["words", "ContainsAllTokens", "o"], []]]` or `["x"]` as a member of the `And`. Valid formulas are not affected.
* Rare in generated requests: 1 in 4,000 formula requests of seed 9001, none in the 16,000 of seeds 9137, 9421 and 9803. With that one passed over, the other 3,999 agree.

## Defect 2: a query out of time can answer "Storage unavailable"

    REEF_DIFF_SEED=9803 REEF_DIFF_QUERIES=1000 python -m pytest -q tests/test_differential.py

Test `test_a_deadline_gives_the_whole_answer_or_none[default-multi]`, request 26, limit 3 ms. The answer was 503 as it should be, but with the text "Storage unavailable" and a storage error in the log instead of the text about the time limit: `OperationalError: vtable constructor failed: json_each`.

* Seen once. Two repetitions of that test alone passed, so it depends on timing.
* Probable cause, from reading the code: `deadline.interruptible` translates only the error code `SQLITE_INTERRUPT`. An interrupt while SQLite sets up `json_each` seems to come back under another code. A short direct attempt to provoke that in SQLite did not succeed.
* Effect: no wrong answer, but a misleading text and a false storage error in the log.

## The failures of the two fuzzers

**Sequences** (9511, 9512, 9701, 9702).

    REEF_SEQ_SEED=9511,9512 REEF_SEQ_STEPS=1000 python -m pytest -q -s tests/test_sequence_fuzz.py

"a write to another namespace changed table ivf" (9511, 9512, 9702) or "a read changed table ivf" (9701). Smallest case: write 16 rows with a vector to `n0`, then one row to `n1`. The background worker assigns the vectors of `n0` to clusters while the test compares the tables. In a copy of the test that waits for the worker before each comparison, all four seeds pass with 1,000 requests each.

**Concurrency** (9611, 9612, 9701, 9702).

    REEF_CONC_SEED=9611,9612 REEF_CONC_ROUNDS=10 REEF_CONC_STEPS=80 python -m pytest -q -s tests/test_concurrency_fuzz.py

"an answer of no committed state" and "a snapshot answers from another state": in the cases looked at, the BM25 scores differ. Smallest case: documents with `title`, then `{"schema": {"title": {"full_text_search": {"b": 0.0}}}}`, then a BM25 query. Queries follow the old options until the new postings are complete, as `COMPATIBILITY.md` says (P42). The test records the options inside the write, before the new ones take over, and expects those for ever. In the smallest case the expected score is that of the old `b` and the answer that of the new one.

Checked with changed copies of the test, 10 rounds of 80 steps:

* Without changes of the text options, seeds 9611, 9612 and 9701 pass.
* With the changes, and a score accepted under any one of the options that the test uses, no answer is wrong on the four seeds. The held-snapshot test, given the options its transaction sees, passes on all four.
* That second copy still failed on seed 9611 in 3 of 4 runs with "database files left open" or "open transactions at the end". The test does not wait for the background worker before it counts them. With that wait it passed 2 of 2 runs.

The changed copies are weaker than a repaired test: the first leaves changes of options out, and the second would miss an answer under options that were never in force. So these results make a product fault unlikely but do not exclude one. As they stand, the two fuzzers cannot serve as a check before the merge.

## Shorter than planned

* 20,000 requests per family were planned for check 1 and do not fit the hour. Neither do 5,000 on three seeds: seed 9137 alone took 41 minutes. For 9803 the deadline and filter-write tests ran at the size for 1,000.
* The script has no short setting of its own, so these were chosen: `CAMPAIGN_SEQUENCE_STEPS=600 CAMPAIGN_CONCURRENCY_ROUNDS=6 CAMPAIGN_WIRE_STEPS=2000 CAMPAIGN_SIMULATION_STEPS=512 CAMPAIGN_RUN_SECONDS=600`, two seeds instead of eight. The defaults are 4,000, 40, 10,000 and 4,096.
* A failing test stops at its first failure, so the sequence and concurrency runs did fewer requests than their size says.
* Not run: the modes with a fresh seed, the oracle with more seeds, the campaign at full length.
