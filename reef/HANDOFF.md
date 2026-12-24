# Reef engineering handoff

Work in `reef/`. Check `git status -sb` before resuming. Read this file first, then [how to verify](VERIFICATION.md) and [what changed for clients](COMPATIBILITY.md#what-changed-for-clients-since-the-release). The [independent review](docs/INDEPENDENT-REVIEW-3.md) covers the changes through `d4b3cf1`. The [work plan](PLAN.md) and [second review](docs/REVIEW-2.md) are historical.

## State (2026-12-24, commit `37b8b9d`)

The [improvement plan](docs/IMPROVEMENT-PLAN.md) starts from release `08db7a8`. The packages below are in the code. Each was tested by its engineer and most were reviewed by a second one. **The full verification has not been run over the final tree** (see [VERIFICATION.md](VERIFICATION.md#full-verification)), and no measurement was repeated on an idle machine.

### Packages

| Round | Done | Not done |
| --- | --- | --- |
| 0 | P01 baseline, P02 differential harness | The container and read-latency CI jobs of P01: not verified |
| 1 | P11, P12, P13, P14, P15, P16, P70, P71 | |
| 2 | P21, P22, P23, P24 | |
| 3 | P31, P32, P72 | |
| 4 | P41, P42, P43, P44, P73 | P73: samples 0.1% of the searches instead of 1%, because 1% raised the p99 by a third; not measured on the `ann_10` shape. P45: measured, and a pool of reader processes proposed; not built, needs the owner's decision ([report](docs/reports/r10/round-4/reader-processes.md)) |
| 5 | P52, P74 | P51 (binary vectors in the document body) not started |
| 6 | | P61 to P68: only on request, not started |
| 7 to 12 | | P75 to P94 of the [roadmap](docs/SINGLE-INSTANCE-ROADMAP.md): not started |

Three settings that the plan names do not exist: `REEF_READ_PROCESSES` (P45), `REEF_BODY_FORMAT` (P51) and `REEF_FILTER_WRITE_CHUNK_ROWS` (P62).

Missed targets, with numbers, are in [README, Targets that were missed](README.md#targets-that-were-missed). They concern P11, P12, P16, P22, P23, P24, P31, P32, P42, P44, P45, P72 and P73.

### Open review findings

All were confirmed by a second reader. None is a wrong answer to a query. Check the code before you start on one: another engineer may have fixed it since.

| ID | Finding | Where |
| --- | --- | --- |
| CONC-1 | If another write holds the lock for longer than the write wait (15 s) while the server starts, the start-up index work ends for good and health reports `done`. A namespace whose index was dropped stays on scans until the next start | `index.py`, `maintenance.py` |
| CONC-2 | A `Worker` or `Startup` whose job outlives `stop()` cannot be started again in the same process | `worker.py`, `maintenance.py` |
| CONC-3 | One worker thread runs a job to its end, so a long index build delays the vector maintenance of all other namespaces | `worker.py` |
| CONC-4 | If text options change faster than a build finishes, the abandoned postings stay on disk until the changes stop | `builder.py` |
| CONC-5 | A write that commits while the server stops can get a 500 although it is stored (from reading; shown with a forced order of events) | `store.py` |
| CONC-6 | Test gap: no test kills the process during a text option build, a vector drain, a training or a cut of the change log | `tests/test_crash.py` |
| EQ-1 | Test gap: the differential test compares only all paths off with all on, never a subset | `tests/differential.py` |
| EQ-2 | Test gap: it has no pinned namespace, no extensions, and no request between writes or during an index build | `tests/differential.py` |
| TEST-1 | Two edits of existing tests narrowed what they cover: the test that an invalid query leaves a pinned namespace cold runs only with `REEF_INDEX=0`, and two recall memory tests switch off `vector-membership` | `tests/test_r8_validation.py`, `tests/test_recall_memory.py` |
| M1 | Thresholds of the new read paths are module constants, not members of `index_settings` as the plan asks. The harness shrinks all but three | `walk.py`, `counts.py`, `predicate.py`, `source.py`, `text_index.py`, `vector_cache.py` |
| M2 | `IndexedSource` does five jobs in 777 lines and 53 methods | `source.py` |
| M3 | `create_app` is one function of 536 lines | `api.py` |
| M4 | Modules use each other's private helpers, some through hidden import cycles | several |
| M5 | The same logic exists in several modules, such as reading the keys of a predicate and parsing `rank_by` pairs | several |
| M6 | The 27 switch names are bare strings; a misspelt one is silently ignored | `config.py` and 12 modules |
| M7 | New tests check private state, so refactoring breaks them | `tests/` |
| M8 | `text_index.py` and `builder.py` do two jobs each | those files |
| M9 | Some comments, docstrings and names no longer match the code | several |
| M10 | A function without a caller, `text.tokenize_positions` | `text.py` |
| SEC-9 | `REEF_VECTOR_CACHE_BYTES` limits what is kept, not what is being loaded: searches of different columns at once can each need a whole column on top (from reading, not measured) | `vector_cache.py` |
| DOC-8 | Labelled counters in `/metrics` first appear without a label as 0, and that line later vanishes | `metrics.py` |

Two questions of the security review are undecided: `POST /v1/namespaces/{name}/schema` shows the schema to a key with `write` but no `read`, and the 256 pinned namespaces are one quota for all keys.

### What to do first

1. Run the full verification on an idle machine and put the results into VERIFICATION.md: `scripts/verify.sh`, the locked responses, the differential test with 20,000 requests and three new seeds, the fuzz campaign and 100 durability kills.
2. Fix CONC-1, then CONC-5 and CONC-2. They are small, and CONC-1 can leave a namespace slow without a sign. Write the tests of CONC-6 with them.
3. A column that measured recall has switched to the scan stays there while its number of clusters does; let sampling find out when probing would do again (`Tuning.of` in `ann.py`).
4. Extend the differential test (EQ-1, EQ-2) before any refactoring of M1 to M10.
5. Measure the tables of README, How fast is it, again on an idle machine, before and after with the same method, and look at the missed targets with those numbers. `bm25_word` and `bm25_sentence` need it most: their only later figures are higher than the baseline.
6. Ask the owner about P45. Then P51 is next in the plan.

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
* **Compatibility:** at that time the 263-row catalog had 252 verified, 9 partial and 2 missing rows (now 264 rows, 253 verified) ([COMPATIBILITY.md](COMPATIBILITY.md)). A 25-row sample of verified rows was re-probed on 2026-12-19 and held.
* **Review 2:** of 90 findings, 35 are fixed, 25 partly fixed and 30 open ([table](docs/REVIEW-2.md#status-after-the-review-2-fixes-2026-12-19)). 851e6fd hardened the request path and index maintenance; 16b0e2a fixed query semantics and access gaps, added the query deadline and split the index module.
* **Accuracy:** ANN is exact for vector columns up to `REEF_ANN_EXACT_BELOW` (default 100,000) through a bounded-memory sidecar scan. Above that it probes IVF clusters and is approximate: recall@10 was 1.00 on the clustered benchmark corpus and 0.31 on independent Gaussian vectors at 100k x 384 under the earlier probing default. `REEF_ANN_PROBES` forces probing; `kNN` is always exact ([measurements](benchmarks/results/single-instance.md), `benchmarks/results/r3-*.json`). BM25 rankings match an independent numpy oracle.
* **Operations:** see [Running Reef in production](README.md#running-reef-in-production-single-instance) for sizing, every setting, upgrades, backups, health checks and limits.
* **After 484a94d:** startup recovery and index backfill run in the background after the port opens (`maintenance.Startup`, `x-reef-startup` on `/healthz`); `GET /metrics` (Prometheus text) and a `reef.access` log line per request (`metrics.py`); SQLITE_FULL maps to HTTP 507, new databases use incremental auto-vacuum, and `python -m reef.maintenance stats|vacuum` exists; SIGTERM finishes in-flight writes and checkpoints the WAL; exact kNN reads the sidecar in batches of 8,192 rows; `/_debug/recall` computes ground truth from the sidecar on indexed namespaces. Reports: `docs/reports/r2-recall-memory.md`, `docs/reports/r2-ops.md`. `single-instance.md` and `docs/REVIEW-2.md` status lines predate these changes.

## Module layout

Every file of the package `reef/`:

| Module | Its job |
| --- | --- |
| `__init__.py` | Marks the package; empty |
| `api.py` | FastAPI routes for v2 and shared v1, body limits, error mapping, `/healthz` and `/metrics` |
| `legacy.py` | Older column-oriented v1 requests, translated to the same engine |
| `access.py` | Keys, grants and what each role may do |
| `admission.py` | `QueryGate` (16 slots per namespace, checked in Lean) and the process-wide `QueryLimit` |
| `deadline.py` | Ends a query when its time is over or its client has left, also inside SQLite |
| `config.py` | Reading of integer settings, `index_settings` and its set of switched-off paths |
| `metrics.py` | Counters and histograms in the Prometheus format, and the access log |
| `store.py` | SQLite transactions, the write queue, copies, WAL checkpoints, the lock of the process |
| `writes.py` | Plans a write against a snapshot: conditions, patches, filter writes |
| `schema.py` | Schema inference, types, limits and encoding |
| `layout.py` | Shards and encrypted payloads |
| `readers.py` | Pinned namespaces: a bounded number of read workers for each version |
| `query.py` | Projection, aggregation, paging and multi-queries over a row source |
| `ranking.py` | Vector, text and attribute scores |
| `filters.py` | Filter expressions as tests of a document |
| `aggregate_expr.py` | Expressions in aggregates and group keys |
| `highlight.py` | Passages and match positions for highlights |
| `text.py`, `cjk.py` | Tokenizers; the dictionaries for Chinese, Japanese and Korean |
| `source.py` | Row sources: `ListSource` (decoded documents) and `IndexedSource`, which picks the read path |
| `plan.py` | Names the path of each part of a query, and the reason for a scan |
| `attributes.py` | Postings of filterable values; selects candidates for selective filters |
| `ordered.py` | Numbers and dates in value order: ranges and sorts |
| `predicate.py` | A filter as SQL over the index: a test of one key, or all matching keys |
| `walk.py` | The first page of an attribute sort under a filter |
| `counts.py` | Counts, and counts per group, from the index alone |
| `text_index.py` | BM25 postings, their upkeep, and exact text rankings from them |
| `ivf.py` | Stored vectors, clusters, training and the drain of new vectors |
| `ann.py` | `ANN` and `kNN`: all vectors or the nearest clusters |
| `vector_cache.py` | Whole vector columns in memory between queries |
| `bulk.py` | Many keys from SQLite as one value instead of row by row |
| `index.py` | Life of an index: install, trust, update, rebuild, clone, drop, verify |
| `index_meta.py` | Index format (6), signature and whether an index may be used |
| `builder.py` | Index builds and text option changes in short write transactions |
| `index_cli.py` | `python -m reef.index check` and `rebuild` |
| `worker.py` | One background thread for index upkeep, builds, free space and samples |
| `maintenance.py` | Start-up work, return of free pages, `python -m reef.maintenance stats` and `vacuum` |
| `warm.py` | The background thread behind the warm hint |
| `sampler.py` | Measures the recall of a share of searches and adjusts the probed clusters; shadow comparison |
| `recall.py` | `/_debug/recall` |
| `models.py` | Embedding and reranking, and `search()`, the entry point of a query |
| `provider.py` | HTTP client for model providers, repeats, and the memory of received vectors |
| `operations.py` | Copies and recalls in the background, resumed after a restart |
| `backup.py` | `python -m reef.backup`: a checked copy of the database |
| `chunkstore.py` | `python -m reef.chunkstore`: incremental backups |
| `export.py` | `python -m reef.export`: one namespace to or from a file |

Invariants to keep: failed batches leave schema and data unchanged; all subqueries read one committed snapshot; keep external I/O out of the SQLite write lock where possible; document bodies are authoritative and every index is derived and rebuildable; global corpus statistics are used even when a filter narrows candidates; deterministic tie ordering.

## Reproduce and verify

```sh
cd reef  # in a clone of this repository
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt ruff==0.17.7
ruff check . && ruff format --check .
python -m pytest -q
python -m scripts.check_refinement
```

`scripts/verify.sh` repeats these and runs the pinned Blowfish SDK comparison on fixed loopback ports. The other gates are listed in [VERIFICATION.md](VERIFICATION.md). Benchmarks: [benchmarks/README.md](benchmarks/README.md).

## Older open work

The list under [What to do first](#what-to-do-first) comes before this one.

1. Exercise upgrades and disk exhaustion on disposable volumes. A delete on a volume that is really full answers 507, because the write-ahead log needs room (found by P24).
2. Measure recall just above the exact threshold on real embeddings. All figures come from synthetic vectors.
3. Validate the Docker build and graceful stop on a host with enough build storage. The current `compose.yaml` has not been started with Docker.
4. Recheck the remaining code-quality findings of [the second review](docs/REVIEW-2.md) and the matrix against the public documentation.

## Operations and safety

Keep loopback binding until TLS, access controls and request limits are in place at a reverse proxy. Back up with `python -m reef.backup --output PATH` before every upgrade and keep the keyring separately. Restore into an isolated directory to test backups. Never use a production volume for a destructive test. Keep credentials, model tokens, databases and generated corpora out of Git.
