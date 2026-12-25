# r6-engine report

Worktree: branch reef-read-performance-review, project dir reef/. Venv shared, `import reef` points into the worktree.
Env for all commands: OPENBLAS_NUM_THREADS=1, venv activated, cwd = project dir.

## E1 Test gaps (finding 4) - FIXED (tests only)

Reproduced the gap: with the committed tests (tests/test_count_read.py at HEAD + tests/test_index.py), mutation (a)
`payload_totals ... WHERE name=? OR 1=1` -> 40 passed; mutation (b) removing `and source.codec.cipher is None` -> 40 passed.
(BM25 mutations d1 `str(key)` tie key and d2 unstable `nsmallest(..., key=score)` were already caught by test_index.py.)

Finding while doing (b): the cipher exclusion is unreachable over HTTP. Encrypted namespaces are never indexed
(index.rebuild/clone/maintain skip `read_layout(...).encrypted`), so `source.indexed` is already False for them.
Forcing `index.indexed` True at HTTP level breaks `IndexedSource.count` (no index_meta row) before Count is reached.
So the (b) test has two parts: an HTTP part (encrypted Count, filtered Count and metadata equal REEF_INDEX=0 and the
plaintext size) and a direct `query.query(IndexedSource)` part with `source.indexed = True` forced, asserting n=3 and
examined/size = plaintext bytes. Only the second part can catch the mutation (defence in depth). Reviewer: decide whether
that forced-state test is acceptable.

Tests added:
- tests/test_count_read.py: helper `answers()` (status, aggregations, billed bytes, exhaustive_search_count with
  REEF_INDEX=1 and 0); `test_count_reads_only_its_own_namespace` (3 namespaces in one db: 2 rows, 5 rows of
  different sizes, emptied; Count + metadata); `test_encrypted_count_is_billed_by_plaintext`;
  `test_count_on_pinned_and_unindexed_namespaces` (REEF_INDEX 1/0, then pinned with count_all patched to fail);
  `test_mixed_and_filtered_counts_match_the_exhaustive_path` (Count+Sum, Count+field Count, 2 filtered Counts,
  multi-query) vs REEF_INDEX=0.
- tests/test_bm25_page.py (new): uint and string ids 1..30, tier {7,14,21,28} "coral coral", 1..24 others "coral",
  25..30 no match. Pages top_k 3 (cut in top tier), top_k 6 (cut after 2 / after "10"), offset 11, offset 21, offset 40
  (empty). Each page: ids equal typed-id order, spy asserts bm25_page served it; equal to posting_budget=2 (spy asserts
  _stream) and to REEF_INDEX=0. Full rows incl. $dist compared.
No existing test edited.

Mutation results with new tests (scratch mutate.sh: copy file, replace once, pytest, restore; diff -q vs backup clean after):
| mutation | before (HEAD tests) | after |
|---|---|---|
| (a) payload_totals `OR 1=1` | 40 passed (count_read+index) | FAIL test_count_reads_only_its_own_namespace, encrypted |
| (b) drop cipher exclusion | 40 passed | FAIL test_encrypted_count_is_billed_by_plaintext |
| (c) drop `isinstance(...) and source.indexed` | - | FAIL encrypted, pinned/unindexed, mixed (4 failed) |
| (d1) bm25_page tie key str(key) | caught by test_index | also FAIL test_bm25_page[uint] |
| (d2) nsmallest key=score only | caught by test_index | also FAIL test_bm25_page[string] |
| (d3) needed-1 | - | FAIL both test_bm25_page cases |
| (e) fast path for any aggregate_by w/o queries (filtered) | - | FAIL mixed/filtered + existing access test |
ruff check / format --check clean on both files. `pytest tests/test_count_read.py tests/test_bm25_page.py` -> 8 passed.

## E2 Count and the query deadline (finding 2) - FIXED (small; most of the finding did not reproduce as a defect)

Reproduced with scratch e2_repro.py (in-process TestClient, 40,000 docs, Count):
- timeout 0.02 s: REEF_INDEX=1 -> 200 in 11.3 ms; REEF_INDEX=0 -> 503 in 27 ms. timeout 0.2 s: 200 both (11.5 / 112 ms).
  The 200 is simply the statement finishing inside the deadline, not a missed deadline.
