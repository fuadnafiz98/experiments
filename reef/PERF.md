# Reef read latency

Base: commit `80231e2` on `reef-self-hosted`. Candidate: the `reef-read-performance` change (`c3fd98b`) with the
fixes from its independent review ([`docs/history/INDEPENDENT-REVIEW-5.md`](docs/history/INDEPENDENT-REVIEW-5.md)). One local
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

## Round r7: single-term BM25 stream and f32 vector writes

Base: commit `c55ad2d`. Candidate: the working tree after r7, which vectorises the scoring of an unfiltered
one-term BM25 query whose postings exceed the posting budget (`text_index._single_term_winners`) and rounds f32
vectors through NumPy in one step when every coordinate is a plain float (`schema._f32_fast`). Same host and
software as above. Commands, rounds and file layout: [`results/README.md`](benchmarks/read_perf/results/README.md).

k6 read benchmark, five valid runs per revision, alternating; median of the runs' percentiles in milliseconds. Both
revisions matched all 207 locked responses in every run and `compare.py` passes (exit 0). Source:
[`results/r7-c55ad2d-vs-tree/`](benchmarks/read_perf/results/r7-c55ad2d-vs-tree/) (`base/run-*.json`,
`candidate/run-*.json`, `compare-base-vs-candidate.txt`).

| Read | Base p50 | Candidate p50 | Base p95 | Candidate p95 | Base p99 | Candidate p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Count | 5.92 | 5.90 | 8.73 | 8.66 | 10.07 | 11.64 |
| ANN | 8.02 | 8.10 | 11.89 | 11.65 | 13.77 | 14.42 |
| BM25 | 8.26 | 8.03 | 12.46 | 13.09 | 33.70 | 35.11 |
| Metadata | 4.76 | 4.77 | 7.50 | 7.44 | 8.82 | 9.20 |
| Mixed | 7.20 | 7.25 | 11.19 | 10.71 | 14.43 | 16.96 |

One namespace of 50,000 documents (Zipf text over 5,000 terms, 384-dimension f32 vectors), three rounds per
revision, 30 timed requests per shape after 5 warm-ups, uncompressed responses; median over rounds of each round's
client p50 / p95 in milliseconds. Every round of both revisions returned the same body for each shape. Source:
[`results/r7-c55ad2d-vs-tree/summary.txt`](benchmarks/read_perf/results/r7-c55ad2d-vs-tree/summary.txt)
(`shapes/*.json`, produced by `benchmarks/read_perf/shapes.py`).

| Query | Base | Candidate |
| --- | --- | --- |
| BM25, one term in 45,210 documents (over the budget), limit 10 | 164.0 / 188.1 | 66.1 / 106.9 |
| Same, offset 90 | 178.6 / 197.1 | 77.7 / 114.3 |
| Same, limit 1,000 | 284.0 / 357.3 | 172.5 / 212.2 |
| BM25, that term plus a rare term (unchanged path) | 176.2 / 211.9 | 190.1 / 252.6 |
| BM25, one term in 5,007 documents (inside the budget, unchanged) | 13.7 / 33.0 | 15.9 / 34.3 |
| BM25 with a selective / broad filter (unchanged) | 18.2 / 24.4, 59.5 / 90.2 | 14.7 / 16.4, 45.6 / 75.8 |
| ANN, limit 10 (unchanged) | 310.8 / 348.7 | 282.2 / 335.5 |
| ID lookup (unchanged) | 3.1 / 5.4 | 2.6 / 3.6 |

Ingest of 20,000 such documents over HTTP in batches of 1,000, three rounds: base 1,352, 1,251 and 1,319 rows/s,
candidate 1,488, 1,509 and 1,504 rows/s (median +14%). Source: `results/r7-c55ad2d-vs-tree/ingest/*.json` and
`summary.txt`.

What did not improve: the k6 workload is unchanged within noise, as expected, because its 1,400-document catalogs
never exceed the posting budget and it does not write; its larger p99 differences (Count +15.5%, Mixed +17.5%) are
each one or two requests per run. At 50,000 documents only the one-term BM25 query over the budget got faster; the
two-term query over the budget still uses the per-document stream (about 180–200 ms), and the scan-shaped reads
(filtered or grouped Count, order by attribute) still decode every document's vector and take seconds. The worse
medians for the two-term and mid-term queries in the main table reversed in a rerun with the same alternation
([`shapes-recheck/`](benchmarks/read_perf/results/r7-c55ad2d-vs-tree/shapes-recheck/)), and the filter, ANN and ID
lookup rows run unchanged code, so their differences are run-to-run spread, not gains. A limit-1,000 page still
takes about 170 ms; where that time goes was not profiled.

