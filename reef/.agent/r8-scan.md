# r8-scan report
Env: OPENBLAS_NUM_THREADS=1, Python 3.12 venv, package confirmed in the scan worktree, 4 vCPU shared machine.
Corpus: 50,000 docs, 384-d f32 vectors plus text/cat/tag/user/price/score (scratch seed.py), 386,660,949 body bytes.
## Baseline at cc982be (TestClient, full response, median of 2)
| shape | ms |
|---|---:|
| Count cat Eq (20%) | 5,280 |
| Count tag Eq (0.2%, already on candidate path) | 18 |
| Count tag In 20 (4%) | 5,386 |
| Count price Lt (50%) | 5,146 |
| Count And(cat, price) | 5,356 |
| Count+Sum group_by cat | 5,559 |
| Count group_by cat | 5,813 |
| order price asc limit 10 | 5,955 |
| order price desc limit 10, include_attributes true | 5,712 |
| order price + cat Eq | 5,723 |
| Count all | 70 |
Finding: attributes.candidates + recheck already serves aggregates and order-by with filters below the
candidate cap (min(1024, docs/4)), and it bills the FETCHED subset, not payload_totals. That must stay as is
(identical billing vs cc982be), so 1a/1b can only concern queries that scan today (above the cap, or ranges).
## Change 1 (reef/source.py, reef/query.py): scan without the vectors a query cannot read
All scan shapes 5.1-6.0 s -> 0.39-0.58 s, response hashes (incl. billing) identical to cc982be.
## Change 2 (reef/source.py): 1a/1b - candidates above the select() cap replace a scan
IndexedSource._matching: attributes.candidates with cap min(filter_budget, docs/4), billed with payload_totals.
cat Eq 201 ms, tag In 20 117 ms, And 229 ms, order+cat 213 ms (partial scan alone: 394/575/440/426). Hashes identical.
No-vector 50k namespace: 20% filter 213 -> 78 ms, 4% 239 -> 26 ms, range 230 -> 210.
## Change 3 (readers.py, legacy.py, api.py): item 4, reject_invalid probe before loads; unindexed namespaces read on demand
## Change 4 (api.py): item 2, GZIP_LEVEL=1 and response encoded once
1000 rows + f32 vectors 7730425 encode ms 130.7618650000677
1000 rows, no vectors 184238 encode ms 1.7475409999860858
10 rows, no vectors 1793 encode ms 0.0696250000373766
| 1000 rows + f32 vectors | 1 | 72.67 | 3,812,709 | 0.493 |
| 1000 rows + f32 vectors | 2 | 84.04 | 3,780,593 | 0.489 |
| 1000 rows + f32 vectors | 3 | 198.70 | 3,629,317 | 0.469 |
| 1000 rows + f32 vectors | 4 | 137.92 | 3,628,603 | 0.469 |
| 1000 rows + f32 vectors | 5 | 344.47 | 3,556,837 | 0.460 |
| 1000 rows + f32 vectors | 6 | 471.92 | 3,538,643 | 0.458 |
| 1000 rows + f32 vectors | 7 | 546.64 | 3,530,308 | 0.457 |
| 1000 rows + f32 vectors | 8 | 756.44 | 3,524,458 | 0.456 |
| 1000 rows + f32 vectors | 9 | 755.39 | 3,524,458 | 0.456 |
| 1000 rows, no vectors | 1 | 1.71 | 69,191 | 0.376 |
| 1000 rows, no vectors | 2 | 1.90 | 66,912 | 0.363 |
| 1000 rows, no vectors | 3 | 2.60 | 64,373 | 0.349 |
| 1000 rows, no vectors | 4 | 2.65 | 63,175 | 0.343 |
| 1000 rows, no vectors | 5 | 4.35 | 60,595 | 0.329 |
| 1000 rows, no vectors | 6 | 8.39 | 59,063 | 0.321 |
| 1000 rows, no vectors | 7 | 13.33 | 58,422 | 0.317 |
| 1000 rows, no vectors | 8 | 26.52 | 57,815 | 0.314 |
| 1000 rows, no vectors | 9 | 26.22 | 57,815 | 0.314 |
| 10 rows, no vectors | 1 | 0.04 | 763 | 0.426 |
| 10 rows, no vectors | 2 | 0.03 | 757 | 0.422 |
| 10 rows, no vectors | 3 | 0.03 | 752 | 0.419 |
| 10 rows, no vectors | 4 | 0.04 | 727 | 0.405 |
| 10 rows, no vectors | 5 | 0.04 | 700 | 0.390 |
| 10 rows, no vectors | 6 | 0.03 | 700 | 0.390 |
| 10 rows, no vectors | 7 | 0.04 | 700 | 0.390 |
| 10 rows, no vectors | 8 | 0.03 | 700 | 0.390 |
| 10 rows, no vectors | 9 | 0.03 | 700 | 0.390 |
## Differential (scratch diff.py/cmp.py; cc982be vs tree, variants cap 5 / cap 1024 / REEF_INDEX=0)
seeds 11, 12, 3,000 queries each: cross 0, internal 0 (13,188 valid answers; _matching taken 785 times, partial scan 6,748).
seeds 1, 2 (2,300 each): one cross mismatch = cache_hit_ratio on the pinned namespace: an invalid request no longer
warms a cold pin, so the next valid request is the cold one. Inherent to item 4.
## Change 5 (query.py): _plan and compile_filter run before source.select where nothing row-dependent lies between
Invalid-body comparison (scratch invalid.py): 899 bodies x 8 configurations (index on/off x plain, cold pin, sharded,
encrypted; v2 and v1) = 7,192 responses, 0 mismatches vs cc982be. Rejected requests that loaded documents: 772 of 772
-> 73 (REEF_INDEX=0, cold pin); 171 -> 43 (index on).
Differential rerun on the final tree, seeds 21, 22 x 3,000: only mismatch is one cold/hot cache_hit_ratio after an invalid request on a cold pin.
Tests: tests/test_r8_scan.py, tests/test_r8_validation.py.
## Mutations (both new test files); two survivors led to two more cases, re-run at the end
ambiguous name guard removed: 7 failed, 19 passed in 9.93s
mention check removed: 12 failed, 14 passed in 9.72s
matching billed as subset: 7 failed, 19 passed in 7.14s
candidate order reversed: 3 failed, 23 passed in 11.65s
complete() is a no-op: 5 failed, 21 passed in 9.39s
stale partial reused: 1 failed, 25 passed in 16.73s
fetch double-bills after scan: 5 failed, 21 passed in 8.74s
candidate_safe bypassed: 26 passed in 17.76s
BM25 corpus from candidates: 26 passed in 19.31s
recheck skipped: 5 failed, 21 passed in 9.18s
probe is a no-op: 6 failed, 20 passed in 12.30s
probe embeds: 1 failed, 25 passed in 18.52s
key check dropped: 1 failed, 25 passed in 19.24s
filtered plan before rows: 3 failed, 23 passed in 14.31s
candidate_safe bypassed: 4 failed, 22 passed in 9.78s
BM25 corpus from candidates: 5 failed, 21 passed in 10.84s
## Final
count cat Eq (20%)                    225 ms d5ed2a4881 ex=50000 by=386660949
count tag Eq (0.2%)                    24 ms 85462a3fbf ex=103 by=796568
count tag In 20 (4%)                  129 ms 3783024753 ex=50000 by=386660949
count price Lt 50%                    548 ms db950b7e97 ex=50000 by=386660949
count And cat,price                   261 ms f5e0cce3f9 ex=50000 by=386660949
sum price group cat                   472 ms 3d3a530049 ex=50000 by=386660949
count group cat                       427 ms a6bce15e31 ex=50000 by=386660949
order price asc 10                    461 ms f234191271 ex=50000 by=386660949
order price desc 10 incl all          537 ms c17b77992a ex=50000 by=386660949
order price cat Eq                    206 ms 5bf175d40a ex=50000 by=386660949
count all                              87 ms e9615a0b4b ex=50000 by=386660949
Suite 1037 passed + 12 subtests; wire fuzz seed 82 x 3000 passed; lock 207 cases passed (tree also held another agent's uncommitted
ranking.py/text_index.py/BM25 test edits, which are not mine). ruff clean.
1000-row page of `small`: gzip with vectors 1,607 -> 422-461 ms, without 591 -> 48-62; identity 805 -> 282-369, 514 -> 52-60.
Existing tests edited: none.
Excluded: ranges, >1/4 of docs, > filter_budget -> partial scan; order-by from postings (values are JSON text, so numbers do not
sort numerically; nulls, floats, datetimes and values over 256 bytes have no postings); multi-vectors, sparse vectors and names starting with , : ] } are
always decoded; pinned snapshots and REEF_INDEX=0 still decode whole documents; Embed queries skip the early check.
