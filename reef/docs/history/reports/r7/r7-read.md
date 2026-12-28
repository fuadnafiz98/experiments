# r7-read report

Env: venv activated, OPENBLAS_NUM_THREADS=1, PYTHONPATH=worktree reef dir; `import reef` -> worktree.
Scratch: seed.py / prof.py under the agent scratch dir (not committed).
Corpus: `big` 50,000 docs, `small` 5,000 docs; each doc: int id, `text` (20 tokens, Zipf 1/r over 5,000 terms,
full_text_search), `cat` (5 values), `tag` (500 values), `user` (unique), `price` int 0..100000, `score` float,
`vec` [384]f32 (ann). Seed 51 s. DB 787 MB.

## Baseline at c55ad2d (in-process TestClient, wall ms per call, p50 of 1-3 calls for scans; noisy machine)

| Shape | p50 ms | top cumulative (below query._single) |
|---|---:|---|
| a BM25 "t0" (in ~all docs) top 10 | 164-252 | text_index._stream 295 (3 calls/3), rank 150, _bm25 110, _documents 111, heapq.merge 40, Counter() 38 self |
| b BM25 "t0 t3000" | 251 | same _stream path (t0 exceeds posting budget) |
| c BM25 t0 + tag Eq (0.2%) | 20 | attribute candidates + fetch |
| c BM25 t0 + cat Eq (20%) | 55 | scalar_equality_keys stream |
| d Count cat Eq | 5,050 | source.all -> store.scan -> json.loads 4,940 (raw_decode 3,995 self) |
| d Count price Lt | 5,268 | same full scan |
| d Count And | 5,776 | same full scan |
| e Count group_by cat | 6,149 | same full scan |
| f order price asc/desc | 5,091-5,728 | full scan json.loads 4,611; _attribute_sort 301 |
| f order + cat filter | 6,040 | full scan |
| g ANN | 228-298 | ann._load/_scored 222: fetchmany 96, dense_distances 57, norm 40 |
| g kNN | 349 | same sidecar scan |
| g ANN/kNN + 1% filter | 57-103 | fetch of 500 candidates: json.loads 40 |
| h id In 3 ids | 8 | fetch |
| i small, 1,000 rows include_attributes, 384-d vectors | 2,417-2,627 | GZip middleware zlib.compress 1,636 (api.py, level 9 default); full scan 490; store.encode json.dumps 255 |
| j hybrid ANN + BM25 2 terms | 558 | sum of g and b |
| small BM25 t0 | 16 | |
| small Count cat Eq | 91 | attribute fetch of 1,000 docs: json.loads 84 |

Reading: every scan-shaped query (filtered/grouped Count, attribute order) is ~90% `json.loads` of the 384-d
vectors stored in each document; the only way to make them cheaper is to not decode documents at all (postings /
SQL), which needs exactness proofs per operator (see "not done"). The largest cost of the 1,000-row page is gzip
level 9 in `api.py` (not my file). BM25 over the posting budget (a, b, j) is pure Python per-document work.

## Change 1: vectorised single-term BM25 stream (shapes a, and every over-budget one-term BM25)

Files: reef/ranking.py (`bm25_term_scores`), reef/text_index.py (`VECTOR_BATCH`, `_page_candidates`,
`_single_term_winners`, dispatch at the top of `_stream` when unfiltered and the leaf has one distinct term).
Why exact: `bm25_term_scores` applies the same IEEE ops in the same order as `_bm25` (normalizer
`k1*((1-b)+(b*len)/mean)`, score `((w*tf)*(k1+1))/(tf+norm)`; `_bm25`'s `0 + s + 0.0` is exact); non-finite raises
ValueError like `rank` (-> same fallback to the scan). Per batch, any entry below the batch's needed-th best
nonzero score has `needed` entries strictly ahead of it, so dropping it cannot change the page; ties at the
threshold are kept and sorted by (-score, typed key) as in rank(). Winners' `documents`/`lengths` are set as before
(Counter({term: tf})). Memory bounded by VECTOR_BATCH + needed.
Before/after (alternating 5x, each a fresh process, p50 of 20 calls, median of 5): a BM25 "t0" 50k
179.3 -> 58.5 ms; small BM25 13.6 -> 13.9 (not on this path, noise). Response bodies identical.
Tests: tests/test_r7_bm25_stream.py (uint and string ids, 240 docs with many tied scores, batches 3/7/64/8192,
compared with REEF_INDEX=0 and with the old per-document stream; direct bit-equality of scores vs `_bm25`).
Mutations caught: `>=`->`>` threshold (2 fail), untyped key `keys[i]` (1 fail), no cross-batch sort (2 fail),
threshold = batch max (2 fail).

## Verification (tree includes another agent's uncommitted metrics/schema/store edits)
- Equivalence: r5 equiv_driver/compare copies in scratch, archived c55ad2d vs this tree: fixed 815 queries,
  random seed 1 3000, random seed 2 2000: cross-mismatch 0, internal-mismatch 0 in all three; path hit counts
  identical (count_all/bm25_page/stream).
- Locked contract `python -m benchmarks.read_perf.run --runs 1`: 207 contract cases passed (exit 0).
- `python -m pytest -q`: 994 passed, 12 subtests passed. Wire fuzz seed 82, 3000 steps: passed.
- ruff check + format --check clean on ranking.py, text_index.py, tests/test_r7_bm25_stream.py.

## Not done (ranked opportunities, for the next agent)
1. Scan-shaped reads (filtered/grouped Count, order by attribute, broad filters): ~5 s at 50k with 384-d vectors,
   ~90% json.loads. Only fix is to not decode: e.g. filtered Count from attrs postings. Not safe as-is: the
   planner returns a superset for Eq on array fields (intersection of element postings), and billed
   examined/size differ between the scan and the candidate-fetch paths, so equivalence needs per-operator proof.
2. 1,000-row page with vectors (small ns): 2.4 s, of which 1.6 s is GZipMiddleware at default level 9 (api.py,
   not my file) and 0.25 s json.dumps in store.encode. A lower compresslevel would change compressed bytes only.
3. Multi-term BM25 over the posting budget (b, j): still the per-document merge stream (~250 ms at 50k).
   Extending the vectorised scorer needs a doc-at-a-time merge or bounded per-term arrays.
No new correctness bugs found in the owned modules in the time available.