- Statement made to finish after the deadline (payload_totals patched to sleep 100 ms, timeout 50 ms) -> already 503 with
  the standard message on the unmodified commit: `query_deadline()` calls `check()` on exit (query.query,
  models.search and store.query_slot all wrap the request), so "after it returns" was already enforced.
- Deadline already expired before the statement (clock shifted inside _aggregate_spec) -> 503 but the SQL statement still
  ran once. This is the reproduced gap.
SQLite progress handler: not used anywhere in reef/ (grep set_progress_handler / progress_handler: none) -> not introduced.

Change: reef/source.py IndexedSource.count_all calls deadline.check() before and after payload_totals (docstring says
why). Client-visible: none (503 either way); the statement is no longer run after expiry.
README.md (REEF_QUERY_TIMEOUT_SECONDS bullet, configuration section): added "A single SQL statement, such as the one that
answers an unfiltered Count, is not interrupted mid-flight; the deadline is checked before it starts and after it returns."
(The admission bullet already said "Individual SQLite, NumPy and model calls can run until they return.")

Test: tests/test_count_read.py::test_count_statement_honours_the_query_deadline[before|during], deterministic: fake
`deadline.monotonic`, timeout 5 s, clock jumped by 10 s either inside _aggregate_spec (before) or inside payload_totals
(during). Asserts 503, the timeout message, and statements run = 0 (before) / 1 (during).
Before the fix: [during] passed, [before] failed (statement ran: `assert 1 == False`). After: 8 passed in test_count_read.py.
Note: the explicit post-statement check() is redundant with the context-exit check; kept so the fast path is
self-contained. Removing it does not fail any test (the during case is still caught by the exit check).
ruff check / format --check clean for reef/source.py and tests/test_count_read.py.

## E3 Invalid query scans the namespace before 400 (finding 8, pre-existing) - FIXED (partially, by design)

Reproduced (scratch e3_repro.py, in-process TestClient, 3,000 docs, Store.scan/Store.documents instrumented):
`{"rank_by":["id","asc"],"top_k":-1}` -> 400 "limit must be an integer from 1 to 10000" after Store.scan read 3,000 rows,
on both REEF_INDEX=1 (IndexedSource.select falls back to all()) and REEF_INDEX=0 (rows loaded in api before the query).
"Twice" did NOT reproduce in-process: exactly one scan per request on both paths (perhaps a client retry at HTTP level in r5).

Analysis of error precedence in query._single: [field/metric/xor/rank_by checks] -> source.select -> compile_filter +
row-by-row filter evaluation -> _parse_limit -> aggregate/projection/group checks -> rank(). IndexedSource.select can
only raise compile_filter's own error (attributes.filter_keys compiles first); text_index.select and ann.select turn
ValueError into fallback "to preserve the engine's validation order". Filter evaluation per row can raise ValueError
("Incompatible values for ...") depending on data, so hoisting _parse_limit above it would reorder errors.
Fix (reef/query.py, 4 lines): when `filters` is absent (None/missing), call `_parse_limit(body, schema, required=ranked)`
once before `source.select`; the original call stays where it was (same inputs -> same result). With no filters nothing
between the two positions can raise, so the winning error is unchanged. Filtered requests keep the old order.
Not fixed (would need moving more validation = larger refactor): unfiltered invalid aggregation offset/projection/group_by,
invalid include/compute attributes, rank_by expression errors, multi-query (subquery 2 limit after subquery 1 scan),
RRF options, and every REEF_INDEX=0 / pinned request (rows are loaded in api before validation).
Side effect: an unfiltered invalid-limit query that previously hit the deadline during the scan (503) now gets the 400.

Proof of byte-identical errors:
- scratch e3_compare.py: 117 bodies (16 invalid aggregate_by specs from r5 equiv_driver, each also with top_k 0, plus
  limit/top_k/offset/per variants, BM25/ANN/kNN/order ranks, multi-error combos with filters, group_by, projections,
  compute_attributes, multi-query, RRF, consistency, vector_encoding) x REEF_INDEX 1 and 0 against `git archive HEAD`
  (before) and the worktree (after). 226 invalid responses (224x400, 2x422): 0 status/body differences. The only
  differences are timing fields of the 8 valid (200) controls.