## Round r8: scan-shaped reads, multi-term BM25, gzip and early rejection

Base: commit `cc982be`. Candidate: the commit that adds this section. Same host and software as above. Commands, sample
counts and file layout: [`results/r8-master-vs-tree/README.md`](benchmarks/read_perf/results/r8-master-vs-tree/README.md).

One namespace of 50,000 documents (384-dimension f32 vectors) on a real Uvicorn server, three alternating rounds per
revision, client p50 / p95 in milliseconds, median over rounds. Every round of both revisions returned the same body,
billing included, for each shape. The candidate has 30 requests per round; the base scans take about 5 seconds each, so
rows marked * have only 15 to 17 base requests in all (33 for the gzip page). Source:
[`summary.txt`](benchmarks/read_perf/results/r8-master-vs-tree/summary.txt) (`shapes/*.json`; the last row from
`shapes-no-index/*.json`).

| Query | Base | Candidate |
| --- | --- | --- |
| Count, `cat` Eq (20% of documents) * | 4,931.5 / 4,961.4 | 162.8 / 179.1 |
| Count, `price` range (about half) * | 4,894.6 / 5,304.6 | 321.9 / 332.2 |
| Count, both with And * | 5,065.8 / 5,272.5 | 169.2 / 183.1 |
| Count grouped by `cat` * | 5,328.6 / 5,469.3 | 358.1 / 378.1 |
| Count grouped by `tag`, `cat` Eq * | 4,846.7 / 5,357.4 | 162.0 / 174.2 |
| Order by `price` asc, limit 10 * | 5,119.1 / 5,227.2 | 352.7 / 412.5 |
| Order by `price` desc, limit 10 * | 5,290.6 / 5,595.2 | 374.5 / 441.6 |
| Order by `price` asc, `cat` Eq * | 5,063.7 / 5,333.5 | 174.5 / 213.4 |
| Order by `price` desc, `cat` Eq * | 5,336.3 / 5,806.7 | 190.3 / 225.5 |
| BM25, one common term | 62.3 / 95.1 | 41.3 / 51.5 |
| BM25, rare and common term | 185.1 / 203.6 | 48.0 / 51.6 |
| BM25, two common terms | 243.8 / 282.4 | 90.1 / 104.2 |
| BM25, five common terms | 358.4 / 400.1 | 165.8 / 207.1 |
| BM25, one common term, `cat` Eq | 47.7 / 78.8 | 28.4 / 30.3 |
| Hybrid ANN and two-term BM25, RRF | 465.9 / 503.7 | 302.7 / 340.4 |
| ANN page of 1,000 rows with vectors, identity | 688.4 / 760.9 | 534.1 / 593.5 |
| Same, gzip * | 2,333.8 / 2,476.0 | 567.9 / 624.2 |
| ANN page of 1,000 rows without vectors, identity | 400.3 / 443.2 | 387.2 / 423.0 |
| Same, gzip | 419.4 / 461.5 | 391.2 / 428.1 |
| Invalid limit, `REEF_INDEX=0` * | 5,360.1 / 5,418.5 | 2.6 / 3.3 |

The gzip gain costs bytes. On the wire, the 1,000 rows with vectors grew from 2.30 MB to 3.28 MB (+43%; 7.77 MB
uncompressed) and those without from 54.9 kB to 65.9 kB (+20%). For the page with vectors, level 1 takes 73 ms and level
9 took 1,682 ms, so level 1 is the slower choice end to end only below about 5 Mbit/s. Level 4 takes 133 ms for 2.69 MB
and would beat level 1 below about 80 Mbit/s. How much each level saves depends on the vectors: these have four decimals
before f32 rounding. Source:
[`gzip-levels.txt`](benchmarks/read_perf/results/r8-master-vs-tree/gzip-levels.txt).

k6 read benchmark, five valid runs per revision, alternating; median of the runs' percentiles in milliseconds. Both
revisions matched all 207 locked responses in every run and `compare.py` passes (exit 0). Source:
[`compare-base-vs-candidate.txt`](benchmarks/read_perf/results/r8-master-vs-tree/compare-base-vs-candidate.txt).

