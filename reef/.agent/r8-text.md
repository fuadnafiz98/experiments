# r8-text: multi-term BM25 over the posting budget

Env: venv, OPENBLAS_NUM_THREADS=1, Python 3.12.3, numpy 2.3.5, SQLite 3.45.1. Corpus: the r7 50,000-document database (copy).

## Finding before any change: the premise about addition is wrong
`_bm25` uses the builtin `sum()`. Since Python 3.12, `sum()` over floats is NOT plain left-to-right addition; it uses
Neumaier compensated summation (`sum([0.1]*10) == 1.0`, while the `+` chain gives 0.9999999999999999). A vectorised kernel
that does `scores += contribution` is therefore not bit-identical. The kernel must carry the compensation term.

## Baseline cc982be (in-process TestClient, one process, p50 of 20, ms)
single t0 56.7 | t0 t3000 168.3 | t0 t1 222.4 | five terms 292.0 | t0 t1 limit 1000 348.3 | t0 t1 offset 5000 842.1
| t20 t30 (under budget) 25.1 | t20 (under budget) 19.5 | t0 t1 + cat Eq (20%) 69.3 | t0 + cat Eq 51.6 | t0 t1 + tag Eq (0.2%) 19.1
| ANN alone 271.3 | hybrid ANN + (t0 t3000) RRF 444.8

## Change 1 (reef/ranking.py, reef/text_index.py): vectorised union
`BM25Union`, `_bm25_weights` (shared with `_bm25`), `_bm25_contributions`; `_posting_batches`, `_union_winners`,
`_words_by_slot`, `_over_budget`; old merge moved unchanged into `_merged_winners`. First run: all 13 shape bodies identical to
base including billing; two-term 168 -> 61, two common 222 -> 114, five 292 -> 192, hybrid 445 -> 281.

## Tests: tests/test_r8t_bm25_union.py (17). Edited: tests/test_r7_bm25_stream.py (forced legacy stream now also sets
MAX_UNION_POSTINGS=0; its two-term trick would otherwise reach the new union instead of the per-document merge it must compare to).
13 mutations each fail >=1 test: reversed term order, plain addition without compensation, swapped Neumaier branch, `>` threshold,
untyped id tie-break, cut before sorting ties, cap ignored, cap off by one, budget off by one, filter dropped, winner words lost,
no finite check, no deadline check.
(Reversed order first SURVIVED: with compensated summation real scores practically never depend on order. Added a test feeding
adversarial contributions to the kernel; it now fails.)

## Cap MAX_UNION_POSTINGS = 500,000
Peak RSS growth at 1,000,000 postings: uuid ids 217 MiB (all documents distinct) / 169 (all shared), uint 189 / 136; the merge needs
about 2 MiB. 8 executing queries at 1M would be 1.7 GB, so the cap is 500k (~110 MB each), not "a few million".
Time at 1M postings: 1.1-1.4 s union vs 1.7-4.2 s merge. String/uuid ids use the same dict path (C-level map(dict.setdefault), about
0.1-0.2 us per posting), so there is no uint-only restriction.

## Equivalence driver (copies in scratch; generator extended with 2-8 Zipf terms, k1/b/k3 schemas, hybrid/RRF, budget 300)
fixed 815 queries and fixed3 85: cross 0, internal 0 (union taken 291 + 33 times). Random runs: below.

## Suites (tree includes the other agent's uncommitted edits)
pytest -q: 1011 passed, 12 subtests. Wire fuzz seed 82 / 3000 steps: passed.
Random equivalence: seed 1, 2,000 queries: cross 0, internal 0, union taken 1,670 times (all multi-term). Seed 3, 700 filter-heavy
queries: 0/0, union 926 times, 401 filtered.
Seed 2, 1,500 queries: cross 0, internal 0, union 1,209 times (1,203 multi-term). Total 5,100 queries, zero mismatches.

## Before/after: 5 alternations of fresh processes, median of p50 of 20 (ms); "after" = cc982be + only my two files
single 69.0 -> 48.8 | t0 t3000 198.6 -> 66.9 | t0 t1 256.7 -> 112.8 | five 439.5 -> 196.5 | t0 t1 limit 1000 406.0 -> 231.1
| offset 5000 1034.0 -> 768.8 | under budget t20 t30 28.7 -> 27.7, t20 19.7 -> 18.0 | t0 t1 + cat 74.7 -> 50.2 | t0 + cat 55.2 -> 31.7
| t0 t1 + tag 21.7 -> 20.8 | ANN 319.3 -> 305.4 | hybrid 517.3 -> 373.0. Bodies (with billing) identical in all shapes and rounds.

## Change 2: VECTOR_BATCH 8192 -> 512 (also used by the single-term path)
In-app profiling: gc.disable saved 20-60 ms; fetchmany(8192) keeps >700 tuples alive and triggers collections over the app heap.
Two rounds (noisy box), 8192 / 600: t0 t1 154,128 / 98,94; five 188,188 / 162,154; single 52,49 / 45,43; rare 74,65 / 57,56.

## Final before/after with VECTOR_BATCH 512 (5 alternations, fresh processes, median of p50 of 20, ms; bodies and billing identical)
single 72.4 -> 45.4 | t0 t3000 212.2 -> 54.3 | t0 t1 272.0 -> 89.6 | five 333.0 -> 161.9 | limit 1000 367.9 -> 230.4 | offset 5000
1007.3 -> 701.3 (rest is fetching/decoding 5,010 documents) | t20 t30 32.6 -> 28.3 | t20 22.0 -> 21.2 | +cat 76.6 -> 55.6 | t0 +cat
54.2 -> 39.3 | +tag 22.1 -> 23.0 (not on this path, noise) | ANN 342.2 -> 302.4 (untouched, noise) | hybrid 524.7 -> 362.2 (ANN is the rest)
Final code re-verified: equivalence fixed 815 + seed 5 700 filter-heavy (union 862, filtered 415): 0/0; pytest 1037 passed; wire fuzz passed.
207-case lock: exit 0, 207 contract cases passed.
