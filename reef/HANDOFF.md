# Reef engineering handoff

Work in `reef/` on the [reef-self-hosted branch](https://github.com/fuadnafiz98/experiments/tree/reef-self-hosted/reef). Check `git status -sb` before resuming. The [checkpoint review](docs/review-6df9698/README.md) records the audit of 5c414b3. The [original session handoff](SESSION-HANDOFF.md) is historical. Keep one coding worker active at a time and push incremental checkpoints.

## Python compatibility checkpoint

Start with the [reference review and replay format](docs/PYTHON-CONTRACT.md) and [coverage table](COMPATIBILITY.md). The single-instance Python implementation at effd372 passed 861 tests and 12 subtests, 121 legacy i8 SDK fixtures and 10,638 executable comparisons across three Lean models. The [verification script](scripts/verify.sh) regenerates the JSONL corpus and checks it against the committed gzip fixture. Reuse that fixture for a later Rust implementation. Do not equate these results with complete hosted parity.

The original 263-row audit now has 251 verified, ten partial and two missing entries. Cross-region transfer and index-version HTTP 409 remain missing. Local copies can use a separate scoped source credential. Pinning uses local worker capacity. Unfiltered kNN remains an extension by default. See the [README](README.md) for the two new environment settings. The current docs also describe typed aggregation expressions, now supported outside the original catalog.

## Single-instance status

See the [100k measurements and engine comparison](benchmarks/results/single-instance.md). The local comparison and writer contention measurements in items 2 and 3 below are complete for this scope. Object storage, multi-node replication and the separate Docker build are outside the current target. Common BM25 terms and broad indexed scalar equality filters now have bounded streaming paths. Use the matched results for cross-engine comparisons. Allow an upgrade window for index backfill.

## Search indexes

The attribute planner at `48d1fb5` bounded selective search candidates. See the [S3 measurements](benchmarks/results/s3-10k-384.md). Index format 3 adds persistent text postings. Check [the work plan](PLAN.md) for updated measurements. In `text_index.update`, keep the explicit document-key indexes for deletes. SQLite otherwise chose a namespace-wide scan per changed key on the benchmark machine. Preserve global corpus size and term frequencies even when a query selects a single tenant.

## Earlier verification baseline

[494fde0 passed CI](https://github.com/fuadnafiz98/experiments/actions/runs/50259774760). Index training now samples a committed snapshot and runs k-means after releasing the SQLite writer lock. The originating call waits for maintenance. Publication checks index identity, schema, generation and row count. Generation zero drains in bounded transactions. If maintenance fails, committed data remains visible and startup retries. Older databases lacking change tracking must rebuild their derived indexes. Back up before upgrading and avoid mixing writer versions.

## Objective and current decision

The owner wants to run existing turbopuffer clients against a self-hosted service without a paid upstream account. Preserve the HTTP contract, correctness under crashes and repeatable verification. Keep credit use low. Agree on the workload and performance target before funding distributed infrastructure. No numerical parity estimate has been measured.

Start with [the README](README.md), [verification guide](VERIFICATION.md), [CI workflow](../.github/workflows/reef.yml) and [repository instructions](../AGENTS.md). Follow the repository design rules if adding UI. The service currently has no dedicated web UI. Keep work on the feature branch unless directed otherwise.

| Revision | What changed |
| --- | --- |
| `5afbee6` | Python service, compose deployment, search API, comparison tools and separate indexed option |
| `7d38245` | Storage and models, simulations, crash testing and Lean checks |
| `6e55c73` | CI and optional manual indexed smoke job |
| `eacaa95` | API audit, independent copies, write timestamps, filters, tokenization, highlights, vector encoding, scoped grants, embedding support and async recall |

**Choose one engine per data directory.** Reef is the maintained Python implementation. It uses SQLite with a persistent vector index and scan fallbacks and works best when the query working set fits in memory. [Indexed deployment](indexed/README.md) builds a separate MIT-licensed Blowfish service at `937ca88c61a84ae0d119417823fb36e24d83bf42` with local or S3-compatible storage. It does not accelerate the Python service. Both default to loopback port 8787. They use different formats and access controls. Export, reingest and verify IDs, schema and results before switching. Preserve the source.

## Historical measurements before 494fde0

Read [PLAN.md](PLAN.md) for the live status table, design decisions and measured costs, and
[COMPATIBILITY.md](COMPATIBILITY.md) for per-feature coverage (263 rows: 224 verified, 17 implemented-untested,
14 partial, 8 missing). What changed since the sections below were first written:

- **Writes by ID are point lookups.** Delete and patch by ID went from about 912 ms to 2-3 ms at 10k x 384. Only
  filter-based writes and attribute drops still scan.
- **Embedding provider calls run outside the SQLite write lock** (`Store.submit` / `Store.prepare`); the write
  re-validates the embedding configuration under the lock and retries if it changed. Remaining-work item 3 is done.
- **Persistent vector index** ([index.py](reef/index.py), `IndexedSource` in [source.py](reef/source.py)): a float32
  sidecar plus IVF clusters in the same SQLite database, maintained inside each write transaction. kNN is exact from
  the sidecar; ANN probes the nearest clusters. Encrypted and pinned namespaces keep the exhaustive path.
  `REEF_INDEX=0` disables it; `python -m reef.index check|rebuild` verifies or rebuilds. ANN p50 1,225 -> 25 ms at
  10k x 384. It costs +57% database size and slower ingest, and filtered ANN is still weak; see PLAN.md.
- **Independent oracle** ([tests/oracle/](tests/oracle)) and differential tests against the exhaustive, sharded and
  indexed engines. Remaining-work item 4's oracle is done; bounded memory is not.
- **Benchmarks** ([benchmarks/](benchmarks)), with results for the original baseline and the indexed build in
  `benchmarks/results/`. Only 10k x 384 has been measured.
- **Ten code-review findings fixed** (500s after an untyped empty array, duplicate IDs in one write, unbounded
  `group_by` expansion, request parsing on the event loop, quadratic highlight regex, async-operation retry and
  cleanup, pinned-reader locking and stale snapshots). Twenty-eight are open, most of them not yet verified.
- **Blowfish builds and runs natively** (7.5 min, 3.2 GB; needs pre-fetched `alyze` dictionaries). Auth, write, ANN,
  BM25 and restart persistence work. Hybrid, S3, the SDK suite and a performance comparison are untested.

Still exhaustive: BM25 (re-tokenizes the corpus per query), order-by, aggregates and non-vector filters. Branching
is still proportional to namespace size. Evidence at the last landed commit: 741 pytest tests, Lean refinement on
7,203 traces, 121/121 compatibility scenarios with 7/7 + 7/7 model and 4/4 retry cases, 32 x 512 simulation steps
with the index verifier run at every step, and 3,000 wire-fuzz mutations. The test counts in the table further
down are from the original pass.

## Reproduce from a clean checkout

From outside an existing checkout, use the commands below. If the repository already exists, check `git status -sb` first and preserve unrelated work. All subsequent commands run from the project directory.

```sh
git clone --branch reef-self-hosted --single-branch https://github.com/fuadnafiz98/experiments.git
cd experiments/reef
git log -1 --oneline
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt ruff==0.17.7
```

For a disposable smoke test on an unused port 8787, install Docker Compose v2 and OpenSSL. Use a fresh project name to isolate the test volume. Keep the same shell for startup and shutdown. Store the generated secret securely for any persistent deployment.

```sh
export REEF_API_KEY="$(openssl rand -hex 32)"
export COMPOSE_PROJECT_NAME="reef-smoke-$$"
unset TURBOPUFFER_REGION
docker compose up --build --wait
curl -fsS http://127.0.0.1:8787/healthz
python examples/search.py
docker compose down
```

Expect a healthy response and a successful official Python SDK write and searches. The example creates a random temporary namespace and removes it. Compose down retains the named volume. For direct development use `python -m uvicorn reef.api:create_app --factory --host 127.0.0.1 --port 8787` with a separate `REEF_DB` path. Use one process per SQLite database. For other SDK programs set `TURBOPUFFER_BASE_URL=http://127.0.0.1:8787` and `TURBOPUFFER_API_KEY` to a suitable local key.

## Request path and invariants

1. **HTTP and grants** — [api.py](reef/api.py) wires FastAPI, gzip, error handling, listing, metadata, query, recall and polling. [legacy.py](reef/legacy.py) translates older v1 calls. [access.py](reef/access.py) loads an admin token, optional read token and optional static prefix grants. Listing is separate from reading. Require source read access and destination write access for copies and branches. A grant is a namespace boundary. Applications still need document permission filters. Test all routes including v1 and async variants after changing authorization.
2. **Mutations** — [store.py](reef/store.py) opens SQLite WAL transactions, migrates tables and publishes mutations. [writes.py](reef/writes.py) stages row and column upserts, patches, deletes, filter writes, conditions and affected IDs. [schema.py](reef/schema.py) handles inference, explicit types, dimensions, limits, public schema and encoding. Failed batches must leave schema and data unchanged. One writer holds the SQLite write lock at a time. Avoid external I/O under this lock when refactoring.
3. **Ownership** — `docs` maps namespace and key to immutable `payloads`. A trigger collects unreferenced bodies. Branching copies mappings and shares payloads until writes diverge. Cost grows with row count. Copying allocates independent payloads in the same database. Branches survive parent deletion. Keep read-only inheritance, destination layout rules, parent lineage and last-write timestamps covered by regression tests.
4. **Storage layout** — [layout.py](reef/layout.py) provides stable local hash partitions and optional AES-256-GCM document encryption. IDs, sizes, namespace names, schema and operational metadata remain visible. Keys come from a file and must be retained for old branches and backups. New persistent indexes must account for sensitive terms and vectors as well as payload encryption.
5. **Reads** — [readers.py](reef/readers.py) chooses a generation-checked pinned snapshot, ordinary scan or eligible one-shard-at-a-time vector top-k merge. [query.py](reef/query.py) handles projection, computed attributes, pagination, grouping, aggregates and multi-query. Keep all subqueries on one committed snapshot. Reads allowing eventual consistency currently use the committed snapshot. Pins share local RAM and CPU.
6. **Search** — [ranking.py](reef/ranking.py), [filters.py](reef/filters.py), [text.py](reef/text.py), [cjk.py](reef/cjk.py) and [highlight.py](reef/highlight.py) implement distance, sparse ranking, late interaction, BM25, boosts, filters, text analysis and passage offsets. Eligible ANN queries probe IVF clusters. Exact kNN scores the full vector column. Both use the same distance implementation. [text_index.py](reef/text_index.py) loads BM25 postings and global statistics for eligible queries. Scans recompute statistics. Preserve deterministic tie ordering, pre-filter semantics, Unicode offsets and vector precision across optimizations.
7. **Models** — [models.py](reef/models.py) resolves generated embedding columns and legacy aliases, runs local deterministic lexical models or configured embedding and reranking HTTP providers, and handles projected candidates. Local lexical models support offline testing. Real provider quality, latency, limits and failure behavior require independent evaluation. Only send data to approved providers.
8. **Long jobs** — [operations.py](reef/operations.py) stores queued work in SQLite, exposes stage strings and replays pending work at startup. Prefer respond-async requests return a polling location. Results are available for one hour after completion, with old rows cleaned on subsequent submissions. Copies read the source at execution. [recall.py](reef/recall.py) compares returned IDs with an exhaustive result in the same snapshot. Shared distance code limits independence. A high score cannot rule out a common ranking bug.

## Verify and interpret the evidence

Use an isolated shell without production credentials. Install Lean 4.8.0 using the pinned [toolchain](lean-toolchain), Node 24 and npm. Check `lean --version` and `node --version`. The CI workflow shows installation on Ubuntu. Outbound GitHub and npm access and loopback sockets are needed. Do not rely on prior agents' files under /tmp.

```sh
ruff check .
ruff format --check .
python -m pytest -q
python -m scripts.check_refinement
scripts/verify.sh
```

The last command repeats the earlier checks and fetches the pinned Blowfish comparison suite. It runs external code. Supply a clean, pinned checkout as `scripts/verify.sh /path/to/blowfish` to reuse it. Check the output for Node skips if Node or npm is absent. Leave ports 18787–18789 and 18897–18898 free. The [Node notes](scripts/README.md) describe overrides. No live paid endpoint is required.

| Evidence recorded during development | Interpretation |
| --- | --- |
| 761 pytest tests and 12 subtests passed at 494fde0 | Local unit, property, HTTP, recovery and integration checks. One Starlette/AnyIO deprecation warning was observed. |
| 121/121 scenarios, 7/7 local model cases, 7/7 simulated HTTP model cases and 4/4 SDK retry cases | Recorded fixtures via Python SDK 3.2.2. Normalization, tolerances and tie rules apply. The runner sets `REEF_LEGACY_I8=1` for raw signed-byte vector output. The default wire encoding uses little-endian float32 even for i8 and is unit-tested separately. Do not claim 121 default-mode matches. |
| Node SDK 2.14.0 smoke and retry cases | Checks writes, search, metadata, polling and 429 retries. The tests cover a subset of client behavior. |
| 12 Lean theorems and 7,203 executable comparisons | See [Reef.lean](proofs/Reef.lean). Three initial states times seven operations to the fourth power. Model properties include rollback, independent updates, reference survival and shard-local top-k. The comparison checks acceptance and final values for bounded traces. No proof covers the complete service, SQLite, ranking arithmetic or uptime. |
| Earlier expanded run of 16,384 transitions and 3,000 HTTP mutations | Larger than CI defaults. Rerun after storage, API or dependency changes. These counts describe the earlier campaign. |

Expanded replay on Linux:

```sh
REEF_TEST_SEEDS="$(seq -s, 0 31)" REEF_TEST_STEPS=512 python -m pytest -q tests/test_simulation.py
REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000 python -m pytest -q tests/test_wire_fuzz.py
python -m pytest -q tests/test_crash.py tests/test_storage_edges.py tests/test_layout.py tests/test_contract.py
```

The [TigerBeetle-inspired approach](VERIFICATION.md) uses deterministic choices, a dictionary oracle and real subprocess exits around WAL commits. Record commit, Python version, seed, operation index and failing body. Replay through the failing step with the step count set to index plus one. Reduce the case to a permanent regression test. The OS scheduler, physical power loss and distributed consensus are outside this model.

## Remaining work in recommended order

| Priority | Task and acceptance criteria |
| --- | --- |
| 1 | **Establish a baseline.** Measure a seeded representative corpus at 10k and 100k rows first. Record dimensions, filter selectivity, top-k, batch sizes, concurrency, host, cold and warm p50/p95/p99, peak RSS, disk, throughput and recall. Expand to 1M and 10M only with sufficient resources. Compare default and legacy wire formats separately. |
| 2 | **Compare Blowfish.** Native startup, auth, write, ANN, BM25 and persistence were smoke-tested. Recheck hybrid queries with explicit limits, SDK behavior, S3 and restore. Run the separate Docker workflow with `indexed_smoke=true`. |
| 3 | **Measure contention.** Provider calls on the HTTP write path and centroid training now run outside the write transaction. Measure unrelated writer latency during first training, retraining and startup backfill. Query-time model calls can retain a read snapshot. |
| 4 | **Bound search memory.** Restore partition-at-a-time execution for sharded fallback queries and bound exact vector allocations. Extend the existing scalar oracle in `tests/oracle/`. |
| 5 | **Reduce text search costs.** Preserve global corpus statistics when filtering. Compare indexed results with the existing scan on mixed-language documents, updates, deletes, copies and restarts. |
| 6 | **Close remaining semantics.** Test CJK segmentation, stemming, Unicode highlight offsets, conditional updates and model projections against authorized reference fixtures. Improve explain plans, warm pinned snapshots, measure pin readiness, and test async recovery across namespace deletion and recreation. Current explain output simplifies reranking and warm hints read SQLite pages. |
| 7 | **Scope infrastructure separately.** Constant-time branches, distributed indexing and replication, managed IAM/KMS, automatic cross-region recovery, continuous sampling and production-scale operations remain open. No multi-node guarantees have been established. |

## Operations and safety

Keep loopback binding until TLS, access controls and request limits are in place. See [README](README.md) for `compose.access.yaml`, `compose.keys.yaml`, provider settings and backup commands. Use the SQLite online backup CLI against the running service. Check exit status, protect snapshots and keep an off-host copy with separately recoverable keys. Restore into an isolated database and compare known IDs, vectors, branch ownership and encrypted reads before relying on backups. Never use a production volume for a destructive test. Keep credentials, model tokens, databases and generated corpora out of Git.

Public references include [API overview](https://turbopuffer.com/docs/api-overview), [changelog](https://turbopuffer.com/docs/roadmap), [limits](https://turbopuffer.com/docs/limits), [CMU talk](https://turbopuffer.com/blog/video-andy-pavlo-cmu), [Notion talk](https://turbopuffer.com/blog/video-data-council-notion), [native filtering](https://turbopuffer.com/blog/native-filtering) and [continuous recall](https://turbopuffer.com/blog/continuous-recall). Check current docs when changing behavior. Record source, fixture, expected result and version for each new compatibility claim.