| Read | Base p50 | Candidate p50 | Base p95 | Candidate p95 | Base p99 | Candidate p99 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Count | 6.74 | 6.62 | 10.51 | 10.81 | 12.97 | 11.99 |
| ANN | 8.88 | 8.84 | 14.24 | 15.42 | 27.51 | 21.81 |
| BM25 | 8.49 | 8.74 | 14.92 | 13.76 | 27.48 | 42.89 |
| Metadata | 5.53 | 5.39 | 9.28 | 8.29 | 11.01 | 11.24 |
| Mixed | 7.73 | 7.73 | 13.23 | 12.27 | 19.59 | 19.87 |

When each path is taken; otherwise the query runs as before:

- **Scan without vectors** (`IndexedSource._scan_partial`): the query would scan, `REEF_INDEX` is not 0, the namespace is
  not pinned, and at least one flat dense vector is named nowhere in the query part outside its projections.
- **Filter candidates instead of a scan** (`IndexedSource._matching`): the namespace is indexed, the filter resolves to
  at most min(20,000, a quarter of the documents) posted keys, no skipped document could make it raise, and the part uses
  neither BM25 ranking nor `compute_attributes`.
- **BM25 union** (`text_index._union_winners`): one unwrapped BM25 leaf without a prefix, at most 256 distinct terms and
  500,000 postings, that already qualified for streaming: unfiltered with several terms over the posting budget, or
  filtered by one scalar Eq too broad for the candidate cap.
- **Early rejection** (`readers.reject_invalid`): the documents would be loaded whole (`REEF_INDEX=0`, a cold pin, a
  sharded or legacy search), the query embeds no text, and its error depends only on the request and schema.

Equivalence: 27,143 adversarial requests (100,143 answers across index settings) had no difference from the base in the
raw response text and none between index settings in the rows. 6,000 randomized queries in five configurations had one
difference from the base and none between configurations. That one is a behaviour change: an invalid query no longer
loads a cold pinned namespace, so the next valid query reports `cache_hit_ratio` 0 and "cold" where it used to report 1
and "hot". Source: [`equivalence.txt`](benchmarks/read_perf/results/r8-master-vs-tree/equivalence.txt).

What still scans or did not improve: range filters, unfiltered groups and unfiltered order-by still read every document
and parse everything but the vectors, so they take 320 to 375 ms here and grow with the namespace. So do filters matching more
than a quarter of the documents. Pinned namespaces on their first read and `REEF_INDEX=0` still decode whole documents,
as do scans of documents whose vectors are multi-vectors or sparse, or are named by the query. A 1,000-row page without
vectors is unchanged within noise, and most of the page with vectors is now ANN, decoding and encoding rather than gzip.
The k6 workload is unchanged within noise, as expected from its 1,400-document catalogs. Its BM25 p99 looked worse (27 to
43 ms), but five more alternating runs per revision gave 45 to 40 ms
([`k6-recheck/`](benchmarks/read_perf/results/r8-master-vs-tree/k6-recheck/compare-base-vs-candidate.txt)); it is one or
two requests per run. ANN alone, ID lookup and BM25 inside the posting budget run
unchanged code, so their differences in `summary.txt` (ANN 289 to 230 ms p50) are run-to-run spread, which also puts the
hybrid row's gain in doubt beyond what its BM25 part saves (about 137 ms).

## Round r9: ordered attribute index, counts from the index, deep pages

Base: commit `6eee885`. Candidate: the commit that adds this section. Same host and method as round r8; commands and
raw output: [`results/r9-6eee885-vs-tree/README.md`](benchmarks/read_perf/results/r9-6eee885-vs-tree/README.md).
Client p50 in milliseconds at 50,000 documents with 384-dimension vectors; every round of both revisions returned the
same body.

| Shape | Base | Candidate |
|---|---:|---:|
| Count, range filter | 317 | 5.1 |
| Count, equality on 20% | 158 | 8.3 |
| Count, Or of ranges | 356 | 10.8 |
| Grouped count, all documents | 351 | 5.8 |
| Sum over all documents | 323 | 113 |
| Grouped sum | 401 | 214 |
| Order by attribute, 10 rows | 364 | 4.6 |
| Order by attribute, offset 1,000 | 383 | 19.7 |
| Order by attribute, offset 9,000 | 384 | 119 |
| Order by, 1,000 rows with vectors | 631 | 255 |
| BM25 two terms, offset 5,000 | 581 | 123 |
| BM25 two terms, 1,000 rows | 170 | 101 |
| Count with a Not filter | 311 | 109 |

