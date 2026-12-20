# Reef read latency

Reference commit `80231e2` on `reef-self-hosted`. The experiment uses one local production-mode Uvicorn process. The workload is synthetic. No production trace, absolute p99 target or architectural changes were supplied.

## Results

The slowest mixed p99 fell from **55.00 to 24.36 ms** at 24 arrivals/s. Comparing the slower run on each revision, count improved 67%, BM25 improved 31% and the mix improved 56%. Each improvement exceeded both 5% and the baseline run gap. Even the slower final result beat the faster reference for these three workloads. Neither ANN nor metadata showed a reliable tail improvement. Their first-run p99 rose within their baseline spreads, and both medians rose slightly. No throughput or production latency claim follows from these runs.

All times are in milliseconds. Each cell shows run 1 / run 2. Each run had zero mismatched responses across all four operations and zero dropped arrivals.

| Read | Base p50 | Final p50 | Base p95 | Final p95 | Base p99 | Final p99 | Base p99 gap |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Count | 30.15 / 30.77 | 3.75 / 3.97 | 43.58 / 49.84 | 5.16 / 6.40 | 69.34 / 75.61 | 19.85 / 25.15 | 6.27 |
| ANN | 4.89 / 4.95 | 5.42 / 5.61 | 9.33 / 14.59 | 9.34 / 9.83 | 26.67 / 41.08 | 36.68 / 23.96 | 14.41 |
| BM25 | 7.92 / 8.32 | 6.26 / 6.68 | 24.85 / 16.47 | 9.77 / 11.68 | 34.63 / 34.54 | 23.82 / 22.24 | 0.09 |
| Metadata | 3.08 / 3.23 | 3.29 / 3.24 | 4.21 / 5.02 | 4.65 / 4.23 | 4.99 / 8.16 | 7.53 / 5.64 | 3.17 |
| Mixed | 7.08 / 7.46 | 4.90 / 5.03 | 33.13 / 34.70 | 8.74 / 9.46 | 55.00 / 54.38 | 24.36 / 21.09 | 0.62 |

### What changed

* Standalone unfiltered row counts on indexed, unencrypted namespaces now use the same SQLite count and byte sum as metadata. This still visits the matching storage records. It avoids transferring and decoding each JSON document. The prediction of 5–10 ms was optimistic for p99, though both p95s landed in that range. Filtered, field-specific, encrypted and multi-query counts retain their original paths.
* For simple unfiltered BM25 within the posting budget, Reef scores IDs directly and keeps the best offset plus limit entries with a heap. The ordering uses descending score and ascending typed ID. The in-memory postings use dictionaries with a single frequency lookup per term. The final combination landed inside the 15–25 ms prediction. The gain cannot be attributed to dictionaries alone. Composite rankings retain the general sorter and over-budget searches retain the streaming path.

## Decisions before optimization

Counts had the slowest p99 in both baseline runs (69.34 and 75.61 ms). The median exceeded 30 ms. Fetching and parsing every document to return a row count is the first suspect. If the trace confirms it, predict 5–10 ms p99 by counting and measuring BLOB sizes in SQLite on the same snapshot. Preserve the number of examined documents and billed bytes. Limit the change to single unfiltered row counts.

The following estimates are alternatives for the original count workload. They are hypotheses, overlap and require approval. Measurements below use none of them.

| Priority | Structural option | Estimated count p99 | Constraint |
| --- | --- | --- | --- |
| 1 | Maintain exact logical byte totals alongside row counts in each write transaction | 3–7 ms | Requires schema migration, backfill and checks on clone, rollback and delete |
| 2 | Shared response cache or edge cache | 2–6 ms on hits | Requires authenticated keys, invalidation and a staleness policy. Misses still pay the full cost |
| 3 | Spare capacity or runtime upgrade | 45–70 ms | Benchmark Python and native dependencies together. A second process cannot serve the same Reef file |
| 4 | Read replicas or background rollups | 40–75 ms for a cold read | Requires snapshot consistency or a freshness contract. Replication exceeds the single-host goal |
| 5 | Regional placement, HTTP/2 or HTTP/3 and resumed TLS 1.3 | 69–76 ms locally | Loopback already excludes WAN and TLS setup. Remote savings depend on RTT |
| 6 | Load shedding or hedged requests | 69–76 ms at the measured rate | Rejections would change the contract. These queries have no remote dependency to hedge |

## Trace and second prediction

An instrumented repeat wrapped the planner, document scan and metadata calls inside the server. For each workload the table uses the observed request nearest its ASGI p99. The remaining time includes middleware, connection acquisition, admission, scheduling and response serialization. The network is outside the ASGI timer. These timings explain where time elapsed, including time waiting for the GIL.

| Read | Total ms | Dominant phase ms | Other search ms | Remaining ms |
| --- | ---: | ---: | ---: | ---: |
| Count | 67.48 | 59.83 scanning and decoding | 0.08 | 7.57 |
| ANN | 19.54 | 14.22 loading and scoring vector candidates | 0.25 | 5.07 |
| BM25 | 34.18 | 30.84 collecting and ranking postings | 0.26 | 3.08 |
| Metadata | 4.28 | 2.15 metadata and payload totals | — | 2.13 |

