# r7-measure report

Scratch: (session scratch)/r7-measure. Base = `git archive c55ad2d reef` + worktree benchmarks/read_perf copied in.
Candidate = worktree (r7-read + r7-write uncommitted changes).

## Item 2 (part): f32 write fast path (`schema._f32_fast`) attacked
- Precondition: dtype f32 and every coordinate `type(x) is float`, every float32-rounded value finite.
- Scratch f32diff.py: 300,000 single doubles (half random 64-bit patterns incl. NaN/inf/sNaN/subnormal, half
  log-uniform 2^-155..2^129) + 3,000 in-range 384-d vectors: 233,997 + 3,000 accepted by the fast path, 0 bit
  mismatches vs per-coordinate `_precision`; 0 cases where the fast path fell back although the reference accepted
  a finite value... (fallback is always allowed, it is the reference). Boundary values FLT_MAX, FLT_MAX+half-ulp
  minus/plus, 2^-149, 2^-150, 7e-46, -0.0: identical.
- Nit (not client-reachable): a double *signalling* NaN makes numpy emit `RuntimeWarning: invalid value encountered
  in cast` (errstate only silences `over`); under `-W error` that becomes an exception instead of the
  "Expected a finite number" ValueError. JSON cannot carry NaN past parse_body and base64 f32 sNaN arrives quieted
  (probed 0x7f800001, 0xffbfffff: both give ValueError "Expected a finite number"), so unreachable from clients.
  Suggest `np.errstate(over="ignore", invalid="ignore")`. Not fixed (engine code).
## Item 1: equivalence (in progress)
Driver: copy of docs/history/reports/r5/equiv_driver.py + equiv_compare.py in scratch/equiv, extended:
- HITS counter "single_term" wrapping text_index._single_term_winners (exists only on the candidate).
- default variants now idx1, idx0, idx1_b3 and idx1_b3_v5 (posting budget 3 AND VECTOR_BATCH=5, so the
  vectorised stream runs with many batches; on the base setting VECTOR_BATCH is a no-op).
- new mode `r7`: 7 namespaces (uint, string, uuid, inferred-int ids; stemming; remove_stopwords; case_sensitive)
  of 1/2/37/300/900 docs from a 12-text pool (heavy score ties), unicode terms, single/repeated/stopword-only/
  empty/absent terms, prefix, limits 0,-1,1.5,"3",null,1..1200 at the doc-count boundaries, offsets at the
  boundaries and beyond, Product(+/-) wrappers, Eq filter, include_attributes, eventual consistency, v1 and v2
  routes, interleaved deletes / null patches / text patches / upserts; variants additionally idx1_b3_v1
  (batch of one posting). Plus f32 and f16 [8] vector namespaces: 200 vectors with subnormals, -0.0, +-FLT_MAX,
  ints, written in batches; 5 invalid vectors (overflow, bool, 1e300, string, wrong dims) to compare error text;
  rows read back with vectors via idx1 and idx0, and ANN with vectors.
- Mistake fixed on the way: the driver chdirs into the checkout, so a relative output path landed in the
  checkout (cand-fixed-1.json in the worktree for ~3 min); moved to scratch, runs restarted with absolute paths.
  `git status` shows no stray files.
