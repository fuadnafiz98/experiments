# r5-equiv: differential review of CANDIDATE c3fd98b vs BASE 80231e2

Scratch: /tmp/claude-0/s/917863154995/scratchpad/r5-equiv
Python venv: /home/user/experiments/reef/.venv (shared). requirements-dev.txt identical in BASE and CANDIDATE (diff empty) - nothing installed.
Import check: from /home/user/wt/perf/reef -> /home/user/wt/perf/reef/reef/__init__.py; from /home/user/experiments/reef -> /home/user/experiments/reef/reef/__init__.py.
Git state: both checkouts clean, no changes made.

## Code reading notes
- Count fast path (query._query): core.keys()=={"aggregate_by"} with core = body minus COMMON_FIELDS={"consistency","vector_encoding"}; only those two extra fields still take the fast path. filters/group_by/limit/top_k/offset/include_*/rank_by/queries all leave it.
  Validation run before fast path: vector_encoding, consistency (same as BASE, done before). Then _aggregate_spec (same function BASE calls). In BASE, _single between those steps only runs checks that are trivially satisfied for a body of only aggregate_by (QUERY_FIELDS, distance_metric default, rank/aggregate xor, _parse_limit with no limit). So error messages should be identical by construction - verified empirically below.
- Fast path only reachable via api.search_admitted indexed branch (IndexedSource, not pinned, index valid). Pinned / REEF_INDEX=0 / legacy v1 (store.snapshot -> list rows -> ListSource) cannot take it.
- payloads.body is BLOB, only written via Store.insert(codec.seal(encode(...))) so sum(length(body)) == sum(len(bytes)) for unencrypted namespaces (cipher None required).
- bm25_page: used only when field-terms <= MAX_STREAM_TERMS, single BM25 leaf expr, no filters, postings within budget (index_settings.posting_budget=20000). Tie order (-score, key) where key is int for schema id uint else str - same key as BASE rank() used on [{"id": key}].
- dict vs Counter: grep of CANDIDATE for .documents / words[ / .total(): only reader of BM25Field.documents is ranking._bm25 (now words.get) and text_index._stream (its own Counters). models.py .total() is on its own Counters (rerank). No remaining words[term] on a stats dict found.

## Harness
- Driver: /tmp/claude-0/s/917863154995/scratchpad/r5-equiv/driver.py `<checkout> <out.json> <fixed|fixed2|fixed3|random> [seed] [nqueries]`.
  In-process FastAPI TestClient (raise_server_exceptions=False), fresh SQLite under scratch run-<mode>-<base|cand>-<seed>/.
  Every query is sent 3 times on the same data: idx1 (REEF_INDEX=1, default posting_budget=20000), idx1_b3 (REEF_INDEX=1, index_settings.posting_budget=3 -> forces _stream/fallback), idx0 (REEF_INDEX=0, exhaustive path). REEF_INDEX is read per request by index_meta.enabled().
  In CANDIDATE it wraps IndexedSource.count_all, text_index.bm25_page and text_index._stream to count which path served each query.
  Env: REEF_KEYS_FILE (test AES key from bytes(range(32)), k1), REEF_READ_KEY, REEF_ACCESS_FILE (scoped prefix "sc").
- Compare: /tmp/claude-0/s/917863154995/scratchpad/r5-equiv/compare.py base.json cand.json
  X = BASE vs CAND per variant, full status+body, masking only performance.server_total_ms, query_execution_ms, last_included_write_at and metadata created_at/updated_at/last_write_at (wall-clock timestamps, differ per run).
  I = within each checkout, idx1 and idx1_b3 vs idx0: status + body minus billing/performance; plus for pure-Count requests billing.billable_logical_bytes_queried and exhaustive_search_count must equal the exhaustive path.
- Commands (OPENBLAS_NUM_THREADS=1, venv activated):
  cd /home/user/wt/perf/reef && python $S/driver.py /home/user/wt/perf/reef $S/fixed-cand.json fixed
  cd /home/user/experiments/reef && python $S/driver.py /home/user/experiments/reef $S/fixed-base.json fixed
  python $S/compare.py $S/fixed-base.json $S/fixed-cand.json > $S/fixed-compare.txt

## Run 1: fixed cases (A + B), 815 queries x 3 variants
Result: `SUMMARY cross-mismatch 0 internal-mismatch 0 {'queries': 815, 'count_fast': 22, 'bm25_page': 620}` (fixed-compare.txt).
CANDIDATE path coverage on B queries: idx1 -> bm25_page 620, other (composite/filtered/compute/error) 124; idx1_b3 -> _stream 507, bm25_page 113 (queries with <=3 postings), other 124.
Count fast path taken (CANDIDATE idx1) for: empty-after-delete, basic, after delete/patch/overwrite/patch-to-null, copy_from_namespace, branch, branch after child write, parent after child write, branch-of-branch, 5 labels incl. "é" and "" label, consistency eventual, vector_encoding base64, read-only key, scoped key, read_only namespace, sharded (num_shards 4), string ids w/ nulls, uuid ids, tiny deadline.
NOT taken (verified results equal to BASE and REEF_INDEX=0): Count+Sum, Count+CountDistinct, Count+["Count","n"], ["Count","id"], filters (incl. filters:null), limit, top_k, distance_metric, queries (multi), encrypted (cipher), pinned (not indexed path), legacy v1 route (v1 query ignores aggregate_by entirely and returns rows in BASE too).
Errors identical (status+message) BASE vs CAND for: group_by w/ clashing label, offset, rank_by+aggregate_by, include/exclude/compute_attributes, bad consistency (3 forms), bad vector_encoding, unknown field, 16 invalid aggregate_by specs ({} / null / [] / "Count" / [] / ["Count",1,2] / ["count"] / "Count" / ["Count",null] / [null] / 9 labels / unknown attr / ["Sum"] / Bogus op / mixed invalid), non-object body, empty body, scoped-key denied (403), bad key (401), missing namespace (404).
Billing/perf for every count case equal across BASE, CAND, and REEF_INDEX=0 (billable_logical_bytes_queried, billable_logical_bytes_returned, exhaustive_search_count, approx_namespace_size). Shared payloads after branch/copy: bytes counted per doc row (join docs->payloads), same as BASE scan.
Metadata (payload_totals refactor) identical BASE vs CAND for a1, a1branch, enc, emptyns, shard, unicode.
Setup notes: namespace created by schema endpoint alone is impossible (POST /v1/.../schema -> 404 on missing ns; {"schema":..} write -> 404; create_namespace:true + upsert_rows:[] -> 400 "Empty namespace requires an id type") - same in BASE; covered "empty namespace" via upsert then delete-all.
Driver bugs in run 1 (my side, fixed in run 3): ties_int/ties_str had no FTS schema (400 in all variants, equal); "attr" cases used int not uint attribute (400 equal); pre_tokenized string queries 400 (equal, expected).

## Run 2: fixed2 (extra count cases), not zipped (has concurrent part); inspected directly
- unicode/large payloads (30 docs, CJK+emoji+U+2028+NUL in text, 1500x"é"): n=30, bytes 230920 identical BASE/CAND/idx0, and filtered scan gives same bytes; metadata approx_size_bytes 230920.
- 40000-doc namespace, REEF_QUERY_TIMEOUT_SECONDS: 0.002 -> 503 everywhere; 0.02 -> CAND fast path 200 (n=40000, bytes 1560000) while BASE idx1, BASE idx0 and CAND idx0 -> 503 timeout; 0.2 -> 200 everywhere with equal billing. Classified: intended consequence of the speedup (client-visible: counts that used to time out now succeed). Note count_all's SQL is not deadline-interruptible, only checked at deadline exit.
- Concurrency: writer thread upserting 200 / deleting 100 constant-size (39-byte) docs in a loop while 150 Count queries ran. CAND: 149 fast-path hits, 60 distinct counts, 0 responses where n != exhaustive_search_count != approx_namespace_size or bytes != 39*n. BASE: 0 inconsistent too. (count_all and index_meta.docs read inside the same BEGIN read transaction.)

## Run 3: fixed3 (ties, composites, budget boundary), 85 queries
Commands: driver.py ... fixed3-{cand,base}.json fixed3 ; compare.py fixed3-base.json fixed3-cand.json > fixed3-compare.txt (compare.py now compares every variant present).
Result: `SUMMARY cross-mismatch 0 internal-mismatch 0 {'queries': 85, 'count_fast': 0, 'bm25_page': 64}`.
- Exact score ties (identical docs), limits 1,2,3,6,11,20 x offsets 0,1,5: uint ids order 1,2,3,10,11,12,20,100; string ids "1","10","100","11","2","20","3","B","Z","a","é" (code-point order); uuid ids (mixed-case input, canonical lowercase) lexical order. bm25_page (idx1), _stream (budget 3) and REEF_INDEX=0 agree, BASE agrees.
- Composite ranks (Sum with Attribute uint, Sum with -1.5 / -100 constants, Max with 0, Product 0.5, Product 0) never hit bm25_page or _stream (dispatch confirmed by counters); results equal everywhere. Product 0 -> empty rows everywhere (score 0 dropped in rank() as in heap).
- Query with a term absent from all postings ("coral zzzz", "coral kelp zzz"): page path, words.get -> no KeyError; equal results.
- compute_attributes Highlight, compute BM25 with a missing term, RRF with a no-match subquery, filtered BM25 with missing term: 200 and equal results (scan/filtered path, not bm25_page).
- Posting budget boundary ("coral" 30 postings, "reef" 100): budget 29 -> _stream, 30/31/default -> bm25_page; two-term (130 postings) budget 2/99/100/129 -> _stream, 130/131/default -> bm25_page; with offset 25 too. All variants equal to REEF_INDEX=0 and BASE.
- Negative BM25 scores: not constructible (IDF = log1p((N-df+0.5)/(df+0.5)) > 0 when df <= N; k1>0, 0<=b<=1 enforced). Zero scores are dropped by both rank() (score != 0) and bm25_page (score != 0): same rule.

## Run 4: randomized differential (part C)
Generator: driver.py randomized(); 6 namespaces (id kinds uint, string, uuid, inferred-int, inferred-string, uint), 200-3000 docs each with text drawn from 3-25 pooled strings (heavy duplicates -> ties), FTS config randomly default / stemming / remove_stopwords, uint-ish attribute w (inferred int); ~6% of steps are writes (deletes, patch_rows of text, upserts dropping w) interleaved with queries. Query mix: ~35% Count shapes (1-3 Count labels, +consistency eventual, +filters, +Sum, +Count of field, invalid ["Count",1,2]); ~65% BM25 (random or pooled text, 10% last_as_prefix, limits 1..2000, offsets 1..5000, Sum of two BM25, filtered, include_attributes).
- Seed 20261221, 3200 queries: commands
  cd /home/user/wt/perf/reef && python $S/driver.py /home/user/wt/perf/reef $S/rand-cand-20261221.json random 20261221 3200   (4m10s)
  cd /home/user/experiments/reef && python $S/driver.py /home/user/experiments/reef $S/rand-base-20261221.json random 20261221 3200
  python $S/compare.py $S/rand-base-20261221.json $S/rand-cand-20261221.json > $S/rand-compare-20261221.txt
  Result: `SUMMARY cross-mismatch 0 internal-mismatch 0 {'queries': 3200, 'count_fast': 729, 'bm25_page': 1854}`. Statuses 3156x200, 44x400 (the invalid spec, identical). 0 failed writes. 2220 BM25 queries, 1633 non-empty, 719 bm25_page pages whose last two rows share a score (page cut through a tie).
- Seed 7, 1500 queries (same commands, rand-*-7.json, rand-compare-7.txt): `SUMMARY cross-mismatch 0 internal-mismatch 0 {'queries': 1500, 'count_fast': 367, 'bm25_page': 835}`.
Each query was also run with posting_budget=3 (stream path) and REEF_INDEX=0, all equal.

## Other checks
- `cd /home/user/wt/perf/reef && python -m pytest -q -p no:cacheprovider tests/test_count_read.py tests/test_index.py tests/test_ranking.py tests/test_query.py` -> 57 passed, 12 subtests passed (test_ranking.py/test_query.py contain no top-level test functions).
- dict-vs-Counter audit (grep `.documents`, `words[`, `.total()`, `corpus` in CANDIDATE reef/): BM25Field.documents is read only in ranking._bm25 (words.get / iteration / stats.lengths.get) and written in text_index._load (dict) and _stream (Counter). `.total()` on a documents value only in the non-indexed branch (Counters built locally). highlight.py and compute_attributes never receive an indexed corpus (text_index.select returns None for compute_attributes -> scan corpus of rows). No KeyError path found; exercised via missing-term queries, compute BM25 missing term, Highlight, RRF, filtered missing term: all 200 and equal.
- Admission/query_slot: unchanged by the commit (same body -> same weight); not separately exercised.
- Not run: scripts/verify.sh, scripts.compat (owned by another agent), Lean/Blowfish SDK suite (not needed for this differential task), real HTTP server (TestClient only).
- Git state of both checkouts verified unchanged (status clean, CANDIDATE HEAD c3fd98b).

## Classification
- Defects in CANDIDATE: none found.
- Pre-existing BASE defects surfaced: none in the covered shapes.
- Intended difference: with a small REEF_QUERY_TIMEOUT_SECONDS (0.02 s, 40000 docs) a plain Count now returns 200 where BASE and REEF_INDEX=0 return 503 timeout (client-visible, a consequence of the speedup; count_all's single SQL statement is not interruptible by the deadline, only checked when the deadline context exits).
