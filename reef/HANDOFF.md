# Reef engineering handoff

Work in `reef/`. Check `git status -sb` before resuming. Read this file first, then [how to verify](VERIFICATION.md) and [what changed for clients](COMPATIBILITY.md#what-changed-for-clients-since-the-release). Old plans, reviews and reports are in [docs/history](docs/history/README.md).

**Open work is listed in one place only: [docs/NEXT.md](docs/NEXT.md).** This file describes the state of the code. Do not add a list of work here.

## State (2026-12-25, commit `f63121a`)

The [improvement plan](docs/IMPROVEMENT-PLAN.md) starts from release `08db7a8` and is closed. The packages below are in the code. Each was tested by its engineer and most were reviewed by a second one. **`scripts/verify.sh` passed on `f63121a`: 2,965 passed, 1 skipped, Lean, and the SDK comparisons 121 of 121.** The automatic checks on the remote passed on `cc8aa0f`, the image build and start included (see [VERIFICATION.md](VERIFICATION.md#last-results)).

The [long gates](docs/reports/r10/final/long-gates.md) on `f63121a` found two defects, fixed in the commit after it: an invalid filter inside a score formula answered 500 instead of 400 (`text_index.py`), and a query out of time could answer 503 with "Storage unavailable" instead of the text about the time limit (`deadline.py`). The [rehearsal as the operator](docs/reports/r10/final/rehearsal.md) led to `REEF_QUERY_MEMORY_BYTES` in `compose.yaml`, a new 507 message and corrections in the README.

### Packages

| Round | Done | Not done |
| --- | --- | --- |
| 0 | P01 baseline, P02 differential harness | |
| 1 | P11, P12, P13, P14, P15, P16, P70, P71 | |
| 2 | P21, P22, P23, P24 | |
| 3 | P31, P32, P72 | |
| 4 | P41, P42, P43, P44, P73 | P73: samples 0.1% of the searches instead of 1%, because 1% raised the p99 by a third; not measured on the `ann_10` shape. P45: measured, and a pool of reader processes proposed; not built ([report](docs/reports/r10/round-4/reader-processes.md)) |
| 5 | P51, P52, P74 | P51 (binary vectors in the document) is the default for new databases since round U4 of the [use-case plan](docs/PLAN-USE-CASES.md); existing ones keep their format. The eleven tests that expected format 1 now check both |
| 6 | | P61 to P68: struck |
| 7 to 12 | | P75 to P94 of the [roadmap](docs/SINGLE-INSTANCE-ROADMAP.md): struck |

Two settings that the plan names do not exist: `REEF_READ_PROCESSES` (P45) and `REEF_FILTER_WRITE_CHUNK_ROWS` (P62).

Missed targets, with numbers, are in [README, Targets that were missed](README.md#targets-that-were-missed). They concern P11, P12, P16, P22, P23, P24, P31, P32, P42, P44, P45, P72 and P73.

### Review findings

The Round 5 reviews of [binary vector storage](docs/reports/r10/round-5/review-binary-vectors.md) (findings A-1 to A-5) and of the [concurrency fixes](docs/reports/r10/round-5/review-concurrency-fixes.md) (B5-1 to B5-5) found no wrong answer, data loss, crash or deadlock. What is still open of them, and of the older findings TEST-1 and M1 to M9, is judged in [docs/NEXT.md](docs/NEXT.md).

Fixed by `cc8aa0f`:

* B5-1: two threads that call `Worker.start()` or `Startup.start()` at once now get one thread.
* The failure of `test_a_worker_starts_again_after_a_job_outlived_its_stop` after `test_index.py`: that file no longer leaves a worker thread running.
* A-2 in part: the differential test has the mode `format2`, which compares documents stored in both formats.
* A-1 and A-4: [README](README.md#smaller-documents) and [COMPATIBILITY.md](COMPATIBILITY.md#what-changed-for-clients-since-the-release) describe the column `payloads.size` that opening an old database adds, and what an earlier release does with format 2.
* EQ-1 and EQ-2, the gaps of the differential test: `tests/test_differential_modes.py` switches off single paths, and covers pinned namespaces, extensions and requests between writes and during index builds.
* The 13 failing tests and the failing SDK fixture of the [full run](docs/reports/r10/round-5/full-run.md) at `e6b11c4`.

## Follow-up review after d4b3cf1

**Verification at ca24308.** Ruff passed. The expanded run passed 994 tests and 12 subtests with one Starlette deprecation warning, 32 simulation seeds of 512 steps each, and 3,000 wire steps at seed 82. Lean matched 7,203 storage traces, 2,187 gate traces and 1,248 aggregate cases. The SDK suite passed 121 fixtures, both seven-case model runs, four retries and both TypeScript checks. See [the reproduction commands](docs/history/INDEPENDENT-REVIEW-3.md#commands-for-another-reviewer). These checks do not prove crash safety or full hosted parity.

Run `git diff d4b3cf1..ca24308 -- reef/reef reef/tests` at the repository root. Start with the storage changes.

* **9235e24** fixes a file deletion hazard in offline vacuum. The old command unlinked any existing file at `<database>.vacuum`. The new command uses a private temporary directory on the database volume, checks the WAL checkpoint result, leaves SQLite in charge of its sidecars and takes a separate exclusive lock even in a process hosting Reef. Tests cover a held snapshot, a server in the same process, an injected rename failure, preserved file mode, a preexisting sibling and successful retry. Stop the server and other SQLite clients first. External writers that ignore the advisory lock can race a replacement. A full volume still requires freeing space or expanding the volume before vacuum.
* **ca24308** samples indexed recall queries with replacement using the transactional vector count and an ordered cursor. Sorted sample positions let the cursor walk forward once. The result retains original draw order and duplicates. Working memory for keys now depends on sample size. Time can still grow with the number of indexed vectors. A stale count can bias sampling, so run `python -m reef.index check --db PATH` if corruption is suspected. The scan fallback and memory needed to rank large tie sets are unchanged.

Run `PYTHONPATH=. python docs/history/reports/r4_sampling.py` from reef. To compare the baseline, export `d4b3cf1`'s reef package into a scratch directory with `git archive d4b3cf1 reef | tar -xf - -C "$scratch"` from reef and substitute that directory for the dot in PYTHONPATH. Python 3.12, seed 123, 25 samples, one float32 dimension. Both versions matched every draw against a sorted-key reference.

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
* **Review 2:** when it was closed, 35 of 90 findings were fixed, 25 partly fixed and 30 open ([table](docs/history/REVIEW-2.md#status-after-the-review-2-fixes-2026-12-19)). 851e6fd hardened the request path and index maintenance; 16b0e2a fixed query semantics and access gaps, added the query deadline and split the index module.
* **Accuracy:** ANN is exact for vector columns up to `REEF_ANN_EXACT_BELOW` (default 100,000) through a bounded-memory sidecar scan. Above that it probes IVF clusters and is approximate: recall@10 was 1.00 on the clustered benchmark corpus and 0.31 on independent Gaussian vectors at 100k x 384 under the earlier probing default. `REEF_ANN_PROBES` forces probing; `kNN` is always exact ([measurements](benchmarks/results/single-instance.md), `benchmarks/results/r3-*.json`). BM25 rankings match an independent numpy oracle.
* **Operations:** see [Running Reef in production](README.md#running-reef-in-production-single-instance) for sizing, every setting, upgrades, backups, health checks and limits.
* **After 484a94d:** startup recovery and index backfill run in the background after the port opens (`maintenance.Startup`, `x-reef-startup` on `/healthz`); `GET /metrics` (Prometheus text) and a `reef.access` log line per request (`metrics.py`); SQLITE_FULL maps to HTTP 507, new databases use incremental auto-vacuum, and `python -m reef.maintenance stats|vacuum` exists; SIGTERM finishes in-flight writes and checkpoints the WAL; exact kNN reads the sidecar in batches of 8,192 rows; `/_debug/recall` computes ground truth from the sidecar on indexed namespaces. Reports: `docs/history/reports/r2-recall-memory.md`, `docs/history/reports/r2-ops.md`. `single-instance.md` and `docs/history/REVIEW-2.md` status lines predate these changes.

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
| `text.py`, `cjk.py`, `stopwords.py`, `ascii_folding.py` | Tokenizers; the dictionaries for Chinese, Japanese and Korean; the word and character lists |
| `source.py` | Row sources: `ListSource` (decoded documents) and `IndexedSource`, which picks the read path |
| `plan.py` | Names the path of each part of a query, and the reason for a scan |
| `attributes.py` | Postings of the filterable values that `ordered.py` does not hold; selects candidates for selective filters |
| `ordered.py` | Values and array elements in value order: equality, ranges, glob prefixes; sorts by numbers and dates |
| `grams.py` | Trigrams of strings: the candidates of `Regex`, `Glob`, `IGlob` and `Fuzzy` |
| `sparse_index.py` | Postings of sparse vectors, their upkeep and trust, and exact `SparseKNN` rankings from them |
| `predicate.py` | A filter as SQL over the index: a test of one key, or all matching keys |
| `walk.py` | The first page of an attribute sort under a filter |
| `counts.py` | Counts, and counts per group, from the index alone |
| `text_index.py` | BM25 postings, their upkeep, and exact text rankings from them |
| `ivf.py` | Stored vectors or references to them, clusters, training and the drain of new vectors |
| `ann.py` | `ANN` and `kNN`: all vectors or the nearest clusters |
| `vector_cache.py` | Whole vector columns in memory between queries |
| `bulk.py` | Many keys from SQLite as one value instead of row by row |
| `index.py` | Life of an index: install, trust, update, rebuild, clone, drop, verify |
| `index_meta.py` | Index format (9), signature and whether an index may be used |
| `builder.py` | Index builds, upgrades, new trigrams and sparse vectors, and text option changes in short write transactions |
| `index_cli.py` | `python -m reef.index check` and `rebuild` |
| `worker.py` | One background thread for index upkeep, builds, free space and samples |
| `maintenance.py` | Start-up work, return of free pages, `python -m reef.maintenance stats` and `vacuum` |
| `warm.py` | The background thread behind the warm hint |
| `sampler.py` | Measures the recall of a share of the searches that probe clusters, and warns when it is low |
| `recall.py` | `/_debug/recall` |
| `models.py` | Embedding and reranking, and `search()`, the entry point of a query |
| `provider.py` | HTTP client for model providers, repeats, and the memory of received vectors |
| `copying.py` | Copies and branches of large namespaces in short write transactions, hidden until the last |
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

## Operations and safety

Keep loopback binding until TLS, access controls and request limits are in place at a reverse proxy. Back up with `python -m reef.backup --output PATH` before every upgrade and keep the keyring separately. Restore into an isolated directory to test backups. Never use a production volume for a destructive test. Keep credentials, model tokens, databases and generated corpora out of Git.
