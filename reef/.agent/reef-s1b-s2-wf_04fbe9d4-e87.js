export const meta = {
  name: 'reef-s1b-s2',
  description: 'Source abstraction for queries, then the persistent vector index (sidecar + IVF)',
  phases: [{ title: 'Source', model: 'opus' }, { title: 'VectorIndex', model: 'opus' }],
}
const ROOT = '/home/user/experiments/reef'
const RULES = `You are implementing a tightly specified change in Reef, a self-hosted turbopuffer-compatible search engine (Python 3.12, FastAPI, SQLite, numpy) at ${ROOT}. Read ${ROOT}/HANDOFF.md and ${ROOT}/PLAN.md (the design sections) first, then the source you touch. Use ${ROOT}/.venv/bin/python and ${ROOT}/.venv/bin/ruff. API semantics reference: /home/user/tools/blowfish/x/docs/research/turbopuffer-api.md.
RULES
- No git commands that change state. No new dependencies. Do not touch proofs/, scripts/, tests/oracle/*.py, PLAN.md, HANDOFF.md.
- Never delete or weaken an existing test to get green. If an existing assertion contradicts this spec, stop and explain in your report.
- Repo style: terse modern Python, almost no comments (only non-obvious WHY), no type-annotation boilerplate, minimal diff, no drive-by refactors.
- A read-only reviewer may be active in this directory: tmp_path/tempfile DBs only, never fixed ports.
- Must pass at the end: \`ruff check .\`, \`ruff format --check .\`, \`python -m pytest -q\`, \`PATH=/home/user/tools/lean-4.8.0-linux/bin:$PATH python -m scripts.check_refinement\`, \`python -m scripts.compat /home/user/tools/blowfish/x\` (121/121, models 7/7, retries 4/4, http models 7/7), \`REEF_TEST_SEEDS="$(seq -s, 0 15)" REEF_TEST_STEPS=256 python -m pytest -q tests/test_simulation.py\`, \`REEF_WIRE_SEED=82 REEF_WIRE_STEPS=1500 python -m pytest -q tests/test_wire_fuzz.py\`.
- FINAL REPORT (your last message, read by the lead engineer who reviews your diff line by line): files changed with 1-2 line summaries; exact commands run with real counts; every judgement call and every deviation from the spec with the reason; anything not done. Never claim what you did not run.`

const S1B = `${RULES}

TASK S1b - introduce a row "source" abstraction in the read path with NO behaviour change.
Why: today reef/query.py and reef/models.py receive the complete decoded row list of a namespace. The next step adds persistent indexes that supply only a candidate subset; the exact ranking/projection code must stay single-sourced.
Spec:
1. New module reef/source.py with class ListSource(rows): attributes/methods
   - select(part, schema, metric) -> (rows, corpus): the rows that one single-query part should be evaluated over, and the corpus object handed to ranking as corpus= (BM25 statistics). ListSource returns (self.rows, self.rows).
   - lookup(ids) -> dict {id: row} for the ids that exist (ListSource: built lazily once from self.rows).
   - all() -> full row list. count -> number of documents in the namespace. examined -> number of rows the request actually decoded/evaluated (ListSource: len(rows)). size -> stored bytes read (ListSource: value passed to the constructor, default 0).
2. reef/query.py: query(rows, ...) accepts either a list (wrapped in ListSource, so every existing caller and test keeps working unchanged) or a source object. _single gets the source and starts with rows, corpus = source.select(body, schema, metric); everything after is unchanged except that "corpus=rows" becomes "corpus=corpus" (both in rank(...) and _computed_attributes(...)). _fuse must obtain the fused documents through source.lookup(ids) instead of building {row["id"]: row for row in rows}.
3. reef/models.py search(rows, ...): same dual acceptance; the rerank block must use source.lookup(candidate ids) instead of scanning rows.
4. reef/api.py search handler: build a ListSource for the unpinned non-partitioned path and take approx_namespace_size / exhaustive_search_count / billing size from the source (values identical to today). The pinned path and readers.partitioned stay as they are.
5. Tests: add tests/test_source.py proving (a) a custom source object whose select() returns a strict subset is honoured by ranking, filters, aggregation, RRF fusion and model rerank (i.e. the engine never reaches around the source to the full list), using a tiny recording source class; (b) results via ListSource equal results via plain list for a handful of bodies (single, multi-query, RRF, rerank with the local lexical model, compute_attributes with Highlight).
Keep it small: this is plumbing only.`

