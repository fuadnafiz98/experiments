# Single-instance benchmark

## What changed at 100,000 rows

Common search terms exhausted the 20,000-posting budget. The fallback decoded the entire namespace, including vectors, and tokenized the text again. A 5% category filter also exceeded the 1,024-key attribute threshold. These limits were easy to miss at 10,000 rows.

For a simple BM25 expression with up to 256 distinct terms, Reef can now merge ordered posting cursors in bounded batches. It retains the best limit plus offset rows, breaking ties by document ID. A broad non-null equality filter on an indexed scalar can instead stream matching keys in groups of 500. Both paths use the full namespace's corpus statistics and fetch only the winning payloads. Prefix, composite, computed, other filter and larger query shapes can still fall back to a scan.

| Warm median over HTTP | [Before](single-before-100k.json) | [After](single-100k.json) |
| --- | ---: | ---: |
| BM25 | 25,025 ms | 449 ms |
| BM25 with category filter | 24,124 ms | 39 ms |
| ANN + BM25 with RRF | 25,050 ms | 655 ms |
| ANN | 148 ms | 175 ms |
| Exact kNN | 420 ms | 428 ms |
| Peak server RSS before restart | 1,987 MiB | 870 MiB |
| Database including SQLite WAL and SHM | 1,486 MiB | 1,486 MiB |
| Ingest including client work | 777 docs/s | 731 docs/s |

The two runs used the same seeded corpus and workload bodies. The first server loaded c95471d. The source checkout advanced during that run, so its final restart can load newer code and is excluded from this comparison. The second run used eeff194 throughout. Single runs cannot establish the cause of the ANN and ingest variation. The text workloads check response counts. Differential tests in tests/test_index.py compare ranked IDs and scores to the scan implementation.

At 100k, ANN recall@10 was 1.00 for all four vector workloads. Category-filtered ANN recall@100 was **0.895** in both runs, averaged over four queries. Use exact kNN where recall is critical. Two concurrent ANN readers and one writer adding batches of ten rows completed without reported errors in the six-second window. On the second run the readers together sustained 2.88 requests/s and the writer median was 17.78 ms.

## Unrelated writer latency

[Three repetitions per stage](contention-384.json) used fresh SQLite databases on local disk. The in-process probe synchronizes a patch to another namespace with actual maintenance, verifies timing overlap and checks the resulting index and writer row. These are medians. The lock column measures the SQLite BEGIN IMMEDIATE call. Response time includes other store work.

| Stage | Rows | Stage duration | Writer lock | Writer response | Idle response |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial k-means | 2,000 | 48 ms | 0.27 ms | 3.64 ms | 3.17 ms |
| Retraining | 8,000 | 277 ms | 0.31 ms | 7.15 ms | 3.41 ms |
| Startup backfill | 2,000 | 298 ms | 330 ms | 333 ms | 4.70 ms |

Training runs after commit. The triggering request still waits for maintenance. Rebuilding outdated indexes takes a write transaction per namespace. Allow downtime for upgrades and take a backup first. A writer can wait longer than the measured rebuild because SQLite retries and commit take additional time. These vector-only measurements do not predict the duration of a full text backfill.

## Reproduction

The container had a two-CPU quota and an 8 GiB memory limit. The JSON host fields show the resources visible to the process before those limits. The [10k run](single-10k.json) used local overlay storage under /tmp. The 100k runs used /dev/shm because the overlay lacked sufficient free disk. RAM-backed results do not measure disk durability or physical I/O. Use a persistent volume for deployment.

Run from reef/ with the verification dependencies installed. The client and server share the machine. The first request of each workload is excluded from warm medians. There were nine warm samples per text workload. Treat percentiles as descriptive only. Raw reports include first-request times, selectivity, vector recall against float64 exhaustive search, memory, ingest and restart data.

```sh
export OPENBLAS_NUM_THREADS=1
python -m benchmarks.contention --train-rows 2000 --dims 384 --repetitions 3
python -m benchmarks.run --docs 100000 --dims 384 --queries 20 --seed 0 --threads 2 --duration 6 --only ann,knn,ann_filter_cat,ann_filter_tenant,ann_filter_score,bm25,bm25_filter,hybrid,concurrency,restart --counts knn=8,bm25=10,bm25_filter=10,hybrid=10,restart=6 --workdir /dev/shm --out single-100k.json
```