Unchanged within noise: ANN, hybrid, short BM25 pages, 1,000-row pages and id lookups. Sorts the index cannot follow
(Not filters, `limit.per`, text attributes) still read every document; a recheck over four alternations put them
within the spread between rounds (327 to 403 ms).

Costs: the database of the ingest run grew from 132.0 MB to 134.9 MB (+2.2%). Ingest of 10,000 documents with five
numeric attributes ran at 1,673 to 1,808 rows/s on the base and 1,568 to 1,769 on the candidate over five alternating
runs, which overlap. Existing databases are upgraded once at first start, about 5 s per 50,000 documents while idle,
holding the write lock for one namespace at a time.

Equivalence, as checked before the commit: about 38,000 randomized queries against the base and against
`REEF_INDEX=0`. The run found one defect, a filter that fails on some documents answered from the index, which was
fixed and has a test. The remaining differences are confined to a namespace whose values were written past the API with
the wrong type: there a range can skip the malformed document that the scan rejects.

## Compatibility round 3: recall above the exact threshold

Base: commit `96bc13b`. 200,000 vectors of 128 dimensions in 447 overlapping topics of unequal size (fixed seed,
[`benchmarks/vector_recall.py`](benchmarks/vector_recall.py)), default settings, cosine, 738 clusters. One search at a
time in the process, without HTTP. Limit 10: median of three rounds of 200 queries; other limits: of two rounds of 60.
Base and candidate ran in turn on a 4-core machine that other work shared, so latency differences below about 15% mean
nothing. Source: [`r3c-recall-200k.json`](benchmarks/results/r3c-recall-200k.json).

| Search | Recall, base | Recall, candidate | p50 / p99 ms, base | p50 / p99 ms, candidate |
| --- | ---: | ---: | ---: | ---: |
| Limit 10, no filter | 1.000 | 1.000 | 104 / 147 | 108 / 161 |
| Limit 10, filter keeps 10% | 0.9995 | 0.9995 | 112 / 153 | 118 / 166 |
| Limit 10, filter keeps 1% | 0.971 | 1.000 | 126 / 180 | 33 / 40 |
| Limit 10, filter keeps about 10%, all in other topics than the query | 0.884 | 0.930 | 129 / 215 | 134 / 314 |
| Limit 100, no filter | 1.000 | 1.000 | 112 / 137 | 115 / 146 |
| Limit 100, filter keeps 10% | 0.977 | 0.984 | 136 / 171 | 184 / 263 |
| Limit 1,000, no filter | 0.977 | 0.984 | 139 / 182 | 171 / 223 |
| Limit 1,000, filter keeps 10% | 0.770 | 1.000 | 261 / 327 | 425 / 488 |

The base already reached 0.95 for the first three rows on this data. What changed:

* A filter that the index can test, and that matches no more documents than the first probes hold (8% of the column, at
  most 20,000), is answered exactly from its matches.
* Other searches probe on until about 20 times the page passes the filter, judged by the share of the tested rows that
  pass. Recall was about 0.97 wherever that ratio was 18.
* If that takes more than a quarter of the column, the exact scan answers. It keeps the column in memory if
  `REEF_VECTOR_CACHE_BYTES` allows. For this column that is about 122 MB by the cache's own estimate; the peak grew by
  115 MB in the fourth row. A column too large for the cache is read from the database, which is slower.
* `REEF_ANN_PROBES` still fixes what is probed; none of this applies then.

A filter that is related to the vector and points away from the query stays the weakest case. On vectors without any
clusters the first probes are the same, so an unfiltered page of 10 has the recall it had (0.59 at 120,000 Gaussian
vectors in an earlier check). `kNN` without a filter took 63 ms here once the column was in memory, against 84 ms for
probing in the same quiet minute (40 and 200 queries): for a column that fits the cache, a higher `REEF_ANN_EXACT_BELOW`
gives exact answers and may well be faster.

## Compatibility round 3: queries executing at once

One Uvicorn process, two namespaces of 50,000 documents each (384 dimensions), closed-loop clients sending 40% vector,
30% BM25 and 30% filtered sort queries. Median of three rounds of 8 seconds with a new server each; the load came from the
same 4 cores. Refusals are 429 answers as a share of all answers; a refused client tried again after 0.1 s, sooner than
`retry-after-ms` asks, which inflates the share at 32 clients. Script:
[`benchmarks/concurrency_limit.py`](benchmarks/concurrency_limit.py), source:
[`r3c-concurrency-50k.json`](benchmarks/results/r3c-concurrency-50k.json).