const S2 = (prev) => `${RULES}

CONTEXT: the previous agent just finished step S1b (row source abstraction). Its report:
<<<
${prev}
>>>
Read reef/source.py, reef/query.py, reef/models.py, reef/api.py, reef/store.py (note Store.submit/prepare/write, class Rows, copy()), reef/readers.py, reef/recall.py, reef/layout.py, reef/ranking.py (_dense) before starting.

TASK S2 - persistent vector index: a float32 vector sidecar plus an IVF (inverted file) index, stored in the SAME SQLite database and maintained INSIDE the write transaction. Baseline being fixed (10k docs x 384 dims): every ANN/kNN query takes ~1.1 s because the whole namespace is scanned and JSON-decoded.

DESIGN (follow it; deviations need a reason in the report)
New module reef/index.py. Payload bodies remain the source of truth and are NOT changed; the index is derived, rebuildable and verifiable.

Tables (create in Store.__init__ alongside the DDL; every table has name REFERENCES namespaces ON DELETE CASCADE as its first PK column so namespace deletion and the DELETE+INSERT in Store.copy() clear it):
  index_meta(name PRIMARY KEY, version INTEGER NOT NULL, docs INTEGER NOT NULL, signature TEXT NOT NULL)
  vectors(name, col, key, vec BLOB NOT NULL, PRIMARY KEY(name,col,key)) WITHOUT ROWID          -- little-endian float32
  ivf(name, col, gen, cluster, key, PRIMARY KEY(name,col,gen,cluster,key)) WITHOUT ROWID      -- which cluster a vector is in
  CREATE INDEX ivf_keys ON ivf(name,col,key,gen,cluster)                                     -- delete/move by key
  centroids(name, col, gen, k, trained INTEGER, data BLOB, PRIMARY KEY(name,col,gen)) WITHOUT ROWID
  ivf_state(name, col, count INTEGER NOT NULL, PRIMARY KEY(name,col)) WITHOUT ROWID          -- vectors per column
Indexed columns = dense single-vector attributes of type [N]f32, [N]f16, [N]i8 (NOT late-interaction [][N]..., NOT sparse). Stored row values are already exactly representable in float32 (see schema._precision), so the float32 blob is lossless; assert that in a test.
signature = canonical JSON describing what is derived from the schema (per indexed column: type and effective distance metric, i.e. column ann.distance_metric if set else the namespace metric). version = module constant FORMAT (start at 1).

A namespace is "indexed" iff it has an index_meta row with version == FORMAT and signature == signature(current schema, metric). Otherwise every reader ignores the index completely (falls back to the existing scan).
Rules that keep the index trustworthy:
- REEF_INDEX=0 disables the feature: nothing is maintained and any write to a namespace that has an index_meta row deletes that row and the namespace's index rows (so a stale index can never be trusted later).
- Namespaces with customer-managed encryption (Codec(...).cipher is not None) are NEVER indexed: no vectors may be written to the index tables for them. Test that the tables stay empty.
- New namespace (created by a write): gets index_meta immediately (docs=0) and is maintained from the first write.
- Existing namespace without a valid index_meta (older database, or signature/version mismatch): a normal write does NOT build it. Provide index.rebuild(store, db, name) (drop + rebuild from documents inside the given write transaction) and index.backfill(store) that rebuilds every unindexed, unencrypted namespace, one write transaction per namespace; call backfill from reef/api.py create_app right after operations.recover(store). Exception: if a write itself changes the signature of an indexed namespace (e.g. a vector column is dropped), rebuild inside that write.
- Store.copy(): branch_from_namespace and copy_from_namespace must leave the destination indexed when it is unencrypted: if the source is indexed, clone index rows with INSERT ... SELECT for every index table (and index_meta); otherwise rebuild from the copied documents. Destination encrypted -> no index.
- Store.write(): after the docs DELETE/INSERT statements, call one hook index.update(...) with the keys removed, the final upserted rows, and enough to maintain index_meta.docs exactly (use the DELETE rowcount to know how many existing docs were removed). The dropped-attribute path already re-upserts changed rows.

IVF behaviour (constants live on one module-level settings object so tests can patch them: train_min=2000, growth=4, sample_per_centroid=64, max_sample=50000, iterations=10, migrate=2000, probe_fraction=0.08, min_probes=8, filter_budget=20000; env REEF_ANN_PROBES, if set to an integer, overrides the probe count, and "all" probes everything):
- Untrained column: all vectors are in gen 0, cluster 0, no centroids row. Queries scan the whole column exactly.
- After a write, if count >= train_min and (no centroids exist or count >= growth * trained of the newest gen) and no migration is in progress: TRAIN. Deterministic sample: walk keys through the covering index ivf_keys with a fixed stride so that about min(count, max_sample, sample_per_centroid*k) keys are chosen, fetch their vectors. k = min(4096, max(16, round(2*sqrt(count)))). k-means in numpy float32: for cosine, cluster L2-normalised vectors (zero vectors stay zero); for euclidean_squared raw vectors; initial centroids = evenly spaced sample rows; Lloyd iterations; an empty cluster keeps its previous centroid. Process the sample-to-centroid distance computation in blocks so memory stays bounded. Store as gen = newest+1 with trained=count.
- New and replaced vectors are always assigned to the nearest centroid of the NEWEST gen (or gen 0/cluster 0 when untrained).
- MIGRATION is incremental and transactional, never a background thread: whenever rows exist in a gen older than the newest, each write moves up to settings.migrate of them (assign with the newest centroids, delete + insert the ivf row). When an old gen has no rows left, delete its centroids row. A column may therefore have rows in several gens at once and queries must cover all of them.
- Query for [col, "kNN", q]: exact - compute the distance for every vector of the column from the vectors table.
- Query for [col, "ANN", q]: untrained gens (gen 0 without centroids) are scanned fully; for each trained gen, rank its centroids by the column metric against q and probe the nearest max(min_probes, ceil(probe_fraction*k)) clusters (capped at k), loading key+vec with ONE joined SQL statement per gen (ivf JOIN vectors).
- Distances are computed in float64 from the float32 blobs with EXACTLY the formulas of ranking._dense (cosine: 1 - clip(dot/(|a||q|), -1, 1) with zero-norm -> similarity 0; euclidean_squared: sum of squared differences), so that when the final rows go through the existing engine the order and $dist are identical.
- Candidate selection for a request needing n = offset+limit rows: take the n smallest distances PLUS every candidate tied with the n-th distance, fetch those documents by key with point lookups, and return them as the rows of select(); the existing engine then filters/ranks/pages them exactly.
- With "filters": compile the predicate with filters.compile_filter(expr, schema) and walk candidates in ascending distance order, fetching payloads in chunks (start at max(4n, 256), doubling), keeping rows that pass, until n passing rows are found and the next candidate's distance is strictly greater than the n-th passing distance (ties included). For ANN, when the probed candidates are exhausted before n pass, probe the next batch of clusters (double the number probed so far) and continue, never revisiting a key; when everything has been probed the result is exact. If more than settings.filter_budget payloads have been fetched, give up and fall back to the full scan.
New class IndexedSource in reef/source.py (constructed with store, db, info): same interface as ListSource.
- select(part, schema, metric) returns the index plan ONLY when ALL hold, and otherwise returns (self.all(), self.all()) so that every validation error and every unsupported shape is produced by the existing code: the namespace is indexed; part is a dict with rank_by == [col, "ANN"|"kNN", vector] where col is an indexed column and vector is a list of finite numbers of the right dimension (or a base64 float32 string decoded exactly like ranking._dense; for i8 columns the query must be integral in [-128,127], otherwise fall back); no aggregate_by, group_by, compute_attributes or distance_metric key in part; limit/top_k is a plain int (not the dict form with "per") and offset is a plain int, both valid per query._parse_limit (when in doubt, fall back); filters, if present, is not None. Any exception raised while planning (not while evaluating a predicate on a row) means fall back.
- all(): full scan through store.scan, memoised for the request. lookup(ids): point lookups by str(id) that only accept rows whose row["id"] == id. count = index_meta.docs when indexed, else len(all()). examined/size: rows and stored bytes actually fetched.
reef/api.py search handler: order of paths = pinned namespace (unchanged) -> IndexedSource when the namespace is indexed (run the search INSIDE the read transaction, since the source reads lazily) -> otherwise the existing partitioned/scan path. Response fields keep their names; approx_namespace_size = source.count, exhaustive_search_count = source.examined, billing queried bytes = source.size.
reef/recall.py: when the namespace is indexed, the "actual" side must go through IndexedSource (so the endpoint finally measures real ANN recall) while the exact side stays the exhaustive kNN query. Keep the existing recall regression test meaningful.
index.verify(store, db, name) -> list of human-readable problems (empty = consistent): recompute expected vector blobs from all documents and compare with the vectors table exactly (no missing, no extra, same bytes); every vector key appears exactly once in ivf across all gens; every ivf row's gen has a centroids row unless it is gen 0 untrained, and cluster < k; ivf_state.count equals the real count; index_meta.docs equals the real document count; an encrypted or unindexed namespace has no rows in any index table. Add a CLI: \`python -m reef.index check [--db PATH]\` (exit 1 on problems) and \`python -m reef.index rebuild [--db PATH] [--namespace NAME]\`.

TESTS (new tests/test_index.py unless noted)
1. Oracle: add an "indexed" entry to ENGINES and LAYOUTS in tests/test_oracle.py (this file may be edited for that purpose only) that queries through IndexedSource inside a read transaction with settings patched so IVF really trains on the ~200-doc corpora (train_min ~32, migrate small) and probes all clusters (so ANN is exact and comparable). All oracle families must pass on it. Assert in one test that the indexed plan is actually taken for vector queries (examined < namespace size for an unfiltered top-10) so the engine is not silently falling back.
2. Differential: for seeded random corpora (>= 3 seeds, ~400 docs, f32/f16/i8 columns, both metrics, duplicate and zero vectors, two vector columns in one namespace) and ~60 random query bodies per seed (kNN and ANN-with-all-probes, with/without filters of varying selectivity incl. matching nothing, offsets, top_k larger than the namespace, include_attributes, multi-query with RRF, invalid bodies), search(IndexedSource) == search(ListSource(all rows)) EXACTLY (same JSON, or the same exception type and message).
3. Lifecycle with settings.train_min small: grow a namespace from 0 to > 4*4*train_min vectors in batches interleaved with replacements, deletes and patches; after EVERY write index.verify() is empty; assert at least two trainings happened, that migration drained old gens by the end, and that mid-migration (two gens present) kNN results still equal the exhaustive engine.
4. Recall: 20,000 x 32 dims seeded mixture-of-Gaussians (overlapping clusters, noise comparable to the centre spread), default settings: ANN recall@10 over 100 queries >= 0.90 and mean examined vectors < 40% of the namespace. Report the measured numbers. If the default probe_fraction cannot reach it, tune probe_fraction/min_probes and report the recall/examined trade-off table you measured.
5. Branch (parent then mutated independently, both verify clean and match exhaustive), copy_from_namespace, copy into encrypted destination (no index rows), namespace delete (zero rows left in every index table for that name) and recreate, schema drop of a non-vector attribute, namespace with documents lacking a secondary vector column (null), late-interaction and sparse columns present (not indexed, still queryable by fallback).
6. REEF_INDEX=0: write to an indexed namespace drops its index and queries still equal exhaustive; re-enable + backfill -> verify clean. Older database: build a DB with the feature disabled, reopen enabled, create_app backfills, verify clean.
7. Crash safety: extend the approach in tests/test_crash.py (child process killed around COMMIT) with one case where the killed transaction contains a training step; after recovery index.verify() is empty for the committed state.
8. tests/test_simulation.py may be edited ONLY to add an index.verify() == [] assertion to its per-step invariant check.
9. Scan-count test: an unfiltered ANN top-10 on a 3,000-doc indexed namespace performs no full docs scan (use sqlite set_trace_callback or count Store.scan calls) and fetches <= 64 payloads.

MEASURE: run \`python -m benchmarks.run --docs 10000 --dims 384 --queries 30 --seed 0 --only ingest,ann,knn,ann_filter_cat,ann_filter_tenant,ann_filter_score,point_writes,restart --out benchmarks/results/s2-10k-384.json\` (check benchmarks/run.py for the exact flag names) and render a comparison against benchmarks/results/baseline-10k-384.json with benchmarks/report.py into benchmarks/results/s2-10k-384.md. Put the headline before/after numbers (p50 latency, recall, ingest docs/s, DB size) in your report, including any regressions (ingest will get slower: say by how much and where the time goes).`

phase('Source')
const r1 = await agent(S1B, { label: 'implement:s1b', phase: 'Source', model: 'opus', effort: 'medium' })
phase('VectorIndex')
const r2 = await agent(S2(r1 || '(no report)'), { label: 'implement:s2', phase: 'VectorIndex', model: 'opus', effort: 'medium' })
return { s1b: r1, s2: r2 }