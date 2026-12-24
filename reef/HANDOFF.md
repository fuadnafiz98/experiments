# Reef engineering handoff

Work in `reef/` on the [reef-self-hosted branch](https://github.com/fuadnafiz98/experiments/tree/reef-self-hosted/reef). Check `git status -sb` before resuming. The [independent review](docs/INDEPENDENT-REVIEW-3.md) covers the earlier changes through `d4b3cf1`. The [work plan](PLAN.md) and [second review](docs/REVIEW-2.md) are historical.

## Follow-up review after d4b3cf1

**Verification at ca24308.** Ruff passed. The expanded run passed 994 tests and 12 subtests with one Starlette deprecation warning, 32 simulation seeds of 512 steps each, and 3,000 wire steps at seed 82. Lean matched 7,203 storage traces, 2,187 gate traces and 1,248 aggregate cases. The SDK suite passed 121 fixtures, both seven-case model runs, four retries and both TypeScript checks. See [the reproduction commands](docs/INDEPENDENT-REVIEW-3.md#commands-for-another-reviewer). These checks do not prove crash safety or full hosted parity.

Run `git diff d4b3cf1..ca24308 -- reef/reef reef/tests` at the repository root. Start with the storage changes.

* **9235e24** fixes a file deletion hazard in offline vacuum. The old command unlinked any existing file at `<database>.vacuum`. The new command uses a private temporary directory on the database volume, checks the WAL checkpoint result, leaves SQLite in charge of its sidecars and takes a separate exclusive lock even in a process hosting Reef. Tests cover a held snapshot, a server in the same process, an injected rename failure, preserved file mode, a preexisting sibling and successful retry. Stop the server and other SQLite clients first. External writers that ignore the advisory lock can race a replacement. A full volume still requires freeing space or expanding the volume before vacuum.
* **ca24308** samples indexed recall queries with replacement using the transactional vector count and an ordered cursor. Sorted sample positions let the cursor walk forward once. The result retains original draw order and duplicates. Working memory for keys now depends on sample size. Time can still grow with the number of indexed vectors. A stale count can bias sampling, so run `python -m reef.index check --db PATH` if corruption is suspected. The scan fallback and memory needed to rank large tie sets are unchanged.

Run `PYTHONPATH=. python docs/reports/r4_sampling.py` from reef. To compare the baseline, export `d4b3cf1`'s reef package into a scratch directory with `git archive d4b3cf1 reef | tar -xf - -C "$scratch"` from reef and substitute that directory for the dot in PYTHONPATH. Python 3.12, seed 123, 25 samples, one float32 dimension. Both versions matched every draw against a sorted-key reference.

| Indexed vectors | Peak Python bytes before | Peak Python bytes after |
| ---: | ---: | ---: |
| 1,000 | 55,962 | 6,294 |
| 100,000 | 5,393,090 | 6,786 |

The tracemalloc window covers sampling only. It excludes fixture setup, native SQLite allocations, ranking and response serialization.

## Objective

The owner wants to run existing turbopuffer clients against a self-hosted service without a paid upstream account. The target is a single-instance production service: one Python process serving one SQLite database on one host. Preserve the HTTP contract, correctness under crashes and repeatable verification. Multi-node operation, object storage and replication are out of scope; the separate [indexed deployment](indexed/README.md) (Blowfish) is the option for larger data.

## Earlier review history

* The integrated review at `070f928` passed 987 tests and 12 subtests, the Lean comparisons, expanded simulation and fuzz runs, 121 SDK fixtures and the model, retry and TypeScript checks.
* **Compatibility:** the original 263-row catalog has 252 verified, 9 partial and 2 missing rows ([COMPATIBILITY.md](COMPATIBILITY.md)). A 25-row sample of verified rows was re-probed on 2026-12-19 and held.
* **Review 2:** of 90 findings, 35 are fixed, 25 partly fixed and 30 open ([table](docs/REVIEW-2.md#status-after-the-review-2-fixes-2026-12-19)). 851e6fd hardened the request path and index maintenance; 16b0e2a fixed query semantics and access gaps, added the query deadline and split the index module.
* **Accuracy:** ANN is exact for vector columns up to `REEF_ANN_EXACT_BELOW` (default 100,000) through a bounded-memory sidecar scan. Above that it probes IVF clusters and is approximate: recall@10 was 1.00 on the clustered benchmark corpus and 0.31 on independent Gaussian vectors at 100k x 384 under the earlier probing default. `REEF_ANN_PROBES` forces probing; `kNN` is always exact ([measurements](benchmarks/results/single-instance.md), `benchmarks/results/r3-*.json`). BM25 rankings match an independent numpy oracle.
* **Operations:** see [Running Reef in production](README.md#running-reef-in-production-single-instance) for sizing, every setting, upgrades, backups, health checks and limits.
* **After 484a94d:** startup recovery and index backfill run in the background after the port opens (`maintenance.Startup`, `x-reef-startup` on `/healthz`); `GET /metrics` (Prometheus text) and a `reef.access` log line per request (`metrics.py`); SQLITE_FULL maps to HTTP 507, new databases use incremental auto-vacuum, and `python -m reef.maintenance stats|vacuum` exists; SIGTERM finishes in-flight writes and checkpoints the WAL; exact kNN reads the sidecar in batches of 8,192 rows; `/_debug/recall` computes ground truth from the sidecar on indexed namespaces. Reports: `docs/reports/r2-recall-memory.md`, `docs/reports/r2-ops.md`. `single-instance.md` and `docs/REVIEW-2.md` status lines predate these changes.

## Module layout

| Module | Role |
| --- | --- |
| `api.py`, `legacy.py`, `access.py` | FastAPI routes (v2 and legacy v1), body limits, error mapping, `/healthz` probe, grants |
| `admission.py` | Lean-checked per-namespace `QueryGate` (16 slots) and the process-wide `QueryLimit` (executing and waiting caps) |
| `deadline.py` | Per-query deadline (`REEF_QUERY_TIMEOUT_SECONDS`) and client disconnects: checked in filter, ranking, aggregate and highlight loops; a watchdog thread interrupts running SQLite statements |
| `config.py` | `env_int` for integer settings, `db_path()`, `index_settings` |
| `store.py` | SQLite WAL transactions, writes, copies, WAL checkpoints, the `<db>.lock` process claim, admission composition |
| `writes.py`, `schema.py` | Write staging and validation; schema inference, types, limits and encoding |
| `query.py`, `ranking.py`, `filters.py`, `aggregate_expr.py`, `highlight.py`, `text.py`, `cjk.py` | Query evaluation over a row source |
| `source.py` | `ListSource` (decoded rows) and `IndexedSource` (index-backed candidates with scan fallback) |
| `index.py` | Index lifecycle: install, update per write, rebuild, clone, startup backfill, verify |
| `index_meta.py` | Index format (6; an index of format 4 is upgraded in place, any other is rebuilt), metadata, signature, validity, the state stamp of a namespace |
| `ivf.py` | Vector sidecar, k-means training, publication, generation-0 drain |
| `ann.py` | ANN/kNN candidate planning and the filtered IVF walk |
| `attributes.py`, `ordered.py`, `text_index.py` | Attribute postings for selective filters; attributes in value order for ranges, sorts and aggregates; BM25 postings and statistics |
| `bulk.py` | Passes many keys and integers between Python and SQLite as one JSON value |
| `builder.py` | Builds and upgrades of a namespace's index in short, resumable write transactions |
| `index_cli.py` | `python -m reef.index check|rebuild` (check is read-only) |
| `readers.py`, `layout.py` | Pinned reader pools; shard layout and payload encryption |
| `models.py`, `provider.py` | Embedding and reranking, `search()` entry point; the HTTP client for their providers and the memory of their vectors |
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

Read the [independent review](docs/INDEPENDENT-REVIEW-3.md) first. It covers the earlier findings, integration and reproduction commands.

1. Exercise upgrades, async publication and disk exhaustion on disposable volumes. Check vacuum and restart after recovery.
2. Measure recall immediately above the automatic exact threshold on real embeddings, then consider training cost below it. Track memory for large ties and filters.
3. Review text-index fallbacks and write-side budgets. Wide requests can still starve, and a long write can block writers across namespaces.
4. Validate the Docker build and graceful stop on a host with sufficient build storage. Refresh the recorded demo after the operating model settles.
5. Recheck the remaining code-quality findings and compatibility matrix against public documentation.

## Operations and safety

Keep loopback binding until TLS, access controls and request limits are in place at a reverse proxy. Back up with `python -m reef.backup --output PATH` before every upgrade and keep the keyring separately. Restore into an isolated directory to test backups. Never use a production volume for a destructive test. Keep credentials, model tokens, databases and generated corpora out of Git.