- Docs read on invalid requests, REEF_INDEX=1: 83 of 113 scanned (249,000 rows) before -> 22 (66,000 rows) after.
  REEF_INDEX=0: 113 -> 113 (unchanged, as expected).
- `REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000 python -m pytest -q tests/test_wire_fuzz.py` -> 1 passed (12.4 s).
Test: tests/test_query_validation.py::test_invalid_limit_is_rejected_before_documents_are_read (order, BM25 and ANN ranks
with top_k -1 and Count with limit 0 -> 400 with no Store.scan; filtered request still reports the filter error first).
Without the fix it fails (mutation run). ruff clean.

## E4 ANN median +0.7 ms (finding 3) - NOT REPRODUCED in-process, no change

Method (about 15 min): archived 80231e2 and c3fd98b reef/ into scratch e4/<sha>. scratch e4_bench.py builds the same
data as benchmarks/read_perf/run.py (12 namespaces x 1,400 docs, 64-dim vectors, cosine) once per checkout, warms with
60 queries, then times 500 ANN requests (top_k 5, include title) through the in-process TestClient; median per run.
Alternated base/candidate for 12 rounds (rounds 1-6 base first, 7-12 candidate first), one process per run.
Run medians (ms), base vs candidate: see scratch e4_results.txt. Median of run medians 7.44 vs 7.82, mean 7.83 vs 8.05,
paired candidate-minus-base differences
[-0.02, 1.1, -0.24, 0.85, -0.5, 0.02, 1.6, 0.09, 0.17, -0.34, 0.21, -0.22]: median 0.05 ms, sd 0.64 ms, candidate slower in 7/12.
Run-to-run drift on this host (about 6.6 to 9.8 ms) is larger than the effect being looked for, so timing alone is
inconclusive; I therefore also counted work deterministically.
Deterministic check (scratch e4_calls.py, cProfile over 100 ANN requests): every reef function on the request path has
identical call counts in both versions (110 functions, `diff` empty apart from the total line); total Python calls
922,947 vs 923,134 (+1.9 calls/request, outside reef, sub-microsecond). The new Count guard is
`core.keys() == {"aggregate_by"}`, which is False for ANN and short-circuits before the isinstance/_aggregate_spec part:
53 ns per request (python -m timeit). The heapq import and the payload_totals refactor are import-time / metadata-only.
git diff 80231e2 c3fd98b -- reef/reef touches nothing else on the ANN path (text_index._select_keys raises _Fallback for
a non-BM25 rank before reaching the changed lines).
Conclusion: no in-process per-request cost exists; the HTTP-level p50 shift is therefore most likely load mix /
queueing (Count and BM25 now finish much faster, changing how ANN requests interleave), not ANN code. Not proven.
Nothing changed.

## Verification

- `ruff check reef tests` / `ruff format --check reef tests`: clean. Full `python -m pytest -q` (default seeds): 978 passed, 12 subtests.
- `scripts/verify.sh` as given FAILS at its first step, `ruff check .`, on files I do not own and did not touch:
  docs/history/reports/r5/gate_sim.py and docs/history/reports/r5/perf_analyze.py (6 errors: unused imports, E731), committed in the
  review commit f4e93fc. Not fixed (docs/ is out of my scope) - the planner must fix or exclude them.
  To get the remaining numbers I ran a scratch copy of verify.sh identical except `cd` to the project and
  `--exclude docs/reports` on the two ruff lines (scratch verify_nodocs.sh). Results below.
- Other agents' uncommitted changes are present in the worktree (benchmarks/read_perf/compare.py, run.py, gate_sim.py,
  srv.log); not mine.
- verify (scratch copy, REEF_TEST_SEEDS=0..31, REEF_TEST_STEPS=512, REEF_WIRE_SEED=82, REEF_WIRE_STEPS=3000, blowfish
  reference given): exit 0. ruff clean (133 files formatted, docs/reports excluded); pytest 1007 passed, 12 subtests
  (998 before + 9 new); contract export matches proofs; Lean/SQLite 7,203 traces, Lean/query gate 2,187, Lean/aggregate
  1,248; Python SDK compat 121/121; models 7/7; sdk-retry 4/4; TypeScript/Node checks 141 PASS lines, 0 FAIL.
