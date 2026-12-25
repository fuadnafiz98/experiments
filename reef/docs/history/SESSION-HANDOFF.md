> **Historical (2026-12-18).** Superseded by [HANDOFF.md](../../HANDOFF.md) and [docs/history/REVIEW-2.md](REVIEW-2.md); figures and open items below describe the tree before 851e6fd and are not maintained.

# Reef session handoff (2026-12-18)

For the next agent. Repository `fuadnafiz98/experiments`, branch `reef-self-hosted`, directory `reef/`.
Head when this was written: the commit that adds this file, directly after `5c414b3`. The working tree is clean and
nothing is running.

Read in this order: this file, [PLAN.md](PLAN.md) (design decisions, measured costs, open items),
[COMPATIBILITY.md](../../COMPATIBILITY.md) (per-feature API coverage), [HANDOFF.md](../../HANDOFF.md) (original architecture
walkthrough, with a status section added on 2026-12-14), [VERIFICATION.md](../../VERIFICATION.md).

## Your first task: review this session's work before building on it

Do this before any new feature work. The owner asked for it explicitly.

The session started at `8f3e401`. Everything after it is listed under "What landed". Review it as a sceptic:

```bash
git log --oneline 8f3e401..HEAD -- reef
```

```bash
git diff 8f3e401..HEAD -- reef/reef reef/tests
```

What to check, most important first:

1. **The last commit before this file, `5c414b3`, was written and verified by one agent with no second reviewer.**
   Every earlier commit was written by one agent and read line by line by another. This one was not. It adds
   triggers on `docs` that count changes per indexed namespace (`index_meta.changes`), an `ALTER TABLE` migration
   in `index.install`, a rule in `index.update` that rebuilds when the count does not match the write, an
   immediate drain of IVF generation 0 at first training, a change to how `IndexedSource` counts examined rows,
   and CLI changes. Questions to answer:
   - Is `removed + len(changed)` in `store.write` always equal to the number of `docs` rows the write inserted and
     deleted? Any write path where it is not causes a full index rebuild on every such write (slow, not wrong).
     Look at filter deletes, patches, conditional writes, `copy_from_namespace` into an existing namespace, and
     branch creation.
   - Does `index.clone` behave when the destination already has an `index_meta` row?
   - The first training now moves every vector in one write transaction. How long does that hold the write lock
     at 100k and 1M vectors?
2. **`reef/reef/index.py` as a whole.** It is the largest and newest module. A three-reviewer pass found 14 real
   defects in it; six are fixed, eight are open (listed below and in [docs/history/INDEX-REVIEW.md](INDEX-REVIEW.md)).
   Assume there are more.
3. **Changes that touched existing tests.** No assertion was weakened, but confirm it:
   - `tests/test_contract.py::test_recall_detects_lost_candidate` gained `REEF_INDEX=0`.
   - `tests/test_write_contract.py` and `tests/test_write_path.py` had request bodies and one random generator
     changed so they no longer repeat an ID inside one write (duplicate IDs now return 400).
   - `tests/test_simulation.py` gained an index-verifier assertion at every step.
   - `tests/test_oracle.py` lost four expected-failure markers when the two ranking bugs they tracked were fixed.
4. **Behaviour changes a client could notice** (listed under "Behaviour changes").
5. **Claims that were not independently re-measured** (listed under "What is not verified").

Reproduce the evidence yourself; do not trust the numbers in this file:

```bash
ruff check . && ruff format --check .
```

```bash
python -m pytest -q
```

```bash
python -m scripts.check_refinement
```

```bash
python -m scripts.compat /path/to/pinned/blowfish
```

```bash
REEF_TEST_SEEDS="$(seq -s, 0 31)" REEF_TEST_STEPS=512 python -m pytest -q tests/test_simulation.py
```

```bash
REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000 python -m pytest -q tests/test_wire_fuzz.py
```

Expected at `5c414b3`: 745 tests pass, Lean and SQLite agree on 7,203 traces, compatibility 121/121 with models
7/7 + 7/7 and retries 4/4, simulation 32 passed. The 3,000-step fuzz last ran at `aac6691`; at `5c414b3` only 1,500
steps were run.

## Environment setup

- Python 3.12 venv: `pip install -r requirements-dev.txt ruff==0.17.7`.
- Lean 4.8.0: use the `.zip` from the GitHub release (the `.tar.zst` needs zstd).
- Blowfish (pinned `937ca88c61a84ae0d119417823fb36e24d83bf42`): `git clone` then
  `git fetch --depth 1 origin <sha>`; the codeload tarball returned 403. Its checkout also holds the API reference
  used for the compatibility matrix, `docs/research/turbopuffer-api.md`.
