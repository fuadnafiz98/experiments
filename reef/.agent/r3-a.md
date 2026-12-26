# Round 3, lane a: sparse vectors

Scratch files: r3/a in the scratchpad.

## Design (index.py and source.py are not in this lane, so nothing there is changed)

* `sparse_index.py`: `sparse_sets` (one row per namespace and attribute), `sparse_dims` (dimension names as numbers), `sparse_documents` (number, key, vector), `sparse_postings` (set, block of 4,096 documents, dimension, blob of places and half-precision weights).
* A set is trusted only while its `revision` equals `namespace_sizes.rev`, which triggers count for every build. So a write by an older release, a rebuild or a load that failed makes it untrusted, and it is built again in the background by the job of `builder.run_sets`. No new index format.
* A trigger on `index_meta` deletes the sets, so `index.drop` and `index.rebuild` clear them.
* Write hook in `store._persist`, copy and branch hook in `store.copy`, query hook in `query._single`.


Baseline on the code before the change (bench.py, 100,000 documents, 51 dimensions each, 30,000 different ones): writing 14.5 s, file 168.2 MB, query over all documents 2,674 ms (median of 9, minimum 2,241), all plans `scan`.
* Code of A1 and A2 written (sparse_index.py, hooks in builder, store, query, plan, ranking); tests in tests/test_r3a_sparse_index.py failed first with the module missing. Now debugging.

First version, same benchmark: query 47 ms median (34 minimum), writing 36.4 s, file 276.2 MB, background build of the old database 300 s. 36 own tests pass. Next: make writing and the build faster.
Second layout (blocks of 4,096 documents, one blob per dimension and block): query 26 ms, writing 29.0 s, file 227.7 MB, background build 57 s. Profiling the writes.
* Neighbouring tests pass except test_differential_modes[format2-shrunk] once (0 binary documents); looking whether it is this lane.
* That failure came only from two more random draws in the thresholds of tests/differential.py, which left the two worlds of this mode without documents; the constants are shrunk in the own test instead. Passes again.
* Models: refine_ranking_merge, RankingMerge.lean and refine_worker_builder pass (nothing in them had to change).
* Same machine, documents that are only a sparse vector: 30,000 in batches of 1,000 take 6.2 s instead of 3.0 s; 500 single writes 2.6 s instead of 1.7 s. Background build of 100,000 documents 61 s, 959 steps, write lock held 60 ms at most.
* Running the tests around query, store, builder, ranking and plan.

Final (same benchmark, two runs): query over all documents 26 and 34 ms (2,674 before), writing 29.0 and 31.1 s (14.5 before), file 228 MB (168 before).

## A1 index: DONE
## A2 query: DONE
Plain SparseKNN only. A formula around it (Sum, Max, Product, Saturate, Decay) still reads every document.
## A3 other sparse rows: DONE
No sparse row was partial or missing for another reason that Reef can fix: V53 (recall of a non-vector ranking) waits for the hosted behaviour. S87 was speed only. S142: see Needs.

## Needs
* README.md: the switch row `sparse-index`, `sparse-index` at the end of the path lists of `array-ranges`, `computed-page`, `float-equality` and `text-ranges`, and the path in the table of query plans. tests/test_switches_documented.py fails until then.
* index.py: `verify` should add `sparse_index.verify(store, db, name)`; `status` should say "updating" while `sparse_index.unfinished(db, name)`; `_backfill_one` should call `request_sets(db, name)` after `rebuild` of a small namespace.
* docs/API-MAP.md S87 and its list of gaps, S142; COMPATIBILITY.md, PERF.md, compatibility/README.md (S87), COMPAT-ROUNDS.md.
* tests/test_bm25_filtered.py::test_other_rankings_that_read_every_document_do_too fails with lane b's work in progress, not with this lane's.