| Clients | `REEF_MAX_CONCURRENT_QUERIES` | Answers per second | p50 ms | p99 ms | Vector p50 ms | Refused | Peak memory MB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 4 | 8 | 29.2 | 92 | 370 | 230 | 0% | 271 |
| 4 | 12 | 30.0 | 88 | 377 | 226 | 0% | 268 |
| 4 | 16 | 33.8 | 77 | 313 | 205 | 0% | 270 |
| 4 | 24 | 33.7 | 70 | 311 | 207 | 0% | 266 |
| 16 | 8 | 25.7 | 518 | 1,459 | 821 | 4.0% | 346 |
| 16 | 12 | 23.0 | 487 | 1,551 | 1,206 | 0.5% | 350 |
| 16 | 16 | 22.7 | 388 | 1,678 | 1,411 | 0% | 352 |
| 16 | 24 | 23.0 | 374 | 1,655 | 1,425 | 0% | 352 |
| 32 | 8 | 18.3 | 714 | 1,669 | 1,070 | 76.8% | 400 |
| 32 | 12 | 18.6 | 862 | 2,168 | 1,584 | 61.4% | 415 |
| 32 | 16 | 19.7 | 997 | 2,566 | 1,918 | 26.1% | 422 |
| 32 | 24 | 21.4 | 1,007 | 3,061 | 2,447 | 1.0% | 426 |

No limit is reached with 4 clients, so the spread of those rows (15%) is noise. The process used 1.5 to 1.8 cores
throughout: the interpreter, not the limit, bounds the throughput. A higher limit turns refusals into waiting: at 16
clients, 16 instead of 8 avoids the 4% of refusals and makes the median vector query 72% slower. The numbers do not
clearly favour another value, so the default stays 8. Set 16 for clients that cannot retry a 429.

## Compatibility round 3: write cost, patterns and sparse vectors

100,000 documents, one process, base and candidate in turn on a 4-core machine that other work shared.

Round 2 had stored every string, UUID and array element twice. Now each value is stored once, in the attribute index in
value order. A schema made up mostly of strings was not timed.

| Index format | Writing, two runs | File |
| --- | ---: | ---: |
| 6, before round 2 | 15.4 / 14.6 s | 103.3 MB |
| 8, round 2 | 24.8 / 24.3 s | 137.9 MB |
| 9, now | 13.4 / 13.4 s | 96.5 MB |
| 9, one short string attribute with `glob`, `regex` or `fuzzy` | 18.2 / 20.2 s | 123.3 MB |

Median query times with the trigram index switched off and on:

| Condition | Rows, off / on ms | Count, off / on ms |
| --- | ---: | ---: |
| Regex, rare text | 1,122 / 9 | 609 / 9 |
| Regex `(reef\|kelp)-0012` | 1,042 / 22 | 482 / 29 |
| Glob `*-01234*` | 1,120 / 9 | 628 / 9 |
| IGlob `*RBO-0123*` | 1,067 / 22 | 590 / 23 |
| Glob, 959 matches | 1,026 / 24 | 567 / 25 |
| Glob, 20% of the documents match | 1,198 / 444 | 604 / 309 |
| Fuzzy, distance 1 | 844 / 9 | 334 / 11 |

A pattern without three literal characters in a row, and a Fuzzy with distance 2 of which one piece is common, scan either
way.

Sparse vectors: 51 dimensions per document, 30,000 different ones. The candidate has two runs.

| | Base | Candidate |
| --- | ---: | ---: |
| `SparseKNN`, no filter, median | 2,674 ms | 26 / 34 ms |
| With a range filter | 2,707 ms | 42 / 64 ms |
| With a `Not` filter | 3,209 ms | 95 / 156 ms |
| With the filter Glob `*1` | 2,772 ms | 28 / 34 ms |
| With an `Eq` filter that keeps 10% | 262 ms | 34 / 43 ms |
| Writing in batches of 1,000 | 14.5 s | 29.0 / 31.1 s |
| 500 writes of one document | 1.7 s | 2.6 s |
| File | 168 MB | 228 MB |

The background build for 100,000 documents that existed already took about 60 s and held the write lock for at most 60 ms at
a time.
