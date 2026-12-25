# r2 recall and memory work (ann.py, ivf.py, source.py, recall.py)

Baseline: HEAD 484a94d, clean tree at start. Host: 4 cores, 15 GB RAM free.

## Item 1: exact answers for small namespaces (done)

Measured (same host, `python -m benchmarks.run --docs 10000 --dims 384 --queries 50 --counts knn=20 --seed 0 --corpus gaussian --only ann,knn,ann_filter_cat,ann_filter_tenant,ann_filter_score --workdir /dev/shm`, OPENBLAS_NUM_THREADS=1). Before = HEAD 484a94d (scratch file), after = `benchmarks/results/r3-gaussian-10k.json` (the after run also includes the batched scan of item 3).

| workload | before p50 ms | before recall@10 / @100 | after p50 ms | after recall@10 / @100 |
| --- | ---: | --- | ---: | --- |
| ann top10 | 37.8 | 0.448 / 0.417 | 49.9 | 1.000 / 1.000 |
| ann top100 | 52.2 | | 58.4 | |
| knn top10 | 53.3 | 1.0 | 49.5 | 1.0 |
| ann_filter_score (~50%) | 62.1 | 0.474 / 0.406 | 74.1 | 1.000 / 1.000 |
| ann_filter_cat (~5%) | 56.1 | 1.0 | 55.1 | 1.0 |
| ann_filter_tenant | 14.4 | 1.0 | 14.4 | 1.0 |

ANN at 10k now costs about what kNN costs (+12 ms p50 over old approximate ANN) and is exact.

Changed: `reef/reef/ann.py`: `probe_override()` (factored out of `probes()`, same parsing: unset or malformed means no override), `exact_below()` (env_int `REEF_ANN_EXACT_BELOW`, default `DEFAULT_EXACT_BELOW = 20_000`, 0 disables), `small_column(db, name, col)` (uses `ivf.stored_count`), and `select()` uses `exact = planned.exact or small_column(...)`. REEF_ANN_PROBES, when set to a count or `all`, disables the rule (keeps "PROBES overrides everything"). Response shape unchanged (same engine call; test compares key sets and full JSON with kNN).
README: one settings row `REEF_ANN_EXACT_BELOW` (minimal edit outside my files).

Tests (`tests/test_recall_memory.py`): `test_small_column_ann_is_exact` (ANN JSON identical to kNN JSON incl. $dist, every vector scored; fails at HEAD), `test_disabled_or_overridden_exact_answer_probes` x3 (`REEF_ANN_EXACT_BELOW=0`, `=1999` with 2000 rows, `REEF_ANN_PROBES=1`: approximate, differs from kNN), `test_malformed_exact_below_names_the_setting` (fails at HEAD).
Edited existing test: `tests/test_index.py::test_recall_and_probe_budget` now sets `REEF_ANN_EXACT_BELOW=0` (it has exactly 20,000 rows and measures the probe budget; otherwise examined=1.0). Assertions unchanged.

Doubt: the setting is read per query (env_int each call) like REEF_ANN_PROBES; a malformed value therefore fails the query with a ValueError naming it rather than failing at startup (startup validation lives in api.py, not my file).

## Item 4: deadline checks in the index paths (done; written before item 2/3 sections because it finished first)

Reproduced by reading and by tests at HEAD: `Candidates._load` (exact scan, generation 0, every probed cluster, `expand`) never called `deadline.check()`; the unfiltered ANN path therefore ran the whole load past the deadline, and the filtered walk relied only on the per-row filter guard (it fetched and decoded a whole chunk, up to `filter_budget` rows, without checking).

Changed (`reef/reef/ann.py`): `Candidates._scored` calls `check()` before each batch of `SCAN_BATCH_ROWS` sidecar rows (covers exact scans, generation 0, first probes and every expansion); `_walk` calls `check()` before each payload fetch batch.

Tests: `test_exact_scan_stops_at_an_expired_deadline` (kNN, small-column ANN, and IVF ANN with `REEF_ANN_PROBES=all`, under `query_deadline(1e-9)`: QueryTimeout before any batch is scored; fails at HEAD), `test_filtered_walk_stops_between_fetch_batches` (deadline expires inside the first fetch, which returns no rows so the filter guard never runs; the walk must stop before the second fetch; fails at HEAD because HEAD never raises). No sleeps, no wall-clock assertions: the deadline is expired by setting the context variable.

Doubt: the filtered-walk test simulates a slow fetch by returning no rows; it is white-box (sets `deadline._deadline`).

