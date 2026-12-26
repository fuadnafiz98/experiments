# Reef benchmarks

A reproducible harness that spawns its own Reef server (uvicorn subprocess on a free loopback port, fresh SQLite database, random API key) and drives it over real HTTP with a keep-alive httpx client. Nothing touches an existing database or fixed port.

## Run

```sh
python -m benchmarks.run --docs 10000 --dims 384 --queries 50 --seed 0 --workdir /tmp/bench --out results.json
python -m benchmarks.report before.json after.json --out comparison.md
```

Useful options: `--corpus gaussian` (non-clustered vectors; default `clustered`), `--server-env REEF_ANN_PROBES=all` (repeatable; Reef settings for the spawned server, which otherwise gets no `REEF_*` variables from the caller), `--only ann,bm25` (ingest always runs first), `--counts knn=10,hybrid=10` (per-workload query counts), `--threads 4 --duration 10 --writer-batch 10` (concurrency), `--batch 1000` (ingest), `--keep` (keep the per-run directory under `--workdir`; otherwise it is deleted). With two result files the report adds a B/A ratio column.

## Native Blowfish comparison

Run the same workload suite against a locally built Blowfish binary by adding `--blowfish /absolute/path/to/blowfish`. The [indexed deployment notes](../indexed/README.md) identify the pinned reference revision.

```sh
OPENBLAS_NUM_THREADS=1 python -m benchmarks.run --docs 10000 --dims 384 --queries 50 \
  --only ann,ann_filter_tenant,bm25,bm25_filter,hybrid,restart \
  --blowfish /absolute/path/to/blowfish --out blowfish.json
```

Run the same command with the Blowfish option omitted and a different output path to get the Reef comparison. Each Blowfish run launches the binary on loopback with a generated admin key and a fresh `file://` store under the run directory. The report records the engine, executable SHA-256, and the total size of files in that store. The restart workload reopens that same store.

The Blowfish default runs ingest, ANN, all three filtered ANN workloads, BM25, filtered BM25, hybrid, concurrency, and restart. Use `--only` to select other workload combinations. The pinned Blowfish build requires filters for `kNN`, and the benchmark's `knn` workload is unfiltered. The SQLite backup workload requires Reef.

## Writer contention

```sh
OPENBLAS_NUM_THREADS=1 python -m benchmarks.contention --repetitions 3
```

Each repetition uses a fresh database and compares the same single-row patch to an unrelated namespace at idle and during initial centroid training, retraining, and startup backfill. The benchmark calls the storage layer directly so it can measure the time spent in SQLite's `BEGIN IMMEDIATE` separately from the full `Store.submit` latency. The start of real k-means or rebuild work is synchronized with the competing writer's attempt to acquire SQLite's write lock. The report includes the measured operation duration and overlap. Every sample checks the writer's update and verifies the expected trained generation and persistent index. Backfill calls the same routine as API startup against reopened storage.

For a quick check, use `--train-rows 128 --dims 16 --repetitions 1`. Larger values extend the work window. Use the same seed, dimensions, row count, and BLAS thread count when comparing runs.

The baseline in `results/` used `--docs 10000 --dims 384 --queries 30 --counts ann_filter_score=20,bm25_filter=15,hybrid=15,order_by=15,aggregate=15,point_writes=10,restart=10 --duration 10`.

## Chat corpus: query shapes, overlapping requests and large edits

These measure what an application with a permission filter on every request sees. `ChatCorpus` in `generate.py` builds one year of chat messages: 67,764 (`--scale full`) or 6,750 (`small`), 40 channels of unequal size, 200 authors, a `ts` datetime, `month`, `kind`, `thread_id`, a `participants` array, a text of 5 to 40 words and a 512-dimension vector. The namespace `chat` has a dense vector per text. In `chat-ties` a third of the messages repeat one of 50 texts, and vectors are hashed word counts, so equal texts have equal vectors and a query for a word that few texts contain is equally far from all others.

```sh
export OPENBLAS_NUM_THREADS=1
python -m benchmarks.read_perf.shapes seed chat.db --corpus chat --scale full          # 2 min, 2.1 GB
python -m benchmarks.read_perf.shapes measure chat.db shapes.json --corpus chat --max-seconds 10
python -m benchmarks.read_perf.sweep chat.db sweep.json
python -m benchmarks.read_perf.sweep chat.db abandon.json --abandon 5
python -m benchmarks.write_perf chat.db write.json --workdir /tmp/write --repeats 3    # needs a second 2.1 GB
```

* `shapes --corpus chat` times each shape of `CHAT_SHAPES` on one connection. `scan_floor` reads every document for a filter that costs almost nothing: no path that reads all documents can be faster.
* `sweep` runs 1, 2, 4 and 8 closed-loop clients under `REEF_MAX_CONCURRENT_QUERIES` 1, 2, 4 and 8, and records answers per second, latency, 429 answers, CPU time and context switches of all server threads. `--switch-interval` sets the server's interpreter switch interval. `--abandon n` times a search right after n requests whose clients left.
* `write_perf` runs large deletes, a patch and a schema change on a copy of the database while another client posts to a second namespace, and batch writes, each with and without a searching client. It splits the time under the write lock into its phases.

