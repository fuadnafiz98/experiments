# Reef engineering handoff

Work in `reef/`. Check `git status -sb` before resuming. Read this file first, then [how to verify](VERIFICATION.md) and [what changed for clients](COMPATIBILITY.md#what-changed-for-clients-since-the-release). The [independent review](docs/INDEPENDENT-REVIEW-3.md) covers the changes through `d4b3cf1`. The [work plan](PLAN.md) and [second review](docs/REVIEW-2.md) are historical.

## State (2026-12-25, commit `a65c5c5`)

The [improvement plan](docs/IMPROVEMENT-PLAN.md) starts from release `08db7a8`. The packages below are in the code. Each was tested by its engineer and most were reviewed by a second one. **The whole suite was last run at `e6b11c4`, before the latest fixes, with 13 failures.** They are fixed, but the whole suite has not been run since (see [VERIFICATION.md](VERIFICATION.md#last-results)). No measurement was repeated on an idle machine.

### Packages

| Round | Done | Not done |
| --- | --- | --- |
| 0 | P01 baseline, P02 differential harness | The container and read-latency CI jobs of P01: not verified |
| 1 | P11, P12, P13, P14, P15, P16, P70, P71 | |
| 2 | P21, P22, P23, P24 | |
| 3 | P31, P32, P72 | |
| 4 | P41, P42, P43, P44, P73 | P73: samples 0.1% of the searches instead of 1%, because 1% raised the p99 by a third; not measured on the `ann_10` shape. P45: measured, and a pool of reader processes proposed; not built, needs the owner's decision ([report](docs/reports/r10/round-4/reader-processes.md)) |
| 5 | P51, P52, P74 | P51 (binary vectors in the document) is off by default, `REEF_BODY_FORMAT=2` switches it on; the suite does not pass with it (A-2 below) |
| 6 | | P61 to P68: only on request, not started |
| 7 to 12 | | P75 to P94 of the [roadmap](docs/SINGLE-INSTANCE-ROADMAP.md): not started |

Two settings that the plan names do not exist: `REEF_READ_PROCESSES` (P45) and `REEF_FILTER_WRITE_CHUNK_ROWS` (P62).

Missed targets, with numbers, are in [README, Targets that were missed](README.md#targets-that-were-missed). They concern P11, P12, P16, P22, P23, P24, P31, P32, P42, P44, P45, P72 and P73.

### Open review findings

State at `a65c5c5`. The Round 5 reviews of [binary vector storage](docs/reports/r10/round-5/review-binary-vectors.md) and of the [concurrency fixes](docs/reports/r10/round-5/review-concurrency-fixes.md) found no wrong answer, data loss, crash or deadlock. Check the code before you start on a finding: another engineer may have fixed it since.

**Open, from Round 5**

| ID | Finding | Where |
| --- | --- | --- |
| A-2 | Test gap: the suite cannot check format 2. The differential test has no mode for it. With `REEF_BODY_FORMAT=2`, 25 of 55 tests in two files fail. The two failures of `test_r9p_pages.py` that the reviewer opened are expectations that hold only for format 1; the others were not opened | `tests/differential.py`, `tests/test_r9p_pages.py`, `tests/test_warm_hint.py` |
| A-3 | Test gap: no committed test uses a database written by a real earlier release, or kills a conversion from outside. The reviewer did both by hand, without a failure | `tests/test_body_format.py` |
| A-5 | Test gap: null and missing dense vectors in old data have only a unit test. The API refuses to write them | `bodies.py` |
| B5-1 | Low: two threads that call `Worker.start()` at once start two worker threads, and one can never be stopped. The server calls it once, so this needs embedding or tests | `worker.py`; `Startup.start()` in `maintenance.py` has the same shape |
| B5-2 | Low: a stop during the backfill waits its whole time limit if another connection holds the write lock | `index.py`, `maintenance.py` |
| B5-3 | Low: a namespace that always fails keeps `x-reef-startup` at `running` for good. Only the logged traceback names it, and the README does not say so | `index.py`, `maintenance.py` |
| B5-4 | **Decision needed.** A column that is scanned because of low recall is tried with probing again. If its contents then change for the worse, some answers fall below the recall floor until sampling returns it to the scan: 55 to 58 of the first 300 in a test that alternated the contents and sampled every query. Before the change such a column stayed exact | `ann.py`, `sampler.py` |
| B5-5 | Low, by reading: the changes that make a trial due are counted for the namespace, not for the column, so changes to other attributes cause useless trials. No answer changes | `ann.py` |
| | `test_a_worker_starts_again_after_a_job_outlived_its_stop` fails when it runs after `test_index.py`, where one test leaves a worker thread running. A plain full run is not affected | `tests/test_index.py`, `tests/test_background_faults.py` |

**Open, from earlier reviews**

| ID | Finding | Where |
| --- | --- | --- |
| TEST-1 | Two edits of existing tests narrowed what they cover: the test that an invalid query leaves a pinned namespace cold runs only with `REEF_INDEX=0`, and two recall memory tests switch off `vector-membership` | `tests/test_r8_validation.py`, `tests/test_recall_memory.py` |
| M1 | Thresholds of the new read paths are module constants, not members of `index_settings` as the plan asks | `walk.py`, `counts.py`, `predicate.py`, `source.py`, `text_index.py`, `vector_cache.py` |
| M2 | `IndexedSource` does five jobs, and `source.py` has grown to 1,030 lines | `source.py` |
| M3 | `create_app` is one function of more than 500 lines | `api.py` |
| M4 | Modules use each other's private helpers, some through hidden import cycles | several |
| M5 | The same logic exists in several modules, such as reading the keys of a predicate and parsing `rank_by` pairs | several |
| M7 | New tests check private state, so refactoring breaks them | `tests/` |
| M8 | `text_index.py` and `builder.py` do two jobs each | those files |
| M9 | Some comments, docstrings and names no longer match the code | several |
| M10 | A function without a caller, `text.tokenize_positions` | `text.py` |

M1 to M9 were not checked again in Round 5. Two questions of the security review are undecided: `POST /v1/namespaces/{name}/schema` shows the schema to a key with `write` but no `read`, and the 256 pinned namespaces are one quota for all keys.

**Fixed since the last version of this list**

* EQ-1 and EQ-2, the gaps of the differential test: `tests/test_differential_modes.py` switches off single paths, and covers pinned namespaces, extensions and requests between writes and during index builds.
* A-1 and A-4, documentation: the column `payloads.size` that opening an old database adds, and what an earlier release does with format 2, are described in [README](README.md#smaller-documents) and [COMPATIBILITY.md](COMPATIBILITY.md#what-changed-for-clients-since-the-release).
* The 13 failing tests and the failing SDK fixture of the [full run](docs/reports/r10/round-5/full-run.md) at `e6b11c4`. The affected files and the SDK comparison pass; the whole suite was not run again.

### What to do first

1. Run the whole suite again. The last run was before the fixes of `a65c5c5` and had 13 failures. Then run `scripts/verify.sh` and put the results into [VERIFICATION.md](VERIFICATION.md#last-results).
2. Run the gates that are still missing, on an idle machine: the differential test with 20,000 requests and three new seeds, `REEF_DIFF_MODES=all` with at least 300 requests, the fuzz campaign, 100 durability kills, and upgrade and way back against the release at scale.
3. Ask the owner about B5-4 (exact answers or another try at probing) and about P45 (reader processes).
4. Before anyone relies on `REEF_BODY_FORMAT=2`, and before it becomes the default, close A-2 and A-3: a format 2 mode in the differential test, expectations that hold in both formats, and a green suite with the setting.
5. Fix B5-1 to B5-3 and the test in `test_index.py` that leaves a thread running.
6. Measure the tables of README, How fast is it, again on an idle machine, before and after with the same method, and look at the missed targets with those numbers. `bm25_word` and `bm25_sentence` need it most: their only later figures are higher than the baseline.
7. Refactor M1 to M10 only after the suite is green.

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
| `bodies.py` | The two forms of a stored document, their sizes, and references from the index to vectors in documents |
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
| `ivf.py` | Stored vectors or references to them, clusters, training and the drain of new vectors |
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
| `rewrite.py` | `python -m reef.rewrite`: documents from one form to the other |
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