For 10k use --docs 10000 and --workdir /tmp. The comparison covers synthetic data, one seed and a short concurrency window. It does not establish a production throughput or availability guarantee.

## Matched native Blowfish comparison

At 5074380 both servers received identical requests in the same workload order, using an outer limit of ten for RRF. Each engine started with an empty local store. Blowfish ran first at each size. Each cell below is the warm HTTP median in milliseconds unless marked otherwise.

| Metric | [Reef 10k](compare-reef-10k.json) | [Blowfish 10k](compare-bf-10k.json) | [Reef 100k](compare-reef-100k.json) | [Blowfish 100k](compare-bf-100k.json) |
| --- | ---: | ---: | ---: | ---: |
| ANN | 37.87 | 1.77 | 153.57 | 14.81 |
| ANN, category (~5%) | 71.47 | 3.02 | 179.48 | 65.06 |
| ANN, tenant (~100 rows) | 16.76 | 3.17 | 14.99 | 58.88 |
| ANN, score (~50%) | 75.64 | 4.49 | 187.31 | 4.32 |
| BM25 | 50.34 | 2.05 | 391.82 | 2.15 |
| BM25, category | 57.46 | 2.22 | 32.69 | 3.81 |
| Hybrid | 82.87 | 3.23 | 618.50 | 3.47 |
| Ingest, docs/s including client | 643 | 3,210 | 705 | 3,558 |
| Concurrent reader requests/s | 14.46 | 328.90 | 2.60 | 266.71 |
| Concurrent writer | 20.96 | 7.36 | 19.98 | 4.83 |
| Peak server RSS before restart, MiB | 216 | 227 | 326 | 873 |

All four runs completed with no reported concurrency errors and recall@10 of 1.00 after restart. At 100k, score-filtered recall@10 was 0.995 on Blowfish and 1.00 on Reef. Category recall@100 was 1.00 on Blowfish and 0.895 on Reef. Latencies include any ongoing background indexing. These runs begin querying immediately after ingest and do not measure steady state after compaction. Disk bytes capture each store at ingest completion. The matched runs omit exact kNN, explaining why Reef peaks below the 870 MiB measured earlier. Text result counts were ten on average. Equal counts do not establish equal ranking.

For latency-sensitive mixed search, trial [Blowfish](../../indexed/README.md) with the actual application requests. Reef supports unfiltered exact kNN, which the pinned Blowfish rejected with HTTP 400. Blowfish also rejected the original outer top_k on multi-query. Both accepted outer limit. Keep the two data directories separate. A manual Python SDK 3.2.2 check on each server verified denial of an unauthenticated query, ingestion, RRF with limit one, and BM25 after restart and after restoring an offline copy into a fresh directory. This was a two-document local smoke test.

The [pinned upstream](https://github.com/Endgame-Labs/blowfish/tree/937ca88c61a84ae0d119417823fb36e24d83bf42) was built natively using Rust 1.100.1 with the default features, without PGO or local models. The raw JSON includes the binary SHA-256. From the upstream checkout run

```sh
CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_DEBUG=0 CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 CARGO_PROFILE_RELEASE_OPT_LEVEL=2 CARGO_BUILD_JOBS=2 CFLAGS=-march=native cargo build --locked --release -p blowfish
```

From reef/ run the following command twice, adding --blowfish /absolute/path/to/blowfish and changing the output filename for the second engine. Use /tmp and 10000 for the smaller dataset.

```sh
OPENBLAS_NUM_THREADS=1 python -m benchmarks.run --dims 384 --queries 20 --seed 0 --threads 2 --duration 6 --only ann,ann_filter_cat,ann_filter_tenant,ann_filter_score,bm25,bm25_filter,hybrid,concurrency,restart --counts bm25=10,bm25_filter=10,hybrid=10,restart=6 --docs 100000 --workdir /dev/shm --out compare-reef-100k.json
```