The first count-only trial left BM25 as the slowest read. Predict a BM25 p99 of 15–25 ms by replacing thousands of temporary Counter objects per query with small dictionaries for precomputed frequencies. Preserve term order and Python's sum implementation for identical floating-point scores.

### Trials

The count-only trial put BM25 p99 at 43.19 and 39.24 ms. Using dictionaries for term frequencies alone yielded 41.42 and 31.96 ms, too variable to accept. The next trial also streams SQLite postings after a bounded frequency check to avoid materializing a list of SQLite Row objects. Predict BM25 p99 below 25 ms.

The separate SQL frequency pass missed the target at 39.54 and 41.61 ms. Removed that pass. Next prediction is 15–25 ms p99 for bounded ranking batches that retain the global term statistics and merge the top page by score and typed ID. The goal is to reduce the number of short-lived row and score objects alive at once.

Ranking batches gave 39.65 and 22.17 ms. Discarded both the dictionary and batching changes. Next trial uses positional tuples on the vector and posting cursors to avoid allocating a SQLite Row wrapper per match. Predict 25–30 ms p99 on BM25 and ANN.

Tuple cursors reached 7.23 and 6.85 ms on ANN but regressed BM25 to 47.06 and 50.90 ms and metadata to 12.33 and 13.43 ms. Reverted. Predict 15–25 ms BM25 p99 by keeping just the requested page in a heap and scoring posting IDs directly, avoiding temporary row dictionaries and a complete sort.

## Reproduction

Run from `reef/` with Python 3.12, requirements-dev.txt and k6 v1.3.0 on PATH. The PR job uses the candidate's harness for both revisions. If the base lacks Reef it runs the candidate checks only. The lock includes exact floating-point output, so investigate CPU and dependency differences before diagnosing a mismatch. For local comparison, replace `80231e2` with the desired reference.

```bash
export OPENBLAS_NUM_THREADS=1 GOMAXPROCS=2
work=$(mktemp -d)
mkdir "$work/base" "$work/base/benchmarks"
git archive 80231e2 reef | tar -xf - -C "$work/base"
cp -R benchmarks/read_perf "$work/base/benchmarks/"
(cd "$work/base" && python -m benchmarks.read_perf.run --runs 2 --out "$work/reference")
python -m benchmarks.read_perf.run --runs 2 --out "$work/proposed"
python -m benchmarks.read_perf.compare "$work/reference" "$work/proposed"
python -m benchmarks.read_perf.run --trace --out "$work/trace"
```

The runner creates a private SQLite database and binds Uvicorn to an ephemeral loopback socket. It seeds 12 catalogs of 1,400 documents with 64-dimensional vectors, short titles and regions. Synthetic clocks are fixed at setup. Traffic contains only reads. Counts, cosine ANN and BM25 use POST /v2/namespaces/{name}/query. Metadata uses GET /v2/namespaces/{name}/metadata.

The 192 locked cases cover each catalog and operation as admin, a read-only user, an anonymous client and an admin with bad input. Metadata uses a missing namespace for its negative case. Each case checks status, Content-Type, Retry-After and a SHA-256 digest of the response body. Only server_total_ms and query_execution_ms are zeroed. Billing, scores, order, cache state, timestamps, row counts and validation messages are included. The runner verifies the lock before load and k6 checks every response under load.

An initial 64 arrivals/s pilot saturated the 16 virtual users and dropped work. The reported runs use 24 fixed arrivals/s for 36 seconds, 16 preallocated VUs and HTTP keep-alive. Every fourth cycle replays contract cases, including expected errors. Percentiles use the other three cycles of valid requests, roughly 162 per operation per run. Error totals cover all requests. A mismatch or dropped arrival fails the run. The two-run gate fails when both candidate p99 values exceed the slower baseline p99 for any operation or the mix. The baseline spread is the absolute gap between those two p99 values. Small samples and runner scheduling can move these tails.

## Reference material

The local stack used CPython 3.12.14, SQLite 3.53.1, FastAPI 0.141.1, Uvicorn 0.52.1 and k6 1.3.0.

* SQLite can obtain BLOB lengths without decoding the contents. [SQLite length](https://www.sqlite.org/lang_corefunc.html#length) and [query planning](https://www.sqlite.org/optoverview.html)
* Python's SQLite cursor iteration and JSON decoder account for materialization on the scan path. [sqlite3](https://docs.python.org/3.12/library/sqlite3.html) and [json](https://docs.python.org/3.12/library/json.html)
* Synchronous dependencies run in a thread pool. Uvicorn's independent concurrency limit can issue 503. [FastAPI](https://github.com/fastapi/fastapi/blob/0.141.1/docs/en/docs/async.md) and [Uvicorn](https://github.com/Kludex/uvicorn/blob/0.52.1/docs/settings.md)
* Fixed arrivals expose queueing as latency increases. [k6 constant arrival rate](https://grafana.com/docs/k6/latest/using-k6/scenarios/executors/constant-arrival-rate/)

## API design options requiring a separate contract

Consider an opt-in compact response that omits billing and diagnostic fields, cursor-based pagination for deep result pages and streaming for large exports. Existing multi-query and projection options already cover batching and field selection. No API design changes were applied.
