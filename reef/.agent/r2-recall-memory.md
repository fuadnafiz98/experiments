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

