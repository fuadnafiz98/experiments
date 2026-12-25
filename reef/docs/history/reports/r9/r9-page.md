# r9-page report
Corpus: the r8 shapes database (50,000 docs x 384-d f32), copy in scratch. In-process TestClient, OPENBLAS_NUM_THREADS=1.
## Baseline 6eee885 (p50 of 6, ms)
two terms offset 5000: 685 | same, all attributes 644 | one term offset 5000 574 | two terms limit 1000: ids 194, text 200, all 344
| two terms limit 10: 88 | +cat Eq offset 5000 619 | ANN offset 5000 916 | order-by offset 5000 407 | RRF 2x1000 399
Profile of the first: json raw_decode 0.38 of 0.65 s. 5,010 docs: full decode 440 ms, decode without vectors 18, bodies 39, lengths (batched) 14.
## Item A (text_index._stubs/select, IndexedSource.bill/fetch(unread)/complete), 3 alternations, median of p50, base -> tree, ms
two terms offset 5000: 777-859 -> 125-130 (all attributes 605-846 -> 129-135) | one term 711 -> 121 | limit 1000 ids 194 -> 116, text 210 -> 134,
all 359 -> 344 | limit 10: 106 -> 92 | +cat offset 5000: 696 -> 128 | ANN/order-by/RRF 2x1000 unchanged. Bodies and billing hashes identical.
Tests: tests/test_r9p_pages.py. Measured/diffed on a private copy (6eee885 + only my edits) because the shared tree changes meanwhile.
## Item B (query._single): plan before source.select when filters.candidate_safe; Item C: tests/test_r9p_corrupt.py
Differential seed 1, 1,500 queries x 5 settings: cross 0, internal 0; stubs 574, light fetches 743 (counts over the run).
Known difference, damaged storage only: invalid plan + unfailing filter 503 (sealed) / parse error (plain) -> the plan's 400; BM25 page whose
damaged document lies before the offset 400 -> 200. Damaged plain JSON answers 400 with the parser's message (was so before).
Differential seeds 1-3 (3,900 queries x 5 settings: caps 5/1024/3, posting budgets 20,000/60, union cap 0, REEF_INDEX=0) vs 6eee885: cross 0, internal 0.
Invalid matrix (37 filters x 18 plans x 23 ranks, plus multi and v1; 78,396 requests, 8 namespace/setting pairs): 0 differences.
Rejected requests that read documents, before -> after: plain 7,115 -> 3,705 of 16,765; REEF_INDEX=0 7,297 -> 3,700 of 16,779; cold pin 7,320 -> 3,719
of 16,778; sharded 2,492 -> 1,399 of 5,252 (idx 0), 2,312 -> 1,368 (idx 1); sealed 2,513 -> 1,417 (idx 1), 2,471 -> 1,407 (idx 0); empty 2,224 -> 1,331.
What still reads: rank and compute errors, filters a document can fail, a valid subquery before the invalid one.
Seed 4 (1,300 x 5): cross 0. Full suite on the shared tree: 1123 passed, 2 failed: test_write_path::test_ids_of_another_type_do_not_match (reef/ordered.py, not mine,
in flight) and one of my corruption tests, whose filtered count the new ordered index now answers without reading; it uses a token filter instead.
