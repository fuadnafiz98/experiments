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
  match per heading). Totals: 35 fixed, 25 partly, 30 open (5 of the fixed and 5 of the partly fixed items rest
  on this uncommitted working tree: benchmarks, docs and compose).
- r2-gaussian-100k.json (/dev/shm, --queries 20, reproduction counts; 13 GiB free before): ANN recall@10 **0.31**
  (min 0.0), @100 0.21; cat filter (5%, 5,000 rows > attribute cap, IVF walk) 0.23 / 0.17; score filter 0.225 / 0.22;
  tenant 1.00; kNN 1.00; BM25 and BM25+filter exact 10/10; ANN p50 172 ms, kNN 477 ms, BM25 411 ms, hybrid 639 ms;
  peak RSS 872 MiB (sequential kNN); 2 readers + writer: 2.42 req/s, reader p50 821 ms. The step-4 audit probes
  (in-process TestClient, a few seconds of CPU) overlapped the start of this run's query phase; latencies may be
  slightly inflated, recall is unaffected.

## Step 4: COMPATIBILITY.md
- Rows updated (status unchanged, evidence and notes rewritten): historical findings 2, 6, 11 get "Since fixed"
  notes; /healthz (x-reef-writable, async probe); recall (legacy GET, validation bounds, pending cap); gzip body
  limits (4 MiB / 100,000 containers on non-write routes); key roles (write-only grant rule); 429 row (per-namespace
  gate + process cap, multi-query capped at 16 slots, immediate 429 when queue full, pinned, legacy routes); 503 row
  (query timeout); return_affected_ids; unknown query fields (+unknown rank_by attribute 400); ANN row (no longer
  "exact scan, recall 1.0": approximate IVF, measured recall, REEF_ANN_PROBES/kNN); BM25 row (persisted stats);
  signed Attribute/Max; integer Sum; 16 subqueries incl. 9-16 kNN; reranking_tokens; write/other body limit row;
  legacy export and HEAD; Embed (validated before provider calls, 16 texts).
- Recount: 252 verified / 1 implemented-untested / 11 partial / 3 missing grep hits = 251/0/10/2 rows (summary table
  already correct; no row added or removed, I folded new behaviours into existing rows to keep the catalog denominator).
- Audit (bounded; about 25 minutes): systematic sample of every 10th 'verified' row (lines 62, 87, 102, 119, 129, 144,
  155, 165, 180, 191, 206, 224, 234, 251, 261, 272, 287, 297, 312, 327, 342, 359, 376, 396) plus 65 (explain_query)
  = 25 rows, each across sections 1-17. Opened the cited test or fixture (fixtures in
  /home/user/tools/blowfish/x/compat/fixtures; models_* scenarios in compat/src/compat/models.py) and probed with
  TestClient(create_app(tmp_db, key)) (scripts in the session scratchpad: audit.py, audit2.py).
  Result: all 25 hold. Six first-pass failures were probe mistakes, re-probed correctly: 165 (a list under a name
  other than `vector` is a float array, not a vector; declaring `[2]f32` or `[2]f16` on an existing namespace gives
  400 "configured at namespace creation"); 206 (copy included a row my own probe had added); 234 (rerank_by needs
  `attribute`); 287 (NotGlob also returned a row with no `name`; not part of the claim); 297 ($ref_new is
  `{"$ref_new": attr}`: condition true -> 1 row, false -> 0, in a query filter -> 400); 396 (new namespace needs
  distance_metric, as in the fixture). **No row downgraded.** Weak citations noted, not downgraded: row 155 (`k1`,
  `b`) cites the whole t:test_oracle.py file; row 165's test covers only a namespace without vectors (the probe
  covered adding a second vector column). Extra probes of edited rows: unknown rank_by attribute -> 400; /healthz
  -> 200 {"status":"ok"} with x-reef-writable: true; legacy GET recall -> 200.
- Probe sweep (gaussian 10k, ann + ann_filter_score, --server-env REEF_ANN_PROBES): 64 -> recall@10 0.71 (p50 71 ms),
  128 -> 0.91 (99 ms), all -> 1.00 (153 ms); exact kNN 1.00 at 43 ms, i.e. at 10k kNN beats probes=all.
  Files r2-gaussian-10k-probes-{64,128,all}.json.

## Step 2: single-instance.md
- New top sections "Accuracy: what the recall figures mean" (table clustered 10k / gaussian 10k / gaussian 100k,
  probe sweep, how to trade speed for recall, REEF_ANN_PROBES silent fallback on a malformed value) and "Stated
  limits" (exact kNN memory scales with concurrency; throughput is one core; text streaming linear in postings).
- Old 100k paragraph now says the 1.00 / 0.895 figures are from the clustered corpus and 4 queries (review: 0.880
  over 50). Blowfish section: added caveats (transient post-ingest state, tenant-100k row is a warm-up artifact,
  100k column not reproducible within 2x; ingest row now shows docs_per_s in-request 756/12,779/833/14,325 and wall;
  client floor under 3 ms; recall from clustered corpus). Old result files untouched.
- benchmarks/README.md: --corpus, --server-env, recall over every query, BM25 oracle, hybrid check.

## Full suite
- `python -m pytest -q` at 16b0e2a + this working tree: **895 passed, 12 subtests passed** (59 s); 893 before + my 2
  new benchmark tests. ruff check/format clean on benchmarks and tests/test_benchmarks.py.

