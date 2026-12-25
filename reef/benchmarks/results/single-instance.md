# Single-instance benchmark

**Current defaults since 2b90421.** Up to 100,000 vectors per column, ANN scans exactly unless probes are explicitly configured. Above that point it can use IVF. The pre-change tables below measure the former default. See the newer [10k](r3-gaussian-10k.json) and [100k](r3-gaussian-100k.json) runs and the [independent baseline](../../docs/history/INDEPENDENT-REVIEW-3.md).

## Accuracy: what the recall figures mean

Default ANN in Reef is **approximate**. On unpinned, unencrypted namespaces it probes max(32, 8% of the clusters) of each IVF generation, so recall depends on the data. Exact kNN, pinned namespaces and encrypted namespaces rank by exhaustive distance. The earlier results on this page reported ANN recall of 1.00. That figure holds only for the benchmark's original corpus, which has about sqrt(N) well separated Gaussian clusters, so every true neighbour lies in the query's planted cluster. It does not carry over to data without that structure.

The harness now has `--corpus gaussian`: independent, seeded standard-normal vectors with no cluster structure, which is the worst case for IVF probing. Recall@10 and recall@100 are computed for every query of a workload (earlier runs used a fifth of the queries for recall@100, which was four queries at 100k) against exact float64 numpy neighbours, and the JSON reports the mean, the minimum and the fraction of queries below 0.9. These runs used 16b0e2a with the benchmark changes from this page, on a 4-core, 15 GiB machine with no container quota.

| Recall, mean (min) | [Clustered 10k](r2-clustered-10k.json) | [Gaussian 10k](r2-gaussian-10k.json) | [Gaussian 100k](r2-gaussian-100k.json) |
| --- | ---: | ---: | ---: |
| ANN recall@10 | 1.00 (1.00) | 0.45 (0.20) | 0.31 (0.00) |
| ANN recall@100 | 1.00 (0.98) | 0.42 (0.26) | 0.21 (0.09) |
| ANN, category filter (~5%), recall@10 / @100 | 1.00 / 1.00 | 1.00 / 1.00 | 0.23 / 0.17 |
| ANN, score filter (~50%), recall@10 / @100 | 1.00 / 0.98 | 0.47 / 0.41 | 0.23 / 0.22 |
| ANN, tenant filter (~100 rows), recall@10 / @100 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| Exact kNN recall@10 / @100 | 1.00 / 1.00 | 1.00 / 1.00 | 1.00 / 1.00 |
| BM25 and filtered BM25: top-10 ids and order equal to the numpy oracle | 10/10, 10/10 | 10/10, 10/10 | 10/10, 10/10 |
| Queries per vector workload | 50 | 50 | 20 |

Filters that match at most 1,024 rows use the attribute postings and rank the matching rows exactly, which is why the tenant filter, and the 5% category filter at 10k (500 rows), score 1.00 on both corpora. At 100k the category filter matches about 5,000 rows and takes the IVF walk. The BM25 checks compare returned ids and order with an independent numpy BM25 (k1 1.2, b 0.75, whole-namespace statistics). The hybrid workload is compared with RRF of the exact vector and exact BM25 lists: 10/10 on the clustered corpus, 0/10 on the Gaussian corpus with 0.83 (10k) and 0.63 (100k) id overlap, because the ANN leg is approximate.

Real embeddings usually sit between these two corpora. In the independent review, a low-rank Gaussian corpus (rank 32 plus about 9% isotropic noise) gave ANN recall@10 of 0.87 at 10k and 0.79 at 40k with the default probes (measured by the reviewer, not re-run here). Measure recall on your own data with the SDK's `recall()` (`/_debug/recall`) before relying on default ANN.

### Trading speed for recall

`REEF_ANN_PROBES=<count>` sets the clusters probed per generation and `REEF_ANN_PROBES=all` probes every cluster. A value that is not an integer or `all` silently falls back to the default. `kNN` in `rank_by` is always exact. Gaussian 10k corpus, 50 queries, default probes against overrides set with `--server-env`:

| REEF_ANN_PROBES | ANN recall@10 | ANN recall@100 | ANN p50, top-10 | Score filter recall@10 |
| --- | ---: | ---: | ---: | ---: |
| default (32 here) | 0.45 | 0.42 | 31 ms | 0.47 |
| [64](r2-gaussian-10k-probes-64.json) | 0.71 | 0.67 | 71 ms | 0.75 |
| [128](r2-gaussian-10k-probes-128.json) | 0.91 | 0.92 | 99 ms | 0.96 |
| [all](r2-gaussian-10k-probes-all.json) | 1.00 | 1.00 | 153 ms | 1.00 |
| exact `kNN` instead of ANN | 1.00 | 1.00 | 43 ms | n/a |

At 10k rows exact kNN was faster than probing every cluster. At 100k exact kNN took 477 ms against 172 ms for default ANN. The latency columns come from separate server runs on a shared machine and are only indicative.

