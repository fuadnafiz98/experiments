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

