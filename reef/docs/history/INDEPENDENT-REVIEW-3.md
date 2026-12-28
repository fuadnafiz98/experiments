# Reef independent review and handoff

**Final tested code at 070f928.** For an independent review, start at the repository root with `git diff 2b90421..070f928 -- reef/reef reef/tests`. Read the integration and BM25 sections before the historical review. The highest-risk changes are durable job identity, admission under cancellation, and candidate pruning with filters.

The final run of `scripts/verify.sh` with the expanded settings below passed Ruff, 987 tests and 12 subtests, including simulation seeds 0 through 31 at 512 steps each and 3,000 wire steps with seed 82. One Starlette deprecation warning remains. Lean agreed on 7,203 / 2,187 / 1,248 comparisons. Both model runs passed 7/7, retries 4/4, fixtures 121/121 and both TypeScript checks passed. Docker image validation remains outstanding.

The historical baseline is `484a94d` on top of `ae4069c`. The branch had advanced to `357c721` with review notes only. All baseline checks used a separate detached checkout. The next code review should start with `git diff 357c721..f138874 -- reef/reef reef/tests` at the repository root. The fifth batch landed separately during verification. The historical sections below predate its integration.

**Decision.** The baseline has two API regressions, a worker starvation problem at higher concurrency settings, and a durable job identity problem inherited from before this range. Fixes are committed below. IVF recall is too data dependent to promise a quality floor. Use exact kNN where recall matters and size memory for concurrent scans. No hosted service or production data was used.

## Update after upstream 2b90421

The upstream branch advanced during review. Merge `4c1f26d` reconciled the ANN, API, recall and storage changes with this work. Review `git diff 2b90421..4c1f26d -- reef/reef reef/tests` at the repository root. Check the combined deadline, async recall timeout counters, namespace generation migration and background recovery first. The review checkpoint before integration passed 943 tests plus 12 subtests, expanded simulation and fuzz settings, Lean, SDK and TypeScript checks.

* **Accuracy and cost.** Automatic ANN now uses an exhaustive scan through 100,000 vectors per column. On clean integration revision `92caf36` the [20-query Gaussian 10k run](../../benchmarks/results/review3/integrated-gaussian-10k.json) reached 1.00 recall@10 for both ANN and kNN, with medians of 49.96 and 36.81 ms under concurrent verification. The same 20-query baseline ANN reached 0.47. I favor this default for a single instance. It trades latency for predictable recall, with a potential quality drop above the threshold. Do not extrapolate 1.00 past it. The 100k rerun below was on the old algorithm. Training still starts at 2,000, so small columns pay for an index the automatic path may never probe.
* **Memory.** The 1,080-case differential uses five-row batches, tied data, two metrics and three encodings. The running cutoff cannot increase. Keeping every key within the margin protects ties across batches. Distance matrices are bounded, but the candidate list can still grow with all tied rows or a broad filter. Recall sampling also lists keys. The debug ground truth and exact ANN can share sidecar data, so keep an independent document-based oracle and run index verification.
* **Operations.** A direct Uvicorn smoke on the integrated source saw 200 with writable true and startup done, rejected unauthenticated metrics with 401, returned 77 metric samples with authentication and found the written ID 42. SIGTERM produced both the shutdown-complete and final-checkpoint messages, with Python return code -15 (shell 143). Preserve this signal and configure supervisors deliberately. Do not treat every 143 as clean. Compose configuration validated. Building and running the image still needs a larger Docker volume.
* **Disk.** The 507 regression limits SQLite pages. It does not reproduce an exhausted filesystem that cannot extend its WAL. A delete can fail on such a volume. Preserve headroom and free unrelated space first. Old databases require the offline vacuum to enable incremental reclamation. An automatic rewrite on startup would require extra disk and downtime without operator scheduling. Follow the [operating guide](../../README.md).
* **Documentation.** `92caf36` corrects upgrade, health, disk, access and supervision guidance, exposes the exact threshold through Compose and labels the older performance tables and recording. The MP4 has not been recaptured.

## Filtered BM25 follow-up

In `50b1c4f`, broad filters that lack a selective attribute plan can use a small set of matching postings. The scalar equality stream retains priority. The bounded path requires a safe filter, at most 4,096 postings and the planner's smaller row and query budgets. It collects the union of matching documents and retains full-namespace scoring statistics. The engine applies the complete predicate before ranking and pagination. A query that could raise an error on an excluded row must still scan.

