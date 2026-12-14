# Reef engineering handoff

Updated 2026-12-14. Repository [fuadnafiz98/experiments](https://github.com/fuadnafiz98/experiments), branch `reef-self-hosted`, directory `reef/`. This handoff describes code at [eacaa95](https://github.com/fuadnafiz98/experiments/commit/eacaa9564240f0e4b89a27da0800fbf6cbaf372f). [That revision passed GitHub Actions](https://github.com/fuadnafiz98/experiments/actions/runs/49288898306). Subsequent handoff edits are documentation only.

## Objective and current decision

The owner wants to run existing turbopuffer clients against a self-hosted service without a paid upstream account. Preserve the HTTP contract, correctness under crashes and repeatable verification. Keep credit use low. Agree on the workload and performance target before funding distributed infrastructure. No numerical parity estimate has been measured.

Start with [the README](README.md), [verification guide](VERIFICATION.md), [CI workflow](../.github/workflows/reef.yml) and [repository instructions](../AGENTS.md). Follow the repository design rules if adding UI. The service currently has no dedicated web UI. Keep work on the feature branch unless directed otherwise.

| Revision | What changed |
| --- | --- |
| `5afbee6` | Python service, compose deployment, search API, comparison tools and separate indexed option |
| `7d38245` | Storage and models, simulations, crash testing and Lean checks |
| `6e55c73` | CI and optional manual indexed smoke job |
| `eacaa95` | API audit, independent copies, write timestamps, filters, tokenization, highlights, vector encoding, scoped grants, embedding support and async recall |

**Choose one engine per data directory.** Reef is the maintained Python implementation. It uses exact scans over SQLite and works best when the query working set fits in memory. [Indexed deployment](indexed/README.md) builds a separate MIT-licensed Blowfish service at `937ca88c61a84ae0d119417823fb36e24d83bf42` with local or S3-compatible storage. It does not accelerate the Python service. Both default to loopback port 8787. They use different formats and access controls. Export, reingest and verify IDs, schema and results before switching. Preserve the source.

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
6. **Search** — [ranking.py](reef/ranking.py), [filters.py](reef/filters.py), [text.py](reef/text.py), [cjk.py](reef/cjk.py) and [highlight.py](reef/highlight.py) implement distance, sparse ranking, late interaction, BM25, boosts, filters, text analysis and passage offsets. Dense ANN and kNN share exhaustive scoring. BM25 recomputes corpus statistics. Preserve deterministic tie ordering, pre-filter semantics, Unicode offsets and vector precision across optimizations.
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
| 191 pytest tests and 12 subtests passed on the last code pass | Local unit, property, HTTP, recovery and integration checks. One Starlette/AnyIO deprecation warning was observed. |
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
| 2 | **Verify the indexed option before building another index.** The previous local Rust build ran out of disk. Run the manual GitHub Actions workflow on this branch with `indexed_smoke=true` on a sufficiently large runner. Verify auth, write, ANN and BM25, then independently test persistence across restart, restore and optional S3. Capture build size and timings. Standard CI skips this job. |
| 3 | **Reduce write contention.** Provider calls can run while SQLite holds the writer lock. Prepare embeddings before taking the lock, revalidate schema, key layout, read-only state and conditions within the transaction, then atomically commit or retry. Test a stalled provider alongside an unrelated namespace write and a concurrent schema change. Preserve rollback and avoid duplicate provider calls on retries. |
| 4 | **Bound search memory and validate independently.** Extend streaming top-k where safe. Add an independent scalar distance and filter oracle with duplicate distances, nulls, selective filters, mixed dimensions, deletes and branches. For ANN measure recall against the oracle. Compare exact ordered IDs and score tolerances for exact paths. |
| 5 | **Choose an indexing architecture from measurements.** If the standalone engine falls short, prototype persistent ANN and inverted text indexes in Reef. Version indexes by committed generation, merge recent changes and tombstones, handle branch isolation, rebuild after failure and fall back to exact scans on mismatch. Test crash points before and after publication. |
| 6 | **Close remaining semantics.** Test CJK segmentation, stemming, Unicode highlight offsets, conditional updates and model projections against authorized reference fixtures. Improve explain plans, warm pinned snapshots, measure pin readiness, and test async recovery across namespace deletion and recreation. Current explain output simplifies reranking and warm hints read SQLite pages. |
| 7 | **Scope infrastructure separately.** Constant-time branches, distributed indexing and replication, managed IAM/KMS, automatic cross-region recovery, continuous sampling and production-scale operations remain open. No multi-node guarantees have been established. |

## Operations and safety

Keep loopback binding until TLS, access controls and request limits are in place. See [README](README.md) for `compose.access.yaml`, `compose.keys.yaml`, provider settings and backup commands. Use the SQLite online backup CLI against the running service. Check exit status, protect snapshots and keep an off-host copy with separately recoverable keys. Restore into an isolated database and compare known IDs, vectors, branch ownership and encrypted reads before relying on backups. Never use a production volume for a destructive test. Keep credentials, model tokens, databases and generated corpora out of Git.

Public references include [API overview](https://turbopuffer.com/docs/api-overview), [changelog](https://turbopuffer.com/docs/roadmap), [limits](https://turbopuffer.com/docs/limits), [CMU talk](https://turbopuffer.com/blog/video-andy-pavlo-cmu), [Notion talk](https://turbopuffer.com/blog/video-data-council-notion), [native filtering](https://turbopuffer.com/blog/native-filtering) and [continuous recall](https://turbopuffer.com/blog/continuous-recall). Check current docs when changing behavior. Record source, fixture, expected result and version for each new compatibility claim.