- To build Blowfish natively: fetch the smartcn, nori and kuromoji tarballs from the `turbopuffer/alyze` release
  `dictionaries-v1`, then `ALYZE_CJK_DICTIONARIES=<dir> cargo build --release -p blowfish` (7.5 minutes, 3.2 GB).
- The compatibility harness uses fixed ports 18787-18789 and 18897-18898; do not run two copies at once.
- turbopuffer.com was not reachable from the cloud session, so nothing here was checked against the live docs.

## What landed (all on `reef-self-hosted`)

| Commit | What |
| --- | --- |
| `c9ffbd7` | `PLAN.md`: measured baseline and plan |
| `e6c082f` | `benchmarks/` HTTP harness with a 10k x 384 baseline; `tests/oracle/` independent oracle and differential tests |
| `b055a66` | ID-based writes use point lookups (`store.Rows`); embedding provider calls moved outside the SQLite write lock (`Store.submit`, `Store.prepare`); ascending order puts nulls first; `["Product", expr, weight]` accepted |
| `a7b2e58` | `reef/source.py`: queries read through a row source so an index can supply candidate subsets. No behaviour change |
| `e864b92` | Review fixes: untyped `[]` followed by a scalar no longer causes 500s; metadata schema round-trips into a write; duplicate IDs in one write return 400 |
| `9e42215` | Review fixes: `group_by` expansion capped at 10,000 combinations per row; request bodies decoded and parsed off the event loop; highlight sentence splitting made linear |
| `24d8221` | Review fixes: background operations retry a busy write lock and stay recoverable; operation results removed with their namespace; pinned-reader cold load no longer holds the global lock; stale pinned snapshots never cached |
| `aac6691` | Persistent vector index (`reef/index.py`, `IndexedSource`), `COMPATIBILITY.md`, `HANDOFF.md` status section |
| `5c414b3` | Six vector-index review fixes (see "Your first task") |

Root cause that drove the work: at `8f3e401` every query and every patch, delete or conditional write scanned and
JSON-decoded the whole namespace, about 1 s per operation at 10k x 384.

### Measured results (10k docs x 384 dims, 4 cores, over HTTP, p50)

| Operation | `8f3e401` | Now | Note |
| --- | ---: | ---: | --- |
| Delete or patch by ID | 912 ms | 2-3 ms | |
| ANN | 1,225 ms | 25 ms | recall@10 1.0, recall@100 0.997 |
| kNN (exact) | 1,162 ms | 35 ms | identical to the exhaustive result |
| ANN, 10%-selective filter | 1,129 ms | 54 ms | recall@10 0.96, recall@100 0.87 |
| ANN, 1%-selective filter | 1,033 ms | 193 ms | recall@10 0.86; top-100 about 1.1 s |
| First query after restart | 1,518 ms | 36 ms | |
| BM25, order-by, aggregates | about 1-1.7 s | unchanged | still full scans |

Costs of the vector index: database 79 -> 124.5 MB (+57%), in-process indexed ingest about 26% slower, point upsert
p50 3.9 -> 6.1 ms, ingest peak RSS 120 -> 198 MB. These index numbers were measured at `aac6691` and not re-run
after `5c414b3`. Result files: `benchmarks/results/`.

### How the vector index works

Same SQLite database, maintained inside each write transaction, so it commits or rolls back with the documents.
`vectors` holds a float32 copy of each dense vector; `ivf` assigns each vector to a k-means cluster; `centroids`
holds the trained centres per generation. Centroids are trained at 2,000 vectors and again at each 4x growth;
later generations migrate 2,000 rows per write. kNN reads the sidecar exactly. ANN probes the nearest clusters
(at least 32, or 8% of them). Filtered queries walk candidates in distance order, fetch documents in chunks, and
fall back to the full scan after 20,000 fetches. Encrypted and pinned namespaces are never indexed. `REEF_INDEX=0`
disables and drops the index; `REEF_ANN_PROBES=all` makes ANN exact; `python -m reef.index check|rebuild --db
<path>` verifies or rebuilds. Design reasoning: PLAN.md, "Design decisions".

## Behaviour changes a client could notice

- A document ID repeated anywhere in one write request now returns 400 (previously the last one won silently).
- An untyped empty array is stored as null.
- `group_by` that expands to more than 10,000 combinations for one row returns 400.
- Ascending attribute order returns null and missing values first.
- `billable_logical_bytes_queried` for ID-based conditional and patch writes counts only the rows read.
- A background operation that fails with an unexpected error is recorded as finished with a 500 error, where it
  used to stay "running" forever.
- `$dist` can differ from earlier builds in the last bits (dot products now use `np.einsum`).
- Unpinned, unencrypted namespaces no longer use the in-memory snapshot cache for any query.
- On first start after upgrading, every existing unindexed namespace is indexed before the server accepts
  requests (one write transaction per namespace).

## What is not verified