The first recorded run, with every command, is in [`docs/reports/r10/baseline`](../docs/reports/r10/baseline/README.md).

## Recall above the exact threshold and the concurrency limit

```sh
export OPENBLAS_NUM_THREADS=1
python -m benchmarks.vector_recall build recall.db                    # 200,000 x 128, 1 min, 1.1 GB
python -m benchmarks.vector_recall measure recall.db recall.json      # also --limit 100, --operator kNN
python -m benchmarks.concurrency_limit seed limits.db                 # 2 x 50,000 documents, 2 min, 1.5 GB
python -m benchmarks.concurrency_limit sweep limits.db limits.json    # 6 min
```

`vector_recall` searches in its own process and compares with a brute-force ranking. `concurrency_limit` starts one server per limit and load. The numbers are in [PERF.md](../PERF.md).

## Corpus

`generate.py` is deterministic for a given `--seed`, `--docs`, `--dims` and `--corpus`. With `--corpus clustered` (the default and the corpus of every result before the r2 files) vectors are float32 draws from a mixture of about sqrt(N) well separated Gaussian clusters; every true neighbour lies in the query's cluster, so IVF recall is close to 1.0 by construction. With `--corpus gaussian` every vector is an independent standard-normal draw, which is the hard case for IVF. Text and attribute columns are identical for both. Each document has `text` (30-60 words from a Zipf-distributed 20k-word synthetic vocabulary, full-text indexed), `cat` (int, 20 uniform values), `tenant` (string, about N/100 values, so about 100 docs each), `score` (uniform float) and `ts` (datetime). Query vectors are half perturbed corpus points and half fresh draws from the same distribution; BM25 queries are 2-3 Zipf-sampled words.

## Workloads and metrics

| Workload | What it sends |
| --- | --- |
| `ingest` | `upsert_rows` batches of 1000 with `cosine_distance` |
| `ann`, `knn` | `rank_by ["vector","ANN"/"kNN",v]`, `top_k` 10, then again with `top_k` 100; recall@10 and recall@100 over every query against exact float64 numpy neighbours (mean, min, fraction below 0.9) |
| `ann_filter_cat/tenant/score` | ANN with `["cat","Eq",v]` (~5%), `["tenant","Eq",t]` (~100 docs), `["score","Lt",0.5]` (~50%) |
| `bm25`, `bm25_filter` | `["text","BM25",q]`, optionally with a `cat` filter; ids and order checked against a numpy BM25 oracle (`exact_fraction`) |
| `hybrid` | multi-query ANN + BM25 fused with `rerank_by ["RRF"]`; compared with RRF of the exact vector and exact BM25 lists (below 1.0 when ANN is approximate) |
| `order_by` | `rank_by ["score","desc"]` with a `cat` filter, checked against the corpus |
| `aggregate` | `Count` grouped by `cat`, checked against the corpus |
| `point_writes` | single-row upsert, `patch_rows`, delete by id, `patch_by_filter` on one tenant |
| `concurrency` | K ANN reader threads plus one writer upserting small batches for a fixed duration |
| `backup` | `python -m reef.backup` against the live database |
| `restart` | stop, restart, time to healthy `/healthz`, then queries starting cold |

* Latencies are client-side wall clock per request in ms, including HTTP and JSON response reading but not request building (bodies are pre-serialised). `cold_ms` is the first request of the workload; `p50/p95/p99/mean` cover the remaining requests (all of them when there is only one). `qps` is requests divided by the workload's sequential wall time.
* `recall_at_10` / `recall_at_100` compare returned IDs with a brute-force float64 cosine ground truth computed by the harness over the generated vectors, honouring the filter. `selectivity` is the mean fraction of documents matching the filter.
* `ingest.docs_per_s` and `mb_per_s` divide by time spent inside requests; `wall_docs_per_s` includes client-side generation and serialisation. `db_mb` is the SQLite file plus `-wal` and `-shm` after ingest.
* `server_peak_rss_mb` is VmHWM of the server process, a lifetime peak (it resets only at `restart`); `server_rss_mb` is VmRSS at the end of the workload.
* `concurrency.reader.qps` is total reader requests over the whole window including joining in-flight requests.

## Caveats

* Client and server share the host's cores; the client is a Python process with a GIL. Run on an otherwise idle machine and compare only results from the same host.
* Workloads run in a fixed order on one namespace. Point writes and the concurrency writer remove the documents they add, but `patch_by_filter` leaves a `touched` attribute on the patched tenants.
* ANN probes a subset of IVF clusters on eligible queries. Compare its recall with kNN and inspect tenant and category filters separately. The harness launches an isolated server and strips inherited REEF_* options.
* Small query counts make p99 meaningless; look at p50 and the count before drawing conclusions.
