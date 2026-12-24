# Reef work plan and live status

> This file is history. The current plan is the [improvement plan](docs/IMPROVEMENT-PLAN.md) with its [roadmap](docs/SINGLE-INSTANCE-ROADMAP.md). Which packages are done, which targets were missed, which findings are open and what to do first is in [HANDOFF.md](HANDOFF.md#state-2026-12-24-commit-37b8b9d). The performance work that this file defers was done in 2026-12 by packages P11 to P74.

## Priority before the improvement plan (2026-12-19)

Keep the service in Python. Use [the current compatibility audit](COMPATIBILITY.md) and [the replay corpus](docs/PYTHON-CONTRACT.md) for future changes. Defer performance work, the Rust migration and distributed replication. The highest-value remaining evidence is a comparison against authorized hosted responses for CJK analysis, null datetime scoring, vector column packing, metadata and query validation. Keep the local single-instance behavior explicit where cloud services are unavailable.

## Status (2026-12-19)

The tree at 16b0e2a is described in [HANDOFF.md](HANDOFF.md), including the remaining work in priority order. Open review findings with their status are in [docs/REVIEW-2.md](docs/REVIEW-2.md). The step table and measurements below are a history of how the engine got here; current figures are in [benchmarks/results/single-instance.md](benchmarks/results/single-instance.md).

## Resume safely

Start from `reef-self-hosted` and compare it with `reef-checkpoint-6df9698` before resuming. Use `git log --oneline --left-right origin/reef-self-hosted...origin/reef-checkpoint-6df9698` after fetching. The older claude/reef-wip branch predates reviewed fixes. Keep the current files when inspecting historical reports.

Read [HANDOFF.md](HANDOFF.md) and [VERIFICATION.md](VERIFICATION.md) for setup and commands. The [checkpoint review](docs/review-6df9698/README.md) records the findings against 5c414b3.

## Measured baseline (commit 8f3e401, 4 cores, 15 GB)

10,000 docs x 384 dims, direct engine calls: ingest 3,233 docs/s; ANN 1,140 ms; ANN+filter 997 ms; BM25 1,666 ms;
order-by 1,000 ms; delete-by-id 1,036 ms; patch-by-id 1,021 ms; single upsert 1.9 ms; peak RSS 402 MB; DB 83 MB.
Cause: every query, and every patch/delete/conditional write, scans and JSON-decodes the whole namespace
(`store.write` `needs_rows`, `Store.scan`), and BM25 re-tokenizes the whole corpus per query.

## Implementation status

| Step | What | State |
| --- | --- | --- |
| A1 | `benchmarks/` HTTP harness + 10k x 384 baseline | done |
| A2 | `tests/oracle/` independent oracle + differential tests | done |
| S1a | Point-lookup writes; embeddings outside the write lock; nulls-first asc order; reversed Product | done (delete/patch by id p50 1,039 / 1,018 ms in baseline-10k-384.json -> 4.31 / 4.12 ms in s2-10k-384.json, over HTTP at 10k x 384) |
| S1b | `Source` abstraction through query/models/api | done |
| S2 | Persistent vector index (`reef/index.py`, `IndexedSource`) | done. 10k x 384 over HTTP, p50: ANN 1,225 -> 25 ms, kNN 1,162 -> 35 ms, restart first query 1,518 -> 36 ms. Costs and gaps below |
| S0 | Review findings | The initial ten fixes were followed by fixes for filtering long strings, undeclared null fields, pin preservation and v1 wire handling. See [original findings](docs/REVIEW-FINDINGS.md) and [index review](docs/INDEX-REVIEW.md) for the historical reports. |
| S5 | [Compatibility audit](COMPATIBILITY.md) and migration fixtures | 251 verified, 10 partial, 2 missing at that time; 253, 9 and 2 now. Verification includes three Lean models and replay comparison. |
| P1 | Blowfish built and smoke-tested natively (auth, write, ANN, BM25, restart) | [Local comparison, hybrid, Python SDK smoke and restore measured](benchmarks/results/single-instance.md). Full SDK parity remains unverified. |
| R | Code review | 5 of 6 reviewers finished; the `tests` reviewer and 3 verifiers never ran |
| S3 | Attribute index for selective filters | [Implemented and measured](benchmarks/results/s3-10k-384.md). Tenant recall@10 reached 1.00 on the 10k sample. |
| S4 | Persistent inverted index for BM25 | [Implemented and measured](benchmarks/results/s4-10k-384.md). Includes selective filtering, composite BM25 and transactional maintenance. |

The training lock and initial migration changes are in 494fde0. The v1 tests use replayed payloads. Validate against an actual 0.1.x client when available. Further verification should cover sharded memory under fallback, query-time provider latency under WAL readers and performance at larger sizes.

### S2 historical measurements before the attribute index

- Database 79 -> 124.5 MB (+57%) at 10k x 384: the float32 sidecar duplicates vectors already in the JSON payloads.
- Indexed ingest about 26% slower in-process (3,370 -> 2,484 docs/s); point upsert p50 3.9 -> 6.1 ms; ingest peak
  RSS 120 -> 198 MB.
- Filtered ANN is the weak spot until S3: 1%-selective filter p50 193 ms with recall@10 0.86; top-100 with that
  filter about 1.1 s (budget fallback to the scan). 5%-selective (category; s2 JSON selectivity 0.050): 54 ms, recall@10 0.96, recall@100 0.87.
- `min_probes` is 32, not the planned 8: the compat `ann_recall` fixture failed at 8.
- At S2, BM25, order-by and aggregate queries still scanned (S3 and S4 later added attribute and BM25 postings; see README for the shapes that still scan); unpinned indexed namespaces no longer use the snapshot cache.
- `IndexedSource.select` falls back to the full scan only on `ann.Fallback` (and `text_index.select` on its own
  fallback or a `ValueError`); any other error, including a SQLite error, propagates. A fallback is silent. Tests assert `examined < docs` to catch that.
- Untested paths: signature-change rebuild inside a write, `filter_budget` fallback, predicate raising mid-walk.
- A namespace first created by `POST /schema` or while `REEF_INDEX=0` is indexed only at the next process start
  (`index.backfill`), which rebuilds each such namespace in one write transaction and delays startup.
- `python -m reef.index check|rebuild --db <path>` verifies or rebuilds; `REEF_INDEX=0` disables and drops.
- Dot products now use `np.einsum`, so `$dist` can differ from earlier builds in the last ulp.

### Deep review of the vector index (2026-12-15; three reviewers, every finding re-verified)

Fixed: a stale index was trusted after documents were changed by a build that does not maintain it (now counted
by triggers on `docs`; unaccounted changes make the index untrusted and the next write rebuilds it); `"filters":
null` and `/_debug/recall` without filters never used the index, so recall always read 1.0; after a bulk load most
vectors stayed in the unclustered generation 0; `exhaustive_search_count` and billed bytes were double-counted when
one request both fetched by key and scanned; `python -m reef.index rebuild` aborted on an encrypted namespace
without keys and crashed on an unknown namespace; recall ignored pins.

Open (all confirmed; details in `.agent/INDEX-REVIEW.md` on `claude/reef-wip`):

- (Since fixed in 494fde0: training runs after commit, outside the lock.) k-means training runs inside the write transaction: the write that crosses a 4x growth threshold held the global
  write lock for 4.3 s at 64k x 384, and larger namespaces could exceed the 15 s busy timeout (503 for other
  writers). The first training now also drains generation 0 in that same transaction. Fix: train outside the lock.
- Indexed sharded namespaces lose the one-shard-at-a-time memory bound on exact kNN and on any fallback.
- Rebuild/backfill holds all of a namespace's vectors in memory inside one write transaction.
- Branching now copies the whole vector sidecar (much more space and time than the mapping-only branch).
- A filter that raises only on some rows (`$ref_new`, `Lt` with `[null]` on arrays) returns 200 on the indexed path
  and 400 on the exhaustive path.
- Indexed queries keep the read transaction open across query-time embedding/rerank provider calls.
- `$dist` can differ in the last bits for euclidean vectors wider than 8,192 dims.
- `python -m reef.index --db <typo>` creates an empty database. (Since fixed: a missing path is a usage error and `check` opens the file read-only, 851e6fd.)

## Design decisions

**Derived indexes live in the same SQLite database and are maintained inside the write transaction.** This gives
crash atomicity, snapshot isolation and branch copies for free and needs no new native dependency. Payload bodies
stay the source of truth and are unchanged; every index is rebuildable and has a verifier that recomputes it from
documents. The exhaustive scan stays as fallback and as test reference. Encrypted namespaces are not indexed
(terms and vectors would leak); they use the exhaustive path. Any write that does not maintain the index must
drop the namespace's index marker so a stale index is never trusted.

**S1a writes.** Replace the eager `rows` dict in `store.write` with a lazy mapping: point `SELECT` by key (cached)
for id-based operations, full scan only for filter operations and dropped attributes. Embeddings: a `prepare`
step in a read transaction merges the schema, runs `auto_embed` with no lock held, then the write transaction
re-derives the schema and compares the embed-source signature; mismatch retries (bounded). Under the lock the
provider is never called for a prepared write. API and legacy routes share one `store.submit` helper.

**S1b Source.** `query._single`, `_fuse`, `models.search` take a source instead of a row list:
`select(body) -> (rows, corpus)` and `lookup(ids)`. `ListSource` is today's behaviour. `IndexedSource` returns a
candidate subset that provably contains the answer, then the existing exact code ranks/projects it, so output
formatting has one implementation. Contract: indexed result == exhaustive result for every non-ANN query.

**S2 vectors.** `vectors(name,col,key)->float32 blob` (lossless: stored values are already f32/f16/i8
representable). IVF: centroids trained by k-means on a sample when the vector count first exceeds ~2,000 and
again at 4x growth (k ~ 2*sqrt(N)). Prototype showed incremental bisecting splits give recall 0.70 vs 0.88 for
trained k-means at equal probe budget on overlapping clusters, so splits were rejected. Retraining is
incremental and transactional: new centroids form generation g+1; each later write migrates a bounded chunk
from g to g+1; queries probe both generations until g is empty. No background thread, deterministic, crash-safe.
`ivf(name,col,gen,cluster,key)` narrow rows plus a covering key index for deletes. kNN = exact over the sidecar.
ANN = probe nearest clusters. Filters: walk candidates in distance order, fetch payloads in chunks, apply the
compiled predicate, expand probes until enough pass; over budget falls back to the exhaustive scan.

**S3 attributes.** `attrs(name,field,value,key)` for filterable string/int/uint/uuid/bool scalars and array
elements. Planner derives a superset key set for Eq/In/Contains/ContainsAny/And/Or; if small, fetch those rows
and run the existing exact engine on them. BM25 and computed attributes bypass this shortcut. Property to test: true matches
are always a subset of the candidate set.

**S4 text.** `postings(name,field,term,key,tf,len)` plus per-field totals and a per-namespace doc count. BM25
trees made only of Sum/Max/Product over BM25 leaves are scored from postings to pick candidates; exact scoring
then runs in the existing code with index-provided corpus statistics. Anything else falls back. Changing a
field's text config rebuilds that field's postings in the same transaction.

## Known gaps that stay open after this pass

Range/attribute-order queries and aggregates without a selective Eq filter still scan. Branching stays O(N).
No object storage, replication or multi-node. Tokenizer parity: turbopuffer publishes its analyzer as the
`alyze` crate (github.com/turbopuffer/alyze), a better reference than the current approximations.

## Single-instance follow-up

The initial text index at `da3217d` incurred a namespace scan on each document replacement. The fix at `1da22d1` selects the two existing key indexes directly. The [comparison](benchmarks/results/s4-10k-384.md) includes the original scan implementation, the first postings implementation and the fix. The [verification guide](VERIFICATION.md) covers correctness and the SQLite instruction-count regression.

[Single-instance results](benchmarks/results/single-instance.md) cover 10k and 100k, native Blowfish, writer contention and the common-term BM25 fixes. Prioritize as listed in [HANDOFF.md](HANDOFF.md#older-open-work): exact vector memory, startup and maintenance work off the request path, ANN recall on non-clustered data (including category-filtered recall@100), write-side budgets and text-index fallbacks. Repeat on persistent storage with application queries before sizing a deployment. Distributed replication is outside the current scope.