- Only one dataset size was benchmarked (10k x 384). No 100k or 1M numbers exist.
- The index benchmark was run by the implementing agent; the reviewer re-ran tests, not the benchmark.
- Four tests added for the pinned-reader fixes were never run against the old code, so it is unproven that they
  would have caught the bugs.
- Blowfish: only auth, write, ANN, BM25 and restart persistence were exercised. An RRF hybrid query was rejected
  with "ranked queries require top_k or limit" and was not retried. S3 storage, the SDK suite against Blowfish
  and any Reef-versus-Blowfish performance comparison were not done.
- The compatibility matrix was built from the pinned Blowfish copy of the API reference, not the live docs. Its
  121 fixtures run with `REEF_LEGACY_I8=1`.
- `HANDOFF.md` below its 2026-12-14 status section, and `VERIFICATION.md`, still describe the original state
  (191 tests, write contention as an open problem). They were not rewritten.
- The CI workflow was not changed. The new tests run under plain `pytest`, so CI covers them, but this was not
  confirmed with a CI run after `8f3e401`.

## What is left, in recommended order

1. **Train centroids outside the write lock.** k-means runs inside the write transaction. A write crossing a
   growth threshold held the global write lock for 4.3 s at 64k x 384; larger namespaces can exceed the 15 s busy
   timeout and give other writers 503. `5c414b3` made the first training heavier by draining generation 0 in the
   same write. Read the sample in a read transaction, train, then publish in a short write transaction that
   rechecks the count and generation.
2. **Attribute index (planned as S3).** `attrs(name, field, value, key)` for filterable scalars and array
   elements; the planner derives a superset of matching keys for Eq/In/Contains/And/Or and the existing exact
   engine ranks them. This fixes the weak filtered-ANN numbers and speeds up filter-only queries.
3. **BM25 inverted index (planned as S4).** `postings(name, field, term, key, tf, len)` with corpus statistics
   from the index. BM25 still re-tokenizes the whole corpus on every query.
4. **Remaining index review findings** ([docs/history/INDEX-REVIEW.md](INDEX-REVIEW.md), all confirmed):
   - sharded namespaces lose the one-shard-at-a-time memory bound on exact kNN and any fallback;
   - rebuild and startup backfill hold all of a namespace's vectors in memory in one write transaction;
   - a branch now copies the whole vector sidecar;
   - a filter that errors only on some rows returns 200 through the index and 400 through the scan;
   - indexed queries keep the read transaction open across query-time embedding and rerank calls;
   - `$dist` last-bit differences above 8,192 dimensions; `--db <typo>` creates an empty database.
5. **Remaining general review findings** ([docs/history/REVIEW-FINDINGS.md](REVIEW-FINDINGS.md); 38 findings, 10
   fixed). Three open ones are confirmed and low severity: enabling `filterable` over existing long strings; the
   1,024-attribute limit bypassed by null or `[]` values; copy into a pre-created namespace drops its pin. The
   other 25 were never adversarially verified, so verify each before fixing. Start with the high-severity one:
   legacy v1 routes reject the payloads the 0.1.x SDK sends. The test-quality reviewer never ran.
6. **Vector index follow-ups.** Cut the storage overhead (the sidecar duplicates vectors already in the JSON
   payloads); batch the per-row lookup of the old vector in `index._apply`; add tests for the signature-change
   rebuild, the filter-budget fallback and a predicate raising mid-walk; index namespaces created through
   `POST /schema` without waiting for a restart; narrow the `except Exception` in `IndexedSource.select`, which
   currently turns any index bug into a silent full scan.
7. **Compatibility gaps** from `COMPATIBILITY.md`: 8 missing features (base64 `upsert_columns.vector`, 409 during
   index build, 429 at 16 concurrent queries, cross-org and cross-region copy, deprecated `["Count", "attr"]`,
   `reranking_tokens`/`reranking_ms`, `DELETE .../index`) and 14 partial ones.
8. **Benchmarks at 100k and 1M**, then a Blowfish comparison on the same data, before deciding how much further to
   push the SQLite-based indexes.
9. **Unchanged from the original handoff:** bounded-memory execution for scans, constant-time branching, object
   storage, replication. Tokenizer parity: turbopuffer publishes its analyzer as the `alyze` crate, a better
   reference than the current approximations.

## Working rules used this session

- A planning and reviewing agent wrote a precise spec per step; an implementing agent wrote the code; the reviewer
  read the whole diff and re-ran every check before anything was committed. Keep doing this, and get a second
  reader for `5c414b3`.
- Unreviewed work was snapshotted to branch `claude/reef-wip` and never committed to `reef-self-hosted`. That
  branch also holds agent reports, task specs and workflow journals under `reef/.agent/`.
- No test was removed or weakened to make a check pass.
- No pull request was opened; the owner did not ask for one.