## Item 2: default recall above REEF_ANN_EXACT_BELOW (done; harness confirmation run below)

Measured: in-process sweep (no HTTP) over the benchmark gaussian corpus, 100,000 x 384, seed 0, 40 queries (`Corpus.query_vectors`), ground truth `benchmarks.generate.ground_truth`, OPENBLAS_NUM_THREADS=1, DB on /dev/shm, 15 GB free. Saved as `benchmarks/results/r3-gaussian-100k-sweep.json` (the script was a scratch file; its method is in the JSON description). The column had two live generations of about 330 clusters, so "probes=N" loads about N/330 of the column.

| setting | top_k | share of column loaded | recall | min | share of queries < 0.9 | p50 ms |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| kNN (exact scan) | 10 | 1.000 | 1.000 | 1.00 | 0.00 | 388 |
| kNN (exact scan) | 100 | 1.000 | 1.000 | 1.00 | 0.00 | 389 |
| old default (32 probes) | 10 | 0.104 | 0.297 | 0.10 | 1.00 | 165 |
| old default (32 probes) | 100 | 0.104 | 0.249 | 0.14 | 1.00 | 194 |
| probes=64 | 10 | 0.194 | 0.420 | 0.10 | 1.00 | 333 |
| probes=128 | 10 | 0.388 | 0.637 | 0.30 | 0.95 | 649 |
| probes=192 | 10 | 0.581 | 0.780 | 0.50 | 0.65 | 1,055 |
| probes=256 | 10 | 0.777 | 0.900 | 0.70 | 0.33 | 1,242 |
| probes=256 | 100 | 0.777 | 0.889 | 0.82 | 0.65 | 1,254 |
| probes=all | 10 | 1.000 | 1.000 | 1.00 | 0.00 | 1,549 |

Conclusion: recall@10 0.9 needs about 78% of the column, which costs 3.2x the exact scan; probing costs about 4x the exact scan per vector (key lookups through `ivf JOIN vectors` instead of a sequential read), so any probe set above about 25% of the column is slower than exact. Following the item's rule:

* `index_settings.probe_fraction` 0.08 -> 0.8 (reef/reef/config.py, one-line edit outside my files, with a comment); `min_probes` unchanged (32).
* `ann.EXACT_PROBE_FRACTION = 0.25` (break-even 388/1,587 ms = 0.245), explained in a comment with the numbers above.
* `ann.exact_planned(db, name, col)` replaces item 1's helper: REEF_ANN_PROBES set -> always probe; column <= REEF_ANN_EXACT_BELOW -> exact; newest generation's `probes(k) > EXACT_PROBE_FRACTION * k` -> exact; untrained column (no centroids; probing would load generation 0 = everything) -> exact.
* Consequence (important for the owner): with these defaults every default ANN query is exact at every size; IVF probing is used only when REEF_ANN_PROBES is set (or index_settings are lowered in code). On clustered data the old default was about 1.0 recall at about 10% of the column, which is now traded for exactness: ANN latency becomes kNN latency (about 0.4 s at 100k x 384 in process, about 4 s extrapolated at 1M). Filtered ANN also becomes exact (it walks the exact distance order), which settles item 6.
* README (outside my files, minimal): REEF_ANN_PROBES row default text, and the "ANN is approximate" paragraph under sizing rewritten to describe the new default. The "Memory" sizing row still describes the old exact-scan memory (fixed with item 3 numbers below).

Tests: `test_wide_default_probe_set_scans_exactly` (EXACT_BELOW=0, default probe rule: ANN JSON == kNN JSON, every vector scored; fails at HEAD), `test_narrow_probe_set_still_probes` (probe_fraction below the share: IVF used), `test_exact_plan_follows_the_column` (threshold, narrow probes, untrained column, PROBES override).
Edited existing test: `tests/test_index.py::test_recall_and_probe_budget` additionally sets `index.settings.probe_fraction = 0.08` (it checks IVF recall >= 0.9 with < 40% examined on clustered data; that is now an opt-in mode). Assertions unchanged.

Doubt: whether the owner prefers exact-by-default over a fast approximate default; the item's decision rule leads here. If not, lower `probe_fraction` (the exact switch then only triggers for wide probe sets) and keep REEF_ANN_EXACT_BELOW.

## Item 3: bounded memory for exact kNN (done)

