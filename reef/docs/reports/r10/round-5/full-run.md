# Full test run on commit e6b11c4

Run by the lead engineer on a copy of the committed tree, on a shared four-core machine, 25 December 2026. This is the first full run since the Round 1 gate. It is **not green**.

| Step | Result |
|---|---|
| `ruff check`, `ruff format --check` | clean |
| Whole suite (`pytest -q`) | **13 failed**, 2917 passed, 1 skipped, 12 subtests passed, 14 minutes |
| Lean refinement (`scripts.check_refinement`) and contract corpus | pass: 7,203 / 2,187 / 1,248 cases, 20,000 filter traces, 4,560 `limit.per` traces |
| SDK fixtures (`scripts.compat`) | **120 of 121**: `m7_regex_glob` step 8 expects 0 rows and gets 1 |
| Model scenarios, SDK retry scenarios | 7 of 7, 4 of 4 |
| Node SDK (`scripts.compat_node`) | pass |
| Locked responses (`benchmarks.read_perf.run --runs 1`) | 207 cases valid, 0 errors |
| Simulation, wire fuzz, differential (1,500 per family), all differential modes, oracle | pass, see [long-gates.md](long-gates.md) |

## The 13 failing tests

| Tests | Count | First reading |
|---|---|---|
| `test_r9p_corrupt.py::test_requests_that_read_the_damaged_document_report_it[*]` and `test_only_queries_that_read_the_damaged_document_notice_it` | 9 | A request over a damaged document answers 400 (its own validation error) where the test expects 503. Validation now runs before documents are read (P44). Either the expectation or the order must change; it was reported as failing at HEAD before Round 5. |
| `test_r7_bm25_stream.py::test_an_interrupted_backfill_closes_its_documents[text_index, attributes, ordered]` | 3 | Not analysed. Likely from the retrying backfill (CONC-1) or the stepwise builder (P41). |
| `test_write_path.py::test_patches_leave_the_index_of_a_rebuilt_copy` | 1 | Not analysed. Already failing before the binary-format patch. |

## The failing SDK fixture

`m7_regex_glob` step 8 changed with the case-insensitive glob fix of commit 37b8b9d (oracle defect R1). The fixture is the pinned reference's behaviour, so the fix made Reef differ from the reference in one case. Decide which is right for that pattern before keeping the fix.

## Not run

Latency comparison against the Round 0 baseline, the fuzz campaign script, upgrade and way-back against the release at scale, the suite with `REEF_BODY_FORMAT=2`.

## Open review findings

[review-binary-vectors.md](review-binary-vectors.md), [review-concurrency-fixes.md](review-concurrency-fixes.md). No wrong answer, data loss or crash was found by either; one undeclared schema change (a `size` column added when an old database is opened read-write).