Run `PYTHONPATH=. python docs/history/reports/r3_bm25.py` from reef. To compare older code, set PYTHONPATH to the absolute path of a separate checkout's reef directory at `a097862`. I measured both revisions. With 500 rows, 10 containing quartz, the range filter and conjunction each went from 500 decoded documents to 10. Both returned the same complete scores and pages as the exhaustive source. For coral, a term present in all 500 documents, both versions still examined 500 rows. This addresses rare terms, including supported combinations of BM25 leaves. It leaves broad common terms, unsupported expressions and some prefix searches on the scan path.

## Findings by historical commit

### fb1786a — initial review

The nine completed sections contain 90 entries. The status lines added later tally to 35 fixed, 25 partly fixed and 30 open. They count entries, including the same nine-kNN complaint in two sections. The tenth reviewer never ran. Two recommendations conflict with current public documentation, detailed below. Some evidence names local scripts missing from the repository. Treat the [ledger](REVIEW-2.md) as leads. I have not independently adjudicated all 90 entries. This commit changed no runtime behavior or tests. The truncated machine-generated headings have since been replaced with section names.

### 851e6fd — requests, storage and maintenance

* The default 8 executing and 16 waiting configuration handled saturation. On a real Uvicorn socket the 25th query received 429, the write succeeded and health reported writable. A disconnected request, a validation error and a timeout left the counters at zero after execution finished. **Reproduced defect at 40 executing and zero waiting.** Hold 40 distinct namespaces in the query handler, send a write and another query. Both waited over 400 ms. Overflow returned 200 after release. Shared AnyIO capacity prevented timely admission. `d674022` takes the ticket before dispatch and budgets query workers separately. The same write took 9.8 ms and overflow returned 429 in 6 ms. See [TCP and WAL probe details](reports/r3-admission-wal.md). No guarantee of FIFO fairness or cancellation on disconnect. Uvicorn can independently return 503 at its connection cap.
* The decoded size check worked. With `gzip.compress(b'{"x":[' + b'[],' * 2666665 + b'[]]}')` and tracemalloc started after compression, the 7,814-byte case was accepted at `ae4069c` with a 349,995,218-byte Python allocation peak. At `484a94d` it failed at the 4 MiB decoded limit with an 8,451,221-byte peak. This measures parser allocations, excluding transport and native RSS.
* The split-out training tests and original stalled-writer case pass. Publication rechecks eligibility, namespace identity, metric, vector configuration and generation. `trained` stores the population when sampling began, even if k-means uses fewer rows. A 40-row training run overlapping an insert publishes once, drains generation zero and passes the index verifier. A shrink below eligibility prevents publication. A fourfold growth can make another training pass due once older rows migrate and another write triggers maintenance. There is no unconditional retry loop. A shift in the distribution without growth can leave poor centroids indefinitely. Maintenance depends on future writes or startup.
* Recovery survives ordinary per-job failures. **Inherited data-integrity defect reproduced at ae4069c and 484a94d.** Write ID 1 to src, enqueue a copy to dst without running it, delete src and forget its tokens, recreate src with ID 2, then call `operations.recover(Store(path))`. The destination received ID 2. `f138874` checks durable generations under the publication transaction, including replacement during recall. It redacts unexpected errors. Review `tests/test_operation_fixes.py` for restart, concurrent completion, empty replacements and intervening create/delete. Same-lifetime writes remain visible. Explicit destination deletion forgets tokens. **Upgrade** back up first and drain queued jobs if possible. Older pending jobs lack bindings and finish with a poll-result 409. Resubmit them after checking namespace ownership. Deleted namespace names leave generation records. Budget for that growth if names churn.
* The 4 MiB decoded non-write cap, JSON container budget, recall product and output limits, advisory file lock and local writable header are deployment choices. The [recall reference](https://turbopuffer.com/docs/recall.md) supports omitting num for a supplied rank and restricts an explicit num to one. It does not establish every local resource cap. Format 4 excludes long attribute postings and rebuilds on upgrade. The long-string tests compare answers against scans and reject incomplete plans.

### 16b0e2a — query behavior and index split

1. **Wrong acceptance of overweight multi-queries.** Write a vector [1,2], repeat a top-1 kNN query with an ID filter nine times under queries. Baseline HTTP 200, corrected HTTP 400. [Limits, note 16](https://turbopuffer.com/docs/limits.md) charges two slots per kNN and rejects totals above 16. Eight kNN or seven kNN plus two ANN fit. Seven plus three exceed the limit.
2. **Wrong protection of signed scores.** With signed integer n = -1, query top-1 with `["Max",[-1,["Attribute","n"]]]`. Baseline HTTP 200 with empty rows, corrected HTTP 400. With zero in place of -1 both accept. The [FTS reference](https://turbopuffer.com/docs/fts.md) requires a nonnegative scalar for this protection. `81599ff` restores both checks. [Reranking pricing](https://turbopuffer.com/docs/reranking.md) counts the query once per candidate, consistent with the token change. Actual tokenization depends on the model.
3. **Deadline gaps.** The original filter loop could time out while indexed batches and multiple partitions had incomplete coverage. `89f54f2` starts a common budget after admission, propagates it to pinned workers and checks indexed work, partitions, recall and completion. Run the fake-clock cases in `tests/test_review2_semantics.py`. A single native call, blocking provider or SQLite operation can overshoot. Writes and admission waits have separate rules.
4. Fractional operands against integers, aggregate overflow and unknown ordering fields have rejection tests. Provider prevalidation, grant restrictions and minimum environment-key length are useful local policies. Their exact hosted error codes and precedence in compound invalid requests remain unverified. Reef still supports unfiltered kNN by default. Use `REEF_REQUIRE_KNN_FILTERS=1` for stricter clients.
5. The split goes beyond moving functions. A normalized AST comparison of the old index with index, index_meta, index_cli, ann, ivf, attributes and config showed extracted training predicates, shared environment parsing, named records and a decomposed verifier. I found no result divergence in a fresh 450-query comparison. The same seeded data went through two metrics, three write batches and deletes, with training and migration thresholds reduced. Every filtered ANN or kNN answer matched a full scan and both revisions produced byte-identical output. All probes were enabled. This does not cover approximate selection or prove behavior for all environment values or corrupted files.

### 484a94d — benchmarks, demo and operational guidance

The compatibility table contains 251 verified, 10 partial and 2 missing labels. The historical 25-row sample refers to lines before six lines were inserted. I followed the cited cases through the Python and SDK runs and added spot checks for Embed kNN, billing shape, single-leg RRF rejection, oversize top-k, string ID and attribute-count limits, fixed vector schema and both branches of a new-value condition. These checks passed. The original ad hoc scripts are absent. I cannot certify the exact 25-probe run or all 251 labels. The conflicting slot and score rows show why a green fixture run alone is insufficient. `853f215` updates those rows and corrects the README claim about holding the write lock during automatic embeddings.

The MP4 reports H.264, 1280 × 720, 236.32 seconds via ffprobe. I did not regenerate the recording or validate every frame. The benchmarks below measure the original code. They do not predict the performance of the corrections.

## Edited test audit

| Test file | Assessment |
| --- | --- |
| test_admission.py | Raising process capacity to 32 isolates the namespace gate. Separate saturation tests exercise the global gate. Changing the nine-kNN assertion to any success lost a valid boundary check. Restored with mixed-weight cases. |
| test_contract.py | Immediate 400 with no Location is consistent with rejecting invalid input early. It no longer exercises polling a failed admitted job and alone cannot prove no row was stored. The valid 202 and polling assertions remain. |
| test_limits.py | Raising the container cap in the off-thread parsing case lets that case reach the intended workload. Dedicated default limit tests remain. |
| test_index.py | New expectation of one 40-row sample matches publication policy. It also checks zero-generation drain and verifier results. Renamed the misleading test. Patches moved to the modules now doing the work. |
| test_query_validation.py | Removing the negative-literal Max case weakened coverage. Restored, with more signed-score cases. |
| test_local_extensions.py | Counts 6 and 7 follow repeated query accounting. Local estimates still differ from provider tokenizers. |
| test_benchmarks.py | Retains the old kNN and hybrid assertions, adds recall@100 and BM25 oracle checks. Shared conftest helper extraction preserved the tested operations. |

## Reproduction results

The [five raw runs](../../benchmarks/results/review3/) record the full baseline revision, options and machine. This host reported three visible cores with a two-CPU quota. I used one OpenBLAS thread. Some runs overlapped other checks, including a low-priority simulation during 100k ingest. Timings are descriptive, with no speedup claim.

| Workload, seed 0, 384 dimensions | ANN queries | ANN recall@10 | ANN p50 | Exact kNN p50 |
| --- | ---: | ---: | ---: | ---: |
| Clustered 10k | 50 | 1.000 | 37.24 ms | 41.16 ms |
| Gaussian 10k | 50 | 0.448 | 34.36 ms | 43.83 ms |
| Gaussian 10k, all probes | 50 | 1.000 | 132.69 ms | — |
| Gaussian 100k | 20 | 0.310 | 152.96 ms | 407.01 ms |

All three reported default recalls reproduced. The handoff example runs 20 queries at 10k, yielding 0.47. The published 50-query result was 0.448. The earlier 43 ms exact median was close. The all-probe median differed from 153 ms. Both BM25 workloads matched the oracle on all ten queries each in each default table run. Gaussian 10k hybrid ID overlap with exact-leg fusion was 0.83. No separate 64- or 128-probe sweep was attempted.

**WAL.** I repeated the reported 10-second schedule on 484a94d using the reader and checkpoint instrumentation from `benchmarks/wal_overlap.py`, fresh databases under /dev/shm, three staggered 30 ms readers and 200 new rows of 500 bytes per write. A monotonic 10-second loop replaced the fixed write count. At threshold zero, 888 commits peaked at 229,261,552 bytes. At 64 MiB, 723 commits peaked at 67,271,392 bytes. This reproduced the smaller peak. The earlier 544 MB peak did not reproduce. The test compared on/off in the same version while other checks ran. With a continuously held starting snapshot the reduced probe reached 14,160,472 bytes in both cases. Monitor actual WAL size and long reads even with checkpointing enabled.

### Commands for another reviewer

Run from `reef/` with Python 3.12, requirements-dev.txt, Ruff 0.17.7 and Lean 4.8.0. Pin Blowfish to `937ca88c61a84ae0d119417823fb36e24d83bf42`. Keep the ports in REVIEW-HANDOFF.md free. The fixture harness enables legacy i8. The baseline ran the normal verification first and the two expanded suites separately.

```bash
export OPENBLAS_NUM_THREADS=1
export REEF_TEST_SEEDS="$(seq -s, 0 31)" REEF_TEST_STEPS=512
export REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000
scripts/verify.sh /path/to/blowfish
python -m benchmarks.admission
python -m benchmarks.wal_overlap

scratch=$(mktemp -d)
for rev in 851e6fd 16b0e2a; do
  mkdir "$scratch/$rev"
  git archive "$rev" reef | tar -xf - -C "$scratch/$rev"
  PYTHONPATH="$scratch/$rev" python docs/history/reports/r3_split.py > "$scratch/$rev.jsonl"
done
wc -l "$scratch"/*.jsonl
cmp "$scratch/851e6fd.jsonl" "$scratch/16b0e2a.jsonl"
```

For the historical benchmark run these commands inside a clean 484a94d checkout. For clustered data change the corpus. For 100k change the document count, use 20 queries and a scratch volume with at least 2 GiB free. For all probes replace the workload and counts options with `--only ann,ann_filter_score --server-env REEF_ANN_PROBES=all`.

```bash
OPENBLAS_NUM_THREADS=1 python -m benchmarks.run --docs 10000 --dims 384 \
  --corpus gaussian --queries 50 --seed 0 --batch 1000 --threads 2 --duration 6 \
  --only ingest,ann,knn,ann_filter_cat,ann_filter_tenant,ann_filter_score,bm25,bm25_filter,hybrid,concurrency,restart \
  --counts knn=8,bm25=10,bm25_filter=10,hybrid=10,restart=6 --workdir /tmp --out /tmp/gaussian-10k.json
```

## Verification and release limits

The baseline passed Ruff, 895 tests and 12 subtests. The expanded simulation and wire tests separately passed 33 cases (32 × 512 steps and seed 82 × 3,000 steps). Lean agreed on 7,203 storage traces, 2,187 gate traces and 1,248 aggregate cases. The compatibility harness passed 121/121 fixtures, two 7/7 model runs, 4/4 retry scenarios and TypeScript smoke and retry checks. The Lean comparisons cover specific finite models. They do not prove Python, SQLite, the scheduler, ANN quality or a future Rust implementation correct.

**Docker remains unverified.** With the local trust bundle mounted as the Dockerfile's trust secret, dependency installation succeeded. The VFS driver exhausted the workspace volume copying the next image layer. A fallback container using the cached base also ran out of space before it could start. These attempts disrupted two test runs. Repeat a clean build on a host with sufficient Docker storage, check CPU, memory, process and read-only limits, then write, restart and read back a row. The real TCP admission probe used Uvicorn directly.

### Next review order

1. Test migration from a production-shaped backup and crash/restart around enqueue, delete, copy, branch and completion. Verify token visibility and redaction, including encrypted namespaces. Check tombstone growth under repeated creation and deletion of distinct names.
2. Repeat saturation with concurrent large provider requests and async recalls. Probe pinned workers, cancellation, fairness for wide requests and memory at the Compose limit. The current probes prove bounded scenarios only.
3. Validate ANN defaults and memory against real embeddings and restrictive filters. Test both sides of the 100,000-vector threshold introduced by the fifth batch. Keep the 100k results here as the pre-change baseline.
4. Benchmark filtered and composite BM25 against a scan oracle. Audit the remaining compatibility rows against the live reference and preserve probes in version control. Separate locally chosen limits from claims about hosted behavior.
