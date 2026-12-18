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