Result fixed mode (815 queries): cross-mismatch 0, internal-mismatch 0; HITS identical except single_term
(cand 462, base 0): {'count_all': 66, 'bm25_page': 856, 'stream': 1034}.
Results (base = archived c55ad2d, cand = tree; compare = equiv_compare.py, X = cross base-vs-cand per variant on
the full masked response incl. billing/performance counters, I = within-revision idx variants vs idx0 payload):
| mode seed | queries | X | I | cand single_term hits |
|---|---:|---:|---:|---:|
| fixed 1 | 815 | 0 | 0 | 462 |
| random 11 | 1500 | 0 | 0 | 246 |
| random 12 | 1500 | 0 | 0 | 358 |
| r7 21 | 1504 | 0 | 0 | 882 |
| r7 22 | 1004 | 0 | 0 | 513 |
Total 6,323 queries x 4-5 variants. All other HITS counters identical base vs cand in every run. In r7 mode the
fast path returned 200 for 294+171 queries under each of VECTOR_BATCH=5 and =1; the 97+48 400s per variant
(limit 0/-1/1.5/"3"/null/10001) have bodies equal to the base. Vector write errors and read-back vectors (f32,
f16) byte-equal to the base.
## Item 3a: k6 (done 22:02-22:13 UTC)
benchmarks/read_perf/results/r7-c55ad2d-vs-tree/run.sh: 5 rounds alternating (B C, C B, ...), one valid run per
invocation, base `--lock report`, candidate strict. 10/10 runs valid on first try, 207 contract cases passed in
all 10 invocations (so the base also matched every locked response; candidate strict passes x5 = item 1 contract).
compare exit 0; every median within +-5% except p99 count +15.5% (10.07->11.64) and mixed +17.5% (14.43->16.96),
both far inside the 200%+5 ms margin and single-request noise (a run's p99 = its 2nd-3rd slowest request).
Expected: the k6 catalogs (1,400 docs) never exceed the posting budget and k6 does not write, so neither change
is on its path.
## Item 3b: shapes at 50k and ingest (done 22:13-22:25 UTC); files in results/r7-c55ad2d-vs-tree/
Script: benchmarks/read_perf/shapes.py (new; seed/measure/ingest/summary). DB seeded once by the candidate
(content identity of the write change proven by r7-write); both revisions' servers read the same DB file, port
19581; ingest port 19582. Rounds B C / C B / B C, 5 warm-up + 30 timed requests per shape. summary.txt:
a common term: p50 164.0 -> 66.1, p95 188.1 -> 106.9; offset 90: 178.6 -> 77.7; limit 1000: 284.0 -> 172.5;
c filters 18.2 -> 14.7 and 59.5 -> 45.6 (path unchanged; noise or ANN-like drift), g ANN 310.8 -> 282.2 (unchanged
path, rounds overlap 260-346 vs 240-297), h 3.1 -> 2.6. Same body digest in every round for every shape.
Unchanged paths b (two terms, old stream) 176.2 -> 190.1 and mid term (bm25_page) 13.7 -> 15.9 looked worse;
recheck (shapes-recheck/, same alternation, only those two): b base 193.9/198.7/195.4 vs cand 182.9/180.8/189.3,
mid 16.3/14.9/17.0 vs 14.1/15.0/14.4 -> reversed, so noise.
Ingest 20k docs (384-d, batches of 1000, HTTP): base 1352/1251/1319 (median 1319) -> cand 1488/1509/1504
(median 1504) rows/s, +14%, no overlap.
## Item 2: attacks on the single-term BM25 stream (`text_index._single_term_winners`)
Precondition (read from code): IndexedSource (REEF_INDEX on, unencrypted -> index.py skips encrypted namespaces,
valid index); rank_by is one BM25 leaf (len 3/4, not wrapped in Sum/Product), no last_as_prefix, no limit.per,
no compute_attributes/aggregate_by/group_by, no `filters`, the field's distinct terms after tokenization == 1,
and that term's postings > posting budget (default 20,000). Reads run in one `BEGIN` transaction (store.py), so
the posting cursor, count and term frequency are one snapshot; concurrent writes are not observable mid-stream.
Tried (all row-identical to REEF_INDEX=0 and to the base; scratch probe.py, probe/{base,cand}.txt, plus the r7
driver mode above): uint/string/uuid/inferred-int/inferred-string ids, uint64 ids near 2^64 tied with small ids;
heavy score ties at page boundaries; limit/offset at and past the doc count; invalid limits (400, same text);
unicode, case-sensitive, stemming, stopword-only (0 terms -> never over budget), repeated term (qtf 2), prefix
(not taken); deleted rows and null-text patches (postings removed, never scored); FTS options b=0, k1=1e-4,
k1=1e308, k1=1e300+b=1, k1=3+b=1 (finite; same rows); leaf options (400 "invalid BM25 options" on both);
sharded namespace (taken, same rows); pinned (not taken: 0 hits, same rows); encrypted (not indexed -> not
taken); VECTOR_BATCH 1, 2, 5 and 8192. Empty / all-text-removed namespace: 0 postings can never exceed the
budget, so the fast path is unreachable there. No defect found.
Not tried: a concurrent writer during a single streamed query on a real server (relied on the snapshot reading).
## Item 4: PERF.md section "Round r7" appended (k6 table, 50k shapes table, ingest line, what did not improve);
results/README.md section for r7-c55ad2d-vs-tree appended. No existing section changed. grep: no absolute paths
or emails in the new files.
## Item 5 (22:30 UTC, nothing else running)
- `ruff check .`: All checks passed. `ruff format --check .`: 161 files already formatted.
- `python -m pytest -q`: 994 passed, 12 subtests passed in 72.98 s.
Note: run.py binds an ephemeral port (Linux range 32768-60999), so its servers were above 19500 too.
Files I added/changed: PERF.md, benchmarks/read_perf/shapes.py (new), benchmarks/read_perf/results/README.md
(appended), benchmarks/read_perf/results/r7-c55ad2d-vs-tree/** (new). No engine or test file touched.
