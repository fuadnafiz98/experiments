# r2-docs agent report (2026-12-19)

Tree: branch reef-self-hosted, HEAD 16b0e2a. Steps appended as completed.

## Step 1: benchmark honesty (code)
- benchmarks/generate.py: `Corpus(..., kind="clustered"|"gaussian")` (`CORPORA`). gaussian = independent seeded
  standard-normal vectors, fresh/query draws from the same distribution; clustered output is byte-identical to HEAD
  (checked vectors, rows, query vectors, text queries, attributes against `git show HEAD:` copy). Attribute/text
  columns are identical for both kinds. New `Corpus.tokens(batch)`, `bm25_truth(...)` (numpy BM25 oracle, k1 1.2,
  b 0.75, k3 8, ties by id, whole-namespace stats), `rrf(...)`.
- benchmarks/workloads.py: recall@10 and recall@100 use every query (was n//5 for @100), and report mean, min and
  fraction below 0.9. bm25/bm25_filter report exact_fraction and id_recall_at_10 vs the oracle for every query.
  hybrid reports exact_vs_exact_legs_fraction / id_recall_vs_exact_legs (RRF of exact vector + oracle BM25 lists;
  below 1 can mean approximate ANN in the vector leg).
- benchmarks/run.py: `--corpus {clustered,gaussian}` (default clustered), recorded in config.
- tests/test_benchmarks.py: smoke asserts new keys and bm25 exact_fraction 1.0; new tests for the gaussian corpus
  and an oracle-vs-reef.query BM25 differential (with and without a filter).

- benchmarks/run.py: also `--server-env REEF_NAME=VALUE` (repeatable; harness strips REEF_* from the server env, so
  REEF_ANN_PROBES could not be set before). REEF_DB/REEF_API_KEY refused, Blowfish refused, key-like values masked
  in the JSON config.

## Step 1: measurements (this machine: 4 cores, 15 GiB, no container quota; OPENBLAS_NUM_THREADS=1; tree 16b0e2a + uncommitted benchmark changes, reef/ package clean so reef_dirty=false)
Command: reproduction command with --docs 10000 --queries 50 (knn=8, bm25/bm25_filter/hybrid=10, restart=6), --corpus X,
workdir on local disk (scratchpad).
- r2-clustered-10k.json: ANN recall@10 1.00 (min 1.00), @100 0.9996; cat/tenant filter 1.00; score filter @100 0.982
  (min 0.86); kNN 1.00; BM25 and BM25+filter exact_fraction 1.00 (10/10 queries); hybrid equals RRF of exact legs 10/10.
- r2-gaussian-10k.json: ANN recall@10 **0.448** (min 0.20, 100% of queries below 0.9), @100 0.417; score filter
  @10 0.474 / @100 0.406; cat and tenant filters 1.00 (500 and 100 matching rows: under the 1,024-key attribute cap,
  so exact); kNN 1.00; BM25 exact 1.00; hybrid matches exact legs 0/10 (id overlap 0.83) because the ANN leg differs.
  Latency about the same as clustered (ANN p50 31 vs 34 ms).
- Interpretation: independent 384-d Gaussian vectors are the worst case for IVF (no structure, near-equidistant
  neighbours); the reviewer's low-rank corpus gave 0.87 at 10k. Real embeddings lie between; operators must measure.

## Step 3: REVIEW-2 statuses
- Added `- Status (2026-12-19): ...` under all 90 verdict lines and a status table at the top (script asserted one
  match per heading). Totals: 35 fixed, 25 partly, 30 open (fixed counts include 6 items fixed in this uncommitted
  working tree: benchmarks/docs/compose).
