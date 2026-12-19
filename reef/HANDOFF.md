# Reef engineering handoff

Work in `reef/` on the [reef-self-hosted branch](https://github.com/fuadnafiz98/experiments/tree/reef-self-hosted/reef). Check `git status -sb` before resuming. This file describes the tree at `16b0e2a` plus the benchmark, documentation and demo commit that follows it. The [work plan](PLAN.md) holds design decisions and the step history, the [second independent review](docs/REVIEW-2.md) holds every open finding with a status line, and [SESSION-HANDOFF.md](SESSION-HANDOFF.md) is historical.

## Objective

The owner wants to run existing turbopuffer clients against a self-hosted service without a paid upstream account. The target is a single-instance production service: one Python process serving one SQLite database on one host. Preserve the HTTP contract, correctness under crashes and repeatable verification. Multi-node operation, object storage and replication are out of scope; the separate [indexed deployment](indexed/README.md) (Blowfish) is the option for larger data.

## Status at 16b0e2a

* **Tests:** `python -m pytest -q` passes 895 tests and 12 subtests in about 60 s on a 4-core machine (2026-12-19, including two new benchmark tests added in the following commit; 893 at 16b0e2a itself). `python -m scripts.check_refinement` agreed on 7,203 / 2,187 / 1,248 Lean comparisons in both review-2 fix runs. The 121-fixture SDK comparison (`scripts/compat.py`) was last run on 2026-12-14 and was not re-run after 851e6fd or 16b0e2a.
* **Compatibility:** the original 263-row catalog has 251 verified, 10 partial and 2 missing rows ([COMPATIBILITY.md](COMPATIBILITY.md)). A 25-row sample of verified rows was re-probed on 2026-12-19 and held.
* **Review 2:** of 90 findings, 35 are fixed, 25 partly fixed and 30 open ([table](docs/REVIEW-2.md#status-after-the-review-2-fixes-2026-12-19)). 851e6fd hardened the request path and index maintenance; 16b0e2a fixed query semantics and access gaps, added the query deadline and split the index module.
* **Accuracy:** ANN is exact for vector columns up to `REEF_ANN_EXACT_BELOW` (default 100,000) through a bounded-memory sidecar scan. Above that it probes IVF clusters and is approximate: recall@10 was 1.00 on the clustered benchmark corpus and 0.31 on independent Gaussian vectors at 100k x 384. `REEF_ANN_PROBES` forces probing; `kNN` is always exact ([measurements](benchmarks/results/single-instance.md), `benchmarks/results/r3-*.json`). BM25 rankings match an independent numpy oracle.
* **Operations:** see [Running Reef in production](README.md#running-reef-in-production-single-instance) for sizing, every setting, upgrades, backups, health checks and limits.
* **After 484a94d:** startup recovery and index backfill run in the background after the port opens (`maintenance.Startup`, `x-reef-startup` on `/healthz`); `GET /metrics` (Prometheus text) and a `reef.access` log line per request (`metrics.py`); SQLITE_FULL maps to HTTP 507, new databases use incremental auto-vacuum, and `python -m reef.maintenance stats|vacuum` exists; SIGTERM finishes in-flight writes and checkpoints the WAL; exact kNN reads the sidecar in batches of 8,192 rows; `/_debug/recall` computes ground truth from the sidecar on indexed namespaces. Reports: `docs/reports/r2-recall-memory.md`, `docs/reports/r2-ops.md`. `single-instance.md` and `docs/REVIEW-2.md` status lines predate these changes.

## Module layout

| Module | Role |
| --- | --- |
| `api.py`, `legacy.py`, `access.py` | FastAPI routes (v2 and legacy v1), body limits, error mapping, `/healthz` probe, grants |
| `admission.py` | Lean-checked per-namespace `QueryGate` (16 slots) and the process-wide `QueryLimit` (executing and waiting caps) |
| `deadline.py` | Cooperative per-query deadline (`REEF_QUERY_TIMEOUT_SECONDS`), checked in filter, ranking, aggregate and highlight loops |
| `config.py` | `env_int` for integer settings, `db_path()`, `index_settings` |
| `store.py` | SQLite WAL transactions, writes, copies, WAL checkpoints, the `<db>.lock` process claim, admission composition |
| `writes.py`, `schema.py` | Write staging and validation; schema inference, types, limits and encoding |
| `query.py`, `ranking.py`, `filters.py`, `aggregate_expr.py`, `highlight.py`, `text.py`, `cjk.py` | Query evaluation over a row source |
| `source.py` | `ListSource` (decoded rows) and `IndexedSource` (index-backed candidates with scan fallback) |
| `index.py` | Index lifecycle: install, update per write, rebuild, clone, startup backfill, verify |
| `index_meta.py` | Index format (4), metadata, signature, validity |
| `ivf.py` | Vector sidecar, k-means training, publication, generation-0 drain |
| `ann.py` | ANN/kNN candidate planning and the filtered IVF walk |
| `attributes.py`, `text_index.py` | Attribute postings for selective filters; BM25 postings and statistics |
| `index_cli.py` | `python -m reef.index check|rebuild` (check is read-only) |
| `readers.py`, `layout.py` | Pinned reader pools; shard layout and payload encryption |
| `models.py` | Embedding and reranking providers, `search()` entry point |
| `operations.py`, `recall.py`, `backup.py` | Async copies and recalls with startup recovery; `/_debug/recall`; online backup |

Invariants to keep: failed batches leave schema and data unchanged; all subqueries read one committed snapshot; keep external I/O out of the SQLite write lock where possible; document bodies are authoritative and every index is derived and rebuildable; global corpus statistics are used even when a filter narrows candidates; deterministic tie ordering.

## Reproduce and verify

```sh
git clone --branch reef-self-hosted --single-branch https://github.com/fuadnafiz98/experiments.git
cd experiments/reef
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt ruff==0.17.7
ruff check . && ruff format --check .
python -m pytest -q
python -m scripts.check_refinement
```

`scripts/verify.sh` repeats these and runs the pinned Blowfish SDK comparison on fixed loopback ports; see [VERIFICATION.md](VERIFICATION.md). Benchmarks: [benchmarks/README.md](benchmarks/README.md).

## Remaining work in priority order

Taken from the open and partly fixed findings in [REVIEW-2.md](docs/REVIEW-2.md); each line names the finding.

1. **Bound exact-scan memory.** Stream the vector column in blocks with a running top-k instead of loading it as float32 and float64 ("Exact kNN memory scales with concurrency", "Exact kNN ... loads the whole vector column"). Today 8 concurrent exact kNN at 100k x 384 can need several GB.
2. **Move startup and maintenance work off the request path.** Index backfill and pending-operation recovery run before the port opens with no progress log; k-means runs in the triggering request ("Upgrade backfill and recovery run inside the app factory", "Maintenance runs inside the triggering request").
3. **ANN recall on real data.** Consider a higher default probe fraction or expanding probes until the k-th distance stops improving, and one extra expansion for filtered walks ("Published ANN recall of 1.00 ...", "Category-filtered ANN recall@100 ..."). Make a malformed `REEF_ANN_PROBES` fail at startup.
4. **Write-side budgets.** Filter writes run under the global write lock with no deadline ("A writer scoped to one namespace can block writes to every other namespace"); FTS config changes reindex in one transaction ("Changing or enabling a field's full_text_search reindexes ...").
5. **Text index fallbacks.** Broad or non-equality filters, composite BM25 and 21+ term queries scan the namespace; legacy v1 query never uses the index; stemming is not memoized (text-index lens, six open findings).
6. **Recall endpoint cost.** Ground truth still decodes the whole namespace ("/_debug/recall decodes the whole namespace").
7. **Observability and disk.** Access logs with timestamps and durations, abandoned-request logging, a metrics endpoint; disk is never reclaimed after deletes; the database file is created 0644.
8. **Admission details.** No FIFO in the gate; aggregates cost 1 slot (reference: 4); an extra connection per query for the pin flag; no per-namespace bound for pinned namespaces; client disconnect does not cancel a query.
9. **Code quality.** Sixteen open and seven partly fixed findings (create_app size, duplicated regexes and shape checks, writes.apply mutating its argument, Store.write size, remaining lazy imports). Do these as behaviour-preserving changes with the full suite as the gate.
10. **Re-run the SDK comparison** (`scripts/compat.py`) and the Node SDK checks on the current tree, and re-measure Blowfish after its indexing settles.

## Operations and safety

Keep loopback binding until TLS, access controls and request limits are in place at a reverse proxy. Back up with `python -m reef.backup --output PATH` before every upgrade and keep the keyring separately. Restore into an isolated directory to test backups. Never use a production volume for a destructive test. Keep credentials, model tokens, databases and generated corpora out of Git.
