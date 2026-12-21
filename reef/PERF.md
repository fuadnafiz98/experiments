# Reef read latency

Base: commit `80231e2` on `reef-self-hosted`. Candidate: the `reef-read-performance` change (`c3fd98b`) with the
fixes from its independent review ([`docs/INDEPENDENT-REVIEW-5.md`](docs/INDEPENDENT-REVIEW-5.md)). One local
Uvicorn process serves a synthetic, read-only workload. Every number below comes from a file in
[`benchmarks/read_perf/results/`](benchmarks/read_perf/results/), whose README gives the commands, host and
software. No production trace, throughput target or production latency claim is involved.

Measured stack: 4 vCPU Intel Xeon @ 2.30GHz VM, 16 GB RAM, Python 3.12.3, NumPy 2.3.5, SQLite 3.45.1,
FastAPI 0.141.1, Uvicorn 0.52.1, k6 v1.3.0.

## What changed

* A standalone unfiltered row Count on an indexed, unencrypted, unpinned namespace runs one SQLite statement that
  counts the rows and sums their stored sizes, instead of fetching and decoding every document. Rows examined and
  billed bytes are unchanged. Filtered, field-specific, mixed-aggregate, multi-query, encrypted and pinned counts
  keep the original path.
* Simple unfiltered BM25 within the posting budget (20,000 postings by default) scores IDs directly and keeps only
  the requested page in a heap, ordered by descending score and ascending typed ID. Composite or filtered rankings
  and searches over the budget keep the previous paths.
* The Count statement cannot be interrupted, so the query deadline is checked before it starts and after it returns
  (an expired deadline still returns HTTP 503).

## k6 read benchmark

Six valid runs per revision, alternating revisions over three rounds; no run had errors or dropped arrivals, and
both revisions matched all 207 locked responses. Each cell is the median of the six runs' percentiles, with the
lowest and highest run in brackets, in milliseconds. About 162 requests per operation per run, so a run's p99 is
its second or third slowest request.

Source: [`results/r6-80231e2-vs-review/`](benchmarks/read_perf/results/r6-80231e2-vs-review/) (`base/run-*.json`,
`candidate/run-*.json`).

| Read | Base p50 | Candidate p50 | Base p95 | Candidate p95 | Base p99 | Candidate p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Count | 30.60 (28.60–33.92) | 5.75 (4.88–6.18) | 41.56 (34.71–49.36) | 8.68 (7.14–8.92) | 70.53 (38.39–86.49) | 9.93 (7.75–11.40) |
| ANN | 6.87 (5.93–8.08) | 7.86 (7.14–8.58) | 11.95 (8.68–17.07) | 11.07 (10.33–11.78) | 35.18 (26.21–51.93) | 12.88 (12.07–14.22) |
| BM25 | 9.13 (8.09–10.53) | 8.11 (7.27–8.59) | 30.36 (11.08–37.91) | 11.53 (10.29–12.25) | 38.45 (28.48–51.87) | 29.82 (27.23–40.82) |
| Metadata | 4.20 (3.54–5.11) | 4.60 (3.90–4.99) | 6.49 (5.22–8.55) | 6.58 (6.08–7.99) | 7.76 (6.34–14.17) | 8.18 (7.17–10.55) |
| Mixed | 8.23 (7.51–9.61) | 7.01 (6.17–7.56) | 34.19 (30.87–39.18) | 10.33 (9.17–11.22) | 53.07 (35.02–65.30) | 13.04 (11.68–13.87) |

Reading:

* Count improved at every percentile and the run ranges do not overlap. The mix's p95 and p99 follow, because
  the other reads no longer queue behind 30–80 ms counts.
* BM25 improved consistently at p50 and p95. Its p99 gain is modest and noisy: −22% on the medians, with
  overlapping run ranges.
* ANN code is unchanged. Its p99 fell (ranges do not overlap), which fits less queueing behind counts. Its p50
  rose by about 1 ms (+14%); the review also saw a rise, but a later sequential five-run repeat shows +2.1%
  ([`r6-reproduction/reproduction.log`](benchmarks/read_perf/results/r6-reproduction/reproduction.log)), so the
  size and cause of the rise are not established.
* Metadata shows no reliable change: p50 +9.5% and p99 +5.5% on the medians here, inside each other's run ranges,
  and −7.1% and −10.2% in the repeat.

## Count and BM25 at 50,000 documents

One namespace of 50,000 documents with one full-text field, 30 sequential timed requests per query on one
keep-alive connection, two runs per revision. Client wall time p50 / p95 in milliseconds, run 1 and run 2.

Source: [`results/r6-scale-50000/`](benchmarks/read_perf/results/r6-scale-50000/) (`base-*.json`,
`candidate-*.json`).