Changed (`reef/reef/ann.py`): `SCAN_BATCH_ROWS = 8192`; `Candidates._scored(cursor)` reads a `(key, vec)` cursor with `fetchmany(SCAN_BATCH_ROWS)`, builds the float64 matrix and float64 distances per batch (same `dense_distances`, which is row by row, so per-row values are identical to the whole-matrix computation); `Candidates._load` accumulates keys and distances and, when `keep` is set, prunes after each batch with the new module function `nearest(keys, distances, count)` (the `count` nearest plus everything within `_margin(cutoff)`, in input order). `select()` passes `keep=needed` for unfiltered queries (exact scan, generation 0, probed clusters) and `keep=None` for the filtered walk, which keeps every key and float64 distance (about 100 bytes per row) but no matrix. The final unfiltered prune uses the same `nearest`. Why identical: the running cutoff is the true needed-th distance of everything seen so far (pruning never drops one of the needed nearest), it only decreases, and a dropped key is beyond the margin of a cutoff at least as large as the final one, so it would also be dropped by the final prune; kept keys stay in sidecar key order, so `fetch` and engine ranking see the same rows in the same order.

Measured: one kNN top_k=10 query on the 100k x 384 sweep database, fresh process, `resource.getrusage` and tracemalloc (`knnmem.py`, scratch; DB built by the sweep):

| | tracemalloc peak | maxrss after query (before: 48 MB) | 
| --- | ---: | ---: |
| HEAD, unfiltered | 753.7 MB | 845 MB |
| HEAD, filter `cat Lt 10` | 753.7 MB | 846 MB |
| after, unfiltered | 74.1 MB | 160 MB |
| after, filtered | 79.0 MB | 177 MB |

Harness at 100k (`benchmarks/results/r3-gaussian-100k.json` vs the earlier `r2-gaussian-100k.json`, same host type): server peak RSS after the kNN workload 872 MB -> 309 MB (the ingest peak; queries no longer raise it); kNN p50 477 -> 421 ms.

Tests: `test_batched_exact_scan_matches_the_full_scan` (3 kinds f16/f32/i8 x 2 metrics x 12 seeds x 15 random queries = 1,080 comparisons of the full JSON response, including $dist and tie order, IndexedSource vs ListSource; SCAN_BATCH_ROWS=5 so pruning runs many times; integer vector palettes of 3-12 distinct values plus zero vectors give heavy ties; kNN and ANN, offsets, Eq/In/Lt filters). Mutation check: replacing `nearest` with a strict top-count (no ties) makes it fail on the first seed. `test_nearest_keeps_ties_in_input_order`, `test_exact_scan_holds_one_batch_of_rows` (no `_matrix` call over 64 rows with SCAN_BATCH_ROWS=64).
README (outside my files, minimal): the "Memory" sizing row now describes per-query scan memory.

Doubt: 75 MB per concurrent scan at 384 dims is mostly the float64 batch and its temporaries; SCAN_BATCH_ROWS could be halved for less memory at slightly more Python overhead. Not tuned.

## Item 5: /_debug/recall without a whole-namespace decode (done)

Changed (`reef/reef/recall.py`): `evaluate()` decides `sidecar = indexed and column in index_meta.columns(...)` (indexed already excludes pinned namespaces, REEF_INDEX=0 and invalid indexes; encrypted namespaces are not indexed). On the sidecar path it never calls `store.documents`: `_sidecar_sample(db, name, num)` draws sample keys from the `ivf_keys` index and reads their float32 vectors from `vectors` (the request without rank_by samples column `SAMPLE_COLUMN = "vector"` as before); `_sidecar_truth(store, db, info, knn)` computes ground truth with `ann.select` on a kNN part (the bounded exact scan of item 3; never reads IVF clusters; fetches only the documents a filter or the result needs), then ranks those candidates with `query()` exactly as before. If that scan raises `ann.Fallback` (filter not candidate-safe, walk over `filter_budget`, non-finite distances) it decodes the namespace once and uses today's scan. Unindexed, pinned or encrypted namespaces, and columns that are not indexed, keep today's path unchanged. The rank_by validation moved before any work (same message). `_row_sample()` replaces the inline list. Response shape unchanged.

Measured (fresh process per call on the 100k x 384 sweep database, `recallmem.py` in scratch; maxrss before the call about 46 MB):

| request | HEAD maxrss / time | after maxrss / time |
| --- | --- | --- |
| num 10, top_k 10 | 2,216 MB / 32.2 s (avg_recall 0.35, old default probes) | 162 MB / 7.9 s (avg_recall 1.0, default ANN is now exact) |
| num 5, top_k 100, filter `cat Lt 10` | 1,918 MB / 16.5 s (0.222) | 173 MB / 5.0 s (1.0) |
| num 10, top_k 10, REEF_ANN_PROBES=32 | | 162 MB / 6.4 s (avg_recall 0.31: the measured side still differs) |