## Step 5: README
- New section "Running Reef in production (single instance)": sizing table from the measurements, all 35 REEF_*
  variables found by grepping reef/ (name, default, meaning, and whether a malformed value fails at startup, per
  request or silently; checked by starting create_app with `=abc` for nine of them), upgrade procedure (format 4
  rebuild before the port opens, backup first, check afterwards, rollback by restore), backup/restore commands,
  /healthz semantics (x-reef-writable, 503 on read failure), the <db>.lock rule, limits, and what is not provided
  (TLS, replication, multi-node/multi-process, metrics, access-log timestamps, rate limiting, space reclamation,
  0644 database file).
- Fixed stale lines: 64 MiB -> 4 MiB/100,000 containers; recall route (legacy GET, decodes the namespace); "Index
  format 3" -> format 4; query contract mentions the process-wide cap; the SDK example's fixed port.
- Commands run (on a free port instead of 8787/8788, REEF_DB in the scratchpad): openssl key generation, the curl
  write and RRF query (Coral first), healthz (200, x-reef-writable: true), SDK via TURBOPUFFER_BASE_URL/API_KEY,
  `pip install -r requirements-dev.txt` (already satisfied), `python -m reef.backup --output`, `python -m reef.backup >
  file`, `python -m reef.index check --db` (0 problems), the restore sequence and a server on the restored copy
  (rows present), and a second server on the same file (fails with DatabaseInUse). Not run: docker commands,
  `examples/search.py` (hard-codes port 8787, which the rules forbid; README now says so), `scripts/verify.sh`.

## Step 6: HANDOFF / VERIFICATION / PLAN / SESSION-HANDOFF
- HANDOFF.md rewritten (was 155 lines, now about 80): status at 16b0e2a (895 passed + 12 subtests from my run; 893 at
  16b0e2a per the agent reports), compatibility counts, review-2 counts, accuracy summary, module table after the
  split (index, index_meta, ivf, ann, index_cli, attributes, text_index, config, deadline, admission, ...),
  invariants, reproduce/verify commands, 10 remaining-work items in priority order from the open/partly REVIEW-2
  items, operations. Removed stale statements: "912 ms -> 2-3 ms", "ANN 1,225 -> 25 ms ... +57% ... filtered ANN
  weak", "Still exhaustive: BM25 (re-tokenizes ...)", "741 pytest tests", "Twenty-eight are open", old
  263-row 224/17/14/8 counts, "Index format 3".
- VERIFICATION.md: new "Status at 16b0e2a" section (what was and was not re-run; new regression files), ANN recall
  note (index tests do not measure recall; use --corpus gaussian and /_debug/recall), QueryLimit outside the Lean model.
- PLAN.md: status pointer; corrected 912 ms -> JSON values (1,039/1,018 -> 4.31/4.12 ms), 10% -> 5% selective,
  BM25-still-scans and "falls back on any exception" (now: only ann.Fallback / text fallback or ValueError); marked
  two deep-review items fixed; priorities point to HANDOFF.
- SESSION-HANDOFF.md: first line marks it historical (superseded by HANDOFF.md and REVIEW-2.md).

## Step 7: compose.yaml / Dockerfile
- compose.yaml: `mem_limit: 4g`, `cpus: 2.0`, `pids_limit: 512` with comments tying them to the measurements;
  pass-through of REEF_MAX_CONCURRENT_QUERIES, REEF_MAX_QUEUED_QUERIES, REEF_QUERY_TIMEOUT_SECONDS, REEF_ANN_PROBES
  (blank/unset -> defaults; checked that blank values are treated as defaults for the integer settings and the timeout).
- Dockerfile: uvicorn `--limit-concurrency 64` (commented: beyond it uvicorn answers 503 at once, including to the
  health check, which tolerates three failures). HEALTHCHECK unchanged.
- Verified without docker: compose.yaml parses with PyYAML (service keys as expected); the exact CMD (host/port
  swapped for 127.0.0.1 and a free port) starts with --limit-concurrency 64 and the HEALTHCHECK python one-liner
  exits 0 against it. Docker itself could NOT be run here (no daemon), so the limits are untested under docker.
  README Limits section mentions the compose limits.
- COMPATIBILITY.md also has a short "Update and audit (2026-12-19)" evidence section.

## Final state
- Files changed (all owned): README.md, HANDOFF.md, VERIFICATION.md, PLAN.md, COMPATIBILITY.md, SESSION-HANDOFF.md,
  docs/history/REVIEW-2.md, benchmarks/{generate,workloads,run}.py, benchmarks/README.md, benchmarks/results/single-instance.md,
  tests/test_benchmarks.py, compose.yaml, Dockerfile. New: benchmarks/results/r2-{clustered-10k,gaussian-10k,
  gaussian-100k,gaussian-10k-probes-64,-128,-all}.json. Old result files untouched. Nothing committed; git untouched.
  (`demo/` is untracked and not mine.)
- All servers I started were stopped by PID; none left running. No fixed ports used.
- Open questions for the owner: the default ANN probe count gives poor recall on unstructured data (0.31 at 100k
  gaussian); REEF_ANN_PROBES silently ignores malformed values; examples/search.py hard-codes port 8787 and
  ignores TURBOPUFFER_* (not my file); several per-request settings (body limits, recall limits, embed settings)
  are not validated at startup.