| Query | Base | Candidate |
| --- | --- | --- |
| Unfiltered Count | 147.34 / 163.54, 139.80 / 164.78 | 9.41 / 11.29, 11.83 / 17.22 |
| BM25, two rare terms | 7.03 / 8.70, 7.15 / 9.77 | 4.36 / 5.96, 5.62 / 10.28 |
| BM25, one term in 18,000 documents (inside the budget) | 97.29 / 116.28, 88.78 / 109.47 | 38.43 / 65.02, 38.86 / 68.00 |
| BM25, a term in every document (over the budget) | 201.57 / 250.44, 221.37 / 240.59 | 181.99 / 209.46, 191.31 / 205.73 |

The Count gain grows with size. A query over the posting budget takes the unchanged streaming path; its
difference here is within the base's own run-to-run spread.

## CI gate

The `read-performance` job runs the candidate's harness against the pull request's base and the candidate,
`READ_RUNS=5` valid runs each on one server per revision. `run.py` lists a run with dropped arrivals or errors as
invalid, measures once more, and exits 3 if it still has fewer valid runs than requested. The base runs with
`--lock report`, so a pull request that intentionally changes a locked response lists the differences instead of
failing; the candidate's lock is strict. If the base stays invalid or cannot run the harness, the job warns and
runs only the candidate checks.

`compare.py` takes, per operation and per p50, p95 and p99, the median over valid runs of each run's percentile.
A check fails only when the candidate exceeds the base by both a relative margin and an absolute floor: p50 30% and
1 ms, p95 60% and 2 ms, p99 200% and 5 ms. The p99 check therefore catches only a tail that roughly triples. The
margins, and their simulated false-failure and detection rates, are documented in `compare.py` and reproducible with
`benchmarks/read_perf/gate_sim.py`.

On the runs above: base against candidate passes (exit 0;
[`compare-base-vs-candidate.txt`](benchmarks/read_perf/results/r6-80231e2-vs-review/compare-base-vs-candidate.txt)).
Each revision against itself, runs 0, 2, 4 against 1, 3, 5, also passes (exit 0;
[`compare-base-even-vs-odd.txt`](benchmarks/read_perf/results/r6-80231e2-vs-review/compare-base-even-vs-odd.txt),
[`compare-candidate-even-vs-odd.txt`](benchmarks/read_perf/results/r6-80231e2-vs-review/compare-candidate-even-vs-odd.txt)).

## Reproduction

Run from `reef/` with Python 3.12, `requirements-dev.txt` and k6 v1.3.0 on `PATH`. The lock includes exact
floating-point output, so investigate CPU and dependency differences before diagnosing a mismatch. Replace
`80231e2` with the desired reference.

```bash
export OPENBLAS_NUM_THREADS=1 GOMAXPROCS=2
work=$(mktemp -d)
mkdir -p "$work/base/benchmarks"
git archive 80231e2 reef | tar -xf - -C "$work/base"
cp -R benchmarks/read_perf "$work/base/benchmarks/"
(cd "$work/base" && python -m benchmarks.read_perf.run --lock report --runs 5 --out "$work/reference")
python -m benchmarks.read_perf.run --runs 5 --out "$work/proposed"
python -m benchmarks.read_perf.compare "$work/reference" "$work/proposed"
python -m benchmarks.read_perf.run --trace --out "$work/trace"
```

`--trace` serves one run through `benchmarks/read_perf/trace.py` and writes `trace.jsonl` with each request's
server time in the search, document scan, vector, postings and metadata phases. The output of this block is in
[`results/r6-reproduction/`](benchmarks/read_perf/results/r6-reproduction/).

The runner creates a private SQLite database and binds Uvicorn to an ephemeral loopback socket. It seeds 12 catalogs
of 1,400 documents with 64-dimensional vectors, short titles and regions, plus one namespace with deleted and patched
rows that only the contract cases read. Clocks are fixed at setup. Counts, cosine ANN and BM25 use
`POST /v2/namespaces/{name}/query`; metadata uses `GET /v2/namespaces/{name}/metadata`. k6 sends 24 fixed arrivals
per second for 36 seconds with 16 preallocated virtual users and keep-alive; every fourth cycle replays contract
cases (including the reader, anonymous and bad-input requests), and percentiles use the other cycles.

The 207 locked cases cover each catalog and operation as admin, read-only user, anonymous client and admin with bad
input, plus contract-only shapes (filtered and multi-query counts, BM25 pages and offsets, composite and filtered
rankings, and the edited namespace). Each case checks status, Content-Type, Retry-After and a SHA-256 digest of the
body with only `server_total_ms` and `query_execution_ms` zeroed. The runner checks all 207 before load; k6 checks
every response it sends under load against the 192 per-catalog cases.