Tests: `test_indexed_recall_reads_no_documents_for_ground_truth` x3 (no filter, `cat Eq 2`, `cat Lt 3`; Store.scan never called; every returned ground-truth list equals today's exhaustive scan result; REEF_ANN_PROBES=1 keeps avg_recall < 1 except for the Eq filter, which the attribute postings answer exactly), `test_recall_with_rank_by_uses_the_sidecar`, `test_recall_falls_back_to_the_scan` x2 (REEF_INDEX=0; filter_budget=1 forcing Fallback; both scan and still match). The existing pins in tests/test_index.py (`test_indexed_recall_uses_the_index`: monkeypatched IndexedSource.select still gives 0.5 because ground truth calls `ann.select` directly, not `IndexedSource.select`; `test_recall_measures_the_index_without_filters`: recall < 1 with PROBES=1, no scans) and tests/test_contract.py pass without edits.

Doubt: sample query vectors are now the float32 sidecar values instead of the decoded document values (identical for f32 data sent as float32; f16/i8 values are exactly representable). `include_ground_truth.query_vector` therefore shows float32-rounded numbers for f32 columns written with float64 JSON values.

## Item 6: category-filtered ANN recall@100 at 100k (fixed by item 2's rule; no walk change)

Checked with the harness on the clustered corpus, the case of the review finding: `python -m benchmarks.run --docs 100000 --dims 384 --queries 50 --seed 0 --corpus clustered --only ann,ann_filter_cat --workdir /dev/shm`, saved as `benchmarks/results/r3-clustered-100k-cat.json`.

| workload (clustered, 100k) | earlier `single-100k.json` p50 / recall@10 / recall@100 | now p50 / recall@10 / recall@100 (min, share < 0.9) |
| --- | --- | --- |
| ann | 175 ms / 1.00 / 1.00 | 415 ms / 1.00 / 1.00 (1.00, 0.00) |
| ann_filter_cat (~5%) | 197 ms / 1.00 / 0.895 | 468 ms (top_k 100: 678 ms) / 1.00 / 1.00 (1.00, 0.00) |

Default filtered ANN now walks the exact distance order, so recall@100 is 1.0 on every query (also 1.0 on gaussian 100k in `r3-gaussian-100k.json`). The cost is latency on clustered data (2.4x for ann, where IVF was already exact enough). The filtered walk under REEF_ANN_PROBES still stops expanding once `needed` passing rows are found in the probed clusters; I did not change that, since setting REEF_ANN_PROBES is now an explicit request for approximate search.

## Final checks

* `ruff check .` clean; `ruff format .` 127 files unchanged.
* `python -m pytest -q` (whole suite, with the other agent's concurrent changes in the tree): 936 passed, 12 subtests passed in 64 s.
* `REEF_TEST_SEEDS=0,1,2,3,4,5,6,7 REEF_TEST_STEPS=256 python -m pytest -q tests/test_simulation.py`: 8 passed.
* `tests/test_recall_memory.py`: 24 tests; 19 fail against a HEAD copy (extracted with `git archive`, no git state touched); the 5 that pass at HEAD pin preserved behaviour (approximate probing when disabled or overridden, scan fallbacks).

Files I changed: reef/reef/ann.py, reef/reef/recall.py, tests/test_recall_memory.py (new), benchmarks/results/r3-gaussian-10k.json, r3-gaussian-100k.json, r3-gaussian-100k-sweep.json, r3-clustered-100k-cat.json (new). Minimal edits outside my files: reef/reef/config.py (`probe_fraction` 0.08 -> 0.8 with a comment), tests/test_index.py (`test_recall_and_probe_budget` sets `REEF_ANN_EXACT_BELOW=0` and `probe_fraction=0.08`), README.md (new `REEF_ANN_EXACT_BELOW` row, `REEF_ANN_PROBES` row default, the "ANN is approximate" paragraph and the "Memory" sizing row). Not changed: ivf.py, source.py, readers.py, index_meta.py; index format and SQL schema unchanged.

Follow-ups for whoever owns the docs: benchmarks/results/single-instance.md, HANDOFF.md ("Accuracy" bullet, remaining-work items 1, 3 and 6) and docs/history/REVIEW-2.md status lines still describe approximate default ANN and whole-column scans. A git-ignored note: one call `git stash push -- reef/ann.py` + `git stash pop` was run early by mistake to compare against HEAD; it touched only my own file and was restored immediately (stash list is empty again); later comparisons used `git archive` into scratch.

