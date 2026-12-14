# Reef work plan and live status

Working notes for the current improvement pass. Updated as work lands; folded into `HANDOFF.md` at the end.
Snapshots of in-progress, **unreviewed** work are pushed to branch `claude/reef-wip` so nothing is lost if a
session ends. Only reviewed and verified work goes to `reef-self-hosted`.

## Resume instructions (if a session dies)

1. `git fetch origin claude/reef-wip && git checkout reef-self-hosted && git checkout origin/claude/reef-wip -- reef`
   restores the latest snapshot into the working tree (review it before committing to `reef-self-hosted`).
2. Read this file's status table, then `reef/.agent/` (review findings, agent reports).
3. Environment: Python 3.12 venv with `requirements-dev.txt` + `ruff==0.17.7`; Lean 4.8.0 from the GitHub release
   zip; Blowfish pinned checkout for `scripts/verify.sh <checkout>`.
4. Blowfish builds natively with `ALYZE_CJK_DICTIONARIES=<dir with smartcn/nori/kuromoji .tar.gz from
   github.com/turbopuffer/alyze releases dictionaries-v1> cargo build --release -p blowfish` (7.5 min, 3.2 GB).

## Measured baseline (commit 8f3e401, 4 cores, 15 GB)

10,000 docs x 384 dims, direct engine calls: ingest 3,233 docs/s; ANN 1,140 ms; ANN+filter 997 ms; BM25 1,666 ms;
order-by 1,000 ms; delete-by-id 1,036 ms; patch-by-id 1,021 ms; single upsert 1.9 ms; peak RSS 402 MB; DB 83 MB.
Cause: every query, and every patch/delete/conditional write, scans and JSON-decodes the whole namespace
(`store.write` `needs_rows`, `Store.scan`), and BM25 re-tokenizes the whole corpus per query.

## Status (session stopped early on 2026-12-14; nothing below "done" is on `reef-self-hosted`)

| Step | What | State |
| --- | --- | --- |
| A1 | `benchmarks/` HTTP harness + 10k x 384 baseline | done, on `reef-self-hosted` |
| A2 | `tests/oracle/` independent oracle + differential tests | done, on `reef-self-hosted` |
| S1a | Point-lookup writes; embeddings outside the write lock; nulls-first asc order; reversed Product | done, on `reef-self-hosted` (delete/patch by id 912 ms -> 2-3 ms at 10k x 384) |
| P1 | Blowfish indexed deployment built and smoke-tested natively (auth, write, ANN, BM25, restart) | done; hybrid, S3, SDK suite and performance comparison still open |
| R | Code review | 5 of 6 reviewers finished (38 findings, 5 high); only writes-schema and storage were adversarially verified (all 10 confirmed). The `tests` reviewer and 3 verifiers did not run. Findings: `.agent/REVIEW-FINDINGS.md` on `claude/reef-wip` |
| S1b | `Source` abstraction through query/models/api | done, reviewed, on `reef-self-hosted` (`a7b2e58`; 350 tests) |
| S2 | Persistent vector index (`reef/index.py`, `IndexedSource`) | agent stopped mid-way; partial, unreviewed code only on `claude/reef-wip`. Treat as a draft: re-run the S2 spec (in `.agent/reef-s1b-s2-*.js`) rather than trusting it |
| S0 | Fix review findings | 10 of 38 fixed and on `reef-self-hosted` (686 tests): untyped `[]` 500s; metadata schema round-trip; duplicate IDs return 400; bounded `group_by` expansion; request bodies parsed off the event loop; linear-time Highlight sentence splitting; async operations retried after a busy lock; operations removed with their namespace and expired on poll; pinned-reader scan no longer under the global lock; stale pinned snapshot never re-installed. Remaining 28: 3 confirmed low-severity (filterable flip on long strings, attribute-limit bypass via null/[] values, copy into a pre-created namespace drops its pin) and 25 unverified (query-ranking, text, api-security incl. the legacy v1 / old 0.1.x SDK high). The `tests` reviewer never ran. Open notes: old rows holding an untyped `[]` are not migrated; a 64 MiB decoded body still costs its full memory on a worker thread |
| S3 | Attribute index for selective filters | todo |
| S4 | Persistent inverted index for BM25 | todo |
| S5 | COMPATIBILITY.md, HANDOFF/VERIFICATION/CI updates, before/after benchmarks | todo. HANDOFF.md is now stale on write contention and test counts (337 tests on `reef-self-hosted`) |

Next session, in order: (1) S1b is landed; (2) re-run S2 from its spec, using the partial `reef/index.py` only as a
starting point; (3) finish verifying and then fix the review findings, highest severity first; (4) S3, S4, S5.

Remaining high-severity review finding (unverified): legacy v1 routes reject the payloads of the old 0.1.x SDK.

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
and run the existing exact engine on them (works for any rank_by and aggregates). Property to test: true matches
are always a subset of the candidate set.

**S4 text.** `postings(name,field,term,key,tf,len)` plus per-field totals and a per-namespace doc count. BM25
trees made only of Sum/Max/Product over BM25 leaves are scored from postings to pick candidates; exact scoring
then runs in the existing code with index-provided corpus statistics. Anything else falls back. Changing a
field's text config rebuilds that field's postings in the same transaction.

## Known gaps that stay open after this pass

Range/attribute-order queries and aggregates without a selective Eq filter still scan. Branching stays O(N).
No object storage, replication or multi-node. Tokenizer parity: turbopuffer publishes its analyzer as the
`alyze` crate (github.com/turbopuffer/alyze), a better reference than the current approximations.