## Stated limits

* **Exact kNN memory scales with concurrency.** Each exact kNN query (and ANN over the untrained generation) loads the whole vector column as float32 and then float64, about 6.5 KB per 384-dimension row: roughly 650 MB of transient memory per query at 100k rows. Peak server RSS was 872 MiB with sequential kNN at 100k. The independent review measured 3.0 GB with 4 concurrent kNN readers and 5.4 GB with 8 on 100k x 384. Since 851e6fd at most `REEF_MAX_CONCURRENT_QUERIES` (default 8) queries execute at once in the whole process, which bounds the count but not the per-query size. Size memory for that many concurrent exact scans, lower the setting, or set `REEF_REQUIRE_KNN_FILTERS=1`.
* **Throughput is one core for the whole server.** Query execution is mostly Python under one interpreter lock. The per-workload qps figures are whole-server ceilings for sequential requests, not per-client rates: at 100k x 384 about 6 ANN, 3 BM25 and under 2 hybrid queries per second. Adding clients raises latency, not throughput. With two ANN readers and one writer of 10-row batches, the readers together sustained 2.42 requests/s at a median of 821 ms, against 5.7 qps and 172 ms for one sequential reader ([Gaussian 100k](r2-gaussian-100k.json)). The review measured the same shape: about 3 requests/s from 1 to 4 readers, and roughly half with a small writer running.
* **Text streaming is linear in postings.** A BM25 query whose terms exceed the 20,000-posting budget merges every posting of its terms in Python: the review measured about 2-3 microseconds per posting (16 common terms over 30k documents: about 450 ms). Consider `remove_stopwords` for natural-language fields.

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

The two runs used the same seeded corpus and workload bodies. The first server loaded c95471d. The source checkout advanced during that run, so its final restart can load newer code and is excluded from this comparison. The second run used eeff194 throughout. Single runs cannot establish the cause of the ANN and ingest variation. These two runs checked only text response counts. The harness now also compares BM25 ids and order with a numpy oracle (see the accuracy section), and differential tests in tests/test_index.py compare ranked IDs and scores to the scan implementation.

These runs used the clustered corpus. On it, ANN recall@10 was 1.00 for all four vector workloads at 100k, and category-filtered ANN recall@100 was 0.895 in both runs, averaged over only four queries; the review measured 0.880 over 50 queries, with 54% of them below 0.9. On non-clustered data recall is much lower (see the accuracy section). Use exact kNN where recall is critical. Two concurrent ANN readers and one writer adding batches of ten rows completed without reported errors in the six-second window. On the second run the readers together sustained 2.88 requests/s and the writer median was 17.78 ms.

## Unrelated writer latency

[Three repetitions per stage](contention-384.json) used fresh SQLite databases on local disk. The in-process probe synchronizes a patch to another namespace with actual maintenance, verifies timing overlap and checks the resulting index and writer row. These are medians. The lock column measures the SQLite BEGIN IMMEDIATE call. Response time includes other store work.

| Stage | Rows | Stage duration | Writer lock | Writer response | Idle response |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial k-means | 2,000 | 48 ms | 0.27 ms | 3.64 ms | 3.17 ms |
| Retraining | 8,000 | 277 ms | 0.31 ms | 7.15 ms | 3.41 ms |
| Startup backfill | 2,000 | 298 ms | 330 ms | 333 ms | 4.70 ms |

Training runs after commit. The triggering request still waits for maintenance. Rebuilding outdated indexes takes a write transaction per namespace. Allow downtime for upgrades and take a backup first. A writer can wait longer than the measured rebuild because SQLite retries and commit take additional time. These vector-only measurements do not predict the duration of a full text backfill.

## Reproduction

The runs in the accuracy section used the same workloads with `--corpus clustered` or `--corpus gaussian`, `--queries 50` at 10k and 20 at 100k, the counts below, a local-disk work directory at 10k and `--workdir /dev/shm` at 100k. The probe sweep added `--only ann,ann_filter_score --server-env REEF_ANN_PROBES=<n>`. The paragraphs below describe the earlier clustered runs.


The container had a two-CPU quota and an 8 GiB memory limit. The JSON host fields show the resources visible to the process before those limits. The [10k run](single-10k.json) used local overlay storage under /tmp. The 100k runs used /dev/shm because the overlay lacked sufficient free disk. RAM-backed results do not measure disk durability or physical I/O. Use a persistent volume for deployment.

Run from reef/ with the verification dependencies installed. The client and server share the machine. The first request of each workload is excluded from warm medians. There were nine warm samples per text workload. Treat percentiles as descriptive only. Raw reports include first-request times, selectivity, vector recall against float64 exhaustive search, memory, ingest and restart data.

```sh
export OPENBLAS_NUM_THREADS=1
python -m benchmarks.contention --train-rows 2000 --dims 384 --repetitions 3
python -m benchmarks.run --docs 100000 --dims 384 --queries 20 --seed 0 --threads 2 --duration 6 --only ann,knn,ann_filter_cat,ann_filter_tenant,ann_filter_score,bm25,bm25_filter,hybrid,concurrency,restart --counts knn=8,bm25=10,bm25_filter=10,hybrid=10,restart=6 --workdir /dev/shm --out single-100k.json
```

For 10k use --docs 10000 and --workdir /tmp. Add `--corpus gaussian` for the non-clustered corpus (the default is `clustered`). The comparison covers synthetic data, one seed and a short concurrency window. It does not establish a production throughput or availability guarantee.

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
| Ingest, docs/s inside the request (`docs_per_s`) | 756 | 12,779 | 833 | 14,325 |
| Ingest, docs/s including client work (`wall_docs_per_s`) | 643 | 3,210 | 705 | 3,558 |
| Concurrent reader requests/s | 14.46 | 328.90 | 2.60 | 266.71 |
| Concurrent writer | 20.96 | 7.36 | 19.98 | 4.83 |
| Peak server RSS before restart, MiB | 216 | 227 | 326 | 873 |

Read this table with these caveats from the independent review:

* **It measures the state right after ingest, not steady state.** Reef indexes synchronously in the write path; Blowfish indexes in the background, and the harness starts querying as soon as ingest returns. At 10k every Blowfish ANN query in this run was an exhaustive scan of the unindexed log (its metadata reported 10,000 unindexed rows); once indexing finished its p50 was 1.81 ms. At 100k the Blowfish column depends on which workload overlapped indexing or warm-up: the reviewer saw tenant-filtered ANN go from 60.9 ms right after ingest to 14.1 ms a minute later, so the one row where Reef is faster (tenant, 100k) is a warm-up artifact. The reviewer could not reproduce the Blowfish 100k column within 2x on a loaded machine. The direction, Blowfish several times faster everywhere else, held in every run.
* **The ingest rows are dominated by client time for Blowfish.** The wall-clock rate includes the Python client generating rows and serialising about 7.6 MB of JSON per batch. Inside the request Blowfish ingests about 17x faster than Reef, not 5x, and its index build completes after the request returns, while Reef's is included.
* **Blowfish latencies under about 3 ms are bounded by the client.** The Python httpx client spends about 0.8-1.0 ms of CPU per request, so those cells understate the server difference. For Reef the client share is about 1 ms of 30-600 ms.
* **Recall is from the clustered corpus**, so the 1.00 figures below do not describe non-clustered data for either engine.

All four runs completed with no reported concurrency errors and recall@10 of 1.00 after restart. At 100k, score-filtered recall@10 was 0.995 on Blowfish and 1.00 on Reef. Category recall@100 was 1.00 on Blowfish and 0.895 on Reef. Latencies include any ongoing background indexing. These runs begin querying immediately after ingest and do not measure steady state after compaction. Disk bytes capture each store at ingest completion. The matched runs omit exact kNN, explaining why Reef peaks below the 870 MiB measured earlier. Text result counts were ten on average. These runs predate the BM25 oracle check; the review compared top-10 ids on 50 queries per workload and found Reef, Blowfish and a numpy BM25 identical at 10k and 100k.

For latency-sensitive mixed search, trial [Blowfish](../../indexed/README.md) with the actual application requests. Reef supports unfiltered exact kNN, which the pinned Blowfish rejected with HTTP 400. Blowfish also rejected the original outer top_k on multi-query. Both accepted outer limit. Keep the two data directories separate. A manual Python SDK 3.2.2 check on each server verified denial of an unauthenticated query, ingestion, RRF with limit one, and BM25 after restart and after restoring an offline copy into a fresh directory. This was a two-document local smoke test.

The [pinned upstream](https://github.com/Endgame-Labs/blowfish/tree/937ca88c61a84ae0d119417823fb36e24d83bf42) was built natively using Rust 1.100.1 with the default features, without PGO or local models. The raw JSON includes the binary SHA-256. From the upstream checkout run

```sh
CARGO_PROFILE_RELEASE_LTO=false CARGO_PROFILE_RELEASE_DEBUG=0 CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 CARGO_PROFILE_RELEASE_OPT_LEVEL=2 CARGO_BUILD_JOBS=2 CFLAGS=-march=native cargo build --locked --release -p blowfish
```

From reef/ run the following command twice, adding --blowfish /absolute/path/to/blowfish and changing the output filename for the second engine. Use /tmp and 10000 for the smaller dataset.

```sh
OPENBLAS_NUM_THREADS=1 python -m benchmarks.run --dims 384 --queries 20 --seed 0 --threads 2 --duration 6 --only ann,ann_filter_cat,ann_filter_tenant,ann_filter_score,bm25,bm25_filter,hybrid,concurrency,restart --counts bm25=10,bm25_filter=10,hybrid=10,restart=6 --docs 100000 --workdir /dev/shm --out compare-reef-100k.json
```
