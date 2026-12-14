## Reef benchmark harness: report

The benchmark harness is built and the 10k x 384 baseline has run. The harness's own lint, format and test checks pass. The full suite is 304 passed, 4 xfailed, 12 subtests. Repo-wide `ruff check .` currently fails, but only on `tests/test_oracle.py`, which is another agent's untracked work-in-progress file, not mine (details at the end). I did not edit any existing file and ran no state-changing git commands.

### Files created
- `/home/user/experiments/reef/benchmarks/__init__.py`
- `/home/user/experiments/reef/benchmarks/generate.py`: seeded corpus and query generators, plus float64 ground truth with one filter mask per query.
  - Vectors: float32 mixture of about sqrt(N) Gaussian clusters.
  - Vocabulary: 20k synthetic words, each ending in "x" so none is a stopword, sampled with Zipf weights (exponent 1.07).
  - Attributes: text, cat, tenant, score, ts.
- `/home/user/experiments/reef/benchmarks/harness.py`: `Server` class, which spawns uvicorn on a free port with its own `REEF_DB`, a random `REEF_API_KEY` and a keep-alive httpx client (`trust_env=False`), and always terminates the server. It also reads VmHWM and VmRSS from `/proc/<pid>/status` and the DB size (file + `-wal` + `-shm`). It holds the shared `summarize` and `timed` helpers.
- `/home/user/experiments/reef/benchmarks/workloads.py`: the 15 workloads, run in a fixed order: ingest, ann, knn, ann_filter_cat, ann_filter_tenant, ann_filter_score, bm25, bm25_filter, hybrid (RRF), order_by, aggregate, point_writes, concurrency, backup, restart.
  - Query bodies are serialised before timing starts.
  - Vector workloads report recall@10, plus recall@100 with top_k=100 on a fifth of the queries.
  - order_by and aggregate results are checked against the corpus.
  - point_writes and the concurrency writer delete the documents they add.
- `/home/user/experiments/reef/benchmarks/run.py`: the CLI as specified, plus extra flags: `--counts name=n,...`, `--threads`, `--duration`, `--writer-batch`, `--batch`. Each run uses a fresh `mkdtemp` directory under `--workdir`, deleted unless `--keep`. The JSON has `host`, `config` and `results` blocks. `host` includes cpu, cores, RAM, Python/numpy/sqlite versions, platform, git commit, whether `reef/` is dirty, and REEF_* env (secrets masked).
- `/home/user/experiments/reef/benchmarks/report.py`: one Markdown table per workload, one column per result file. With exactly two files it adds a B/A ratio column.
- `/home/user/experiments/reef/benchmarks/README.md`
- `/home/user/experiments/reef/tests/test_benchmarks.py`: one smoke test.
  - Runs the whole harness at 300 docs x 16 dims, 3 queries, 0.5 s concurrency.
  - Asserts the JSON shape, knn recall@10 == 1.0, order_by/aggregate exact_fraction == 1.0, and that the run directory is cleaned up.
  - Also checks that the report renders and that generation is deterministic.
  - Takes 2.52 s.
- `/home/user/experiments/reef/benchmarks/results/baseline-10k-384.json` and `/home/user/experiments/reef/benchmarks/results/baseline-10k-384.md`

### Verification (commands run)
- `.venv/bin/ruff check benchmarks tests/test_benchmarks.py` → "All checks passed!"
- `.venv/bin/ruff format --check benchmarks tests/test_benchmarks.py` → "9 files already formatted"
- `ruff format --check .` → "55 files already formatted"; this run was before the other agent's oracle files appeared.
- `python -m pytest -q --ignore=tests/test_oracle.py --ignore=tests/oracle` → 192 passed, 12 subtests.
- Full `python -m pytest -q` → 304 passed, 4 xfailed, 12 subtests, 11.4 s. This count includes the other agent's oracle tests.
- **100k x 384 scale check** (in-process, without a server): generation took 0.8 s. Ground truth for 50 queries at top_k=100 with a mask took 0.7 s. Building and serialising 10 ingest batches took 1.7 s for 76 MB. Peak RSS was 374 MB. I did not run a full 100k end-to-end benchmark.

### Baseline
Command:
```
python -m benchmarks.run --docs 10000 --dims 384 --queries 30 --seed 0 --counts ann_filter_score=20,bm25_filter=15,hybrid=15,order_by=15,aggregate=15,point_writes=10,restart=10 --duration 10
```
It took 7m07s wall. Host: 4-core Intel Xeon @ 2.30GHz, 15.7 GB RAM, Python 3.12.3, SQLite 3.45.1, commit 8f3e401, `reef/` clean. Latencies are client-side.

| Workload | Queries | p50 (ms) | p95 (ms) | Cold (ms) | QPS | Recall@10 / @100 | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- |
| ann | 30 | 1225 | 1884 | 1498 | 0.74 | 1.0 / 1.0 | |
| knn | 30 | 1162 | 1249 | | 0.86 | 1.0 / 1.0 | |
| ann_filter_cat | 30 | 1129 | | | | 1.0 / 1.0 | selectivity 5.0% |
| ann_filter_tenant | 30 | 1033 | | | | 1.0 / 1.0 | selectivity 1.0% (~100 docs) |
| ann_filter_score | 20 | 1071 | | | | 1.0 / 1.0 | selectivity 49.5% |
| bm25 | 30 | 1911 | 2161 | | 0.52 | | |
| bm25_filter | 15 | 1775 | | | | | |
| hybrid (RRF) | 15 | 2337 | 2791 | | 0.43 | | |
| order_by | 15 | 1226 | | | | | exact_fraction 1.0 |
| aggregate | 15 | 1072 | | | | | exact_fraction 1.0 |

- **Ingest:** 1276 docs/s and 9.72 MB/s measured inside requests; 968 docs/s end-to-end. About 1.06 s per batch of 1000. The DB was 79.0 MB after ingest.
- **Server memory:** peak RSS (VmHWM) was 69 MB idle, 120 MB after ingest, about 300 MB during single queries and 940 MB under concurrency.
- **Point writes (p50):** upsert 3.9 ms, patch_rows 1039 ms, delete by id 1018 ms, patch_by_filter 1065 ms.
- **Concurrency** (4 ANN readers plus 1 writer doing 10-doc upserts for 10 s):
  - Readers: p50 8681 ms, total QPS 0.44, only 8 queries. Total reader throughput was lower than a single sequential client (0.86 QPS).
  - Writer: p50 47 ms, p99 190 ms, 178 batches.
  - The measured window was 18.0 s because the harness waits for in-flight reads to finish.
- **Backup** (`python -m reef.backup` while the server was running): 0.35 s, producing a 93.1 MB file.
- **Restart:** stop 0.16 s, `/healthz` ok 0.41 s after spawn, first (cold) query 1518 ms, then p50 1277 ms.

### Problems found in existing code (I did not change any of it)
1. **Patching or deleting one row by id costs as much as a full scan (about 1 s at 10k docs).** In `reef/store.py`, `Store.write` (around lines 315–318) sets `needs_rows` for any `patch_*` or `delete*` key. It then loads every document in the namespace (`{r["id"]: r for r in self.documents(db, name)}`) while holding the SQLite write lock. A single-row upsert takes 3.9 ms; `{"deletes":[id]}` or `{"patch_rows":[{"id":..,...}]}` takes about 1 s.
   - Repro: run `python -m benchmarks.run --docs 10000 --dims 384 --queries 3 --only point_writes` and compare `point_writes.upsert.p50_ms` with `point_writes.delete.p50_ms`.
   - This also blocks every other writer for that second.
2. **Concurrent readers lose throughput, and server memory grows with the number of concurrent queries.**
   - Throughput: with 4 reader threads plus a writer, each ANN query took about 8.7 s and total QPS fell to 0.44, against 0.86 for one sequential client. That fits GIL-bound exhaustive scans plus each write changing the snapshot, but I have not profiled it.
   - Memory: peak RSS reached 940 MB, against about 300 MB for one query.
   - Repro: the `concurrency` section of the baseline JSON.
3. **Not bugs:** ANN and kNN produce the same results (both are exhaustive), so recall is 1.0 by construction. The README says so.

### Left undone and caveats
- `ruff check .` across the whole repo currently fails with F401/F811 in `tests/test_oracle.py`. That file is untracked, part of another agent's concurrent work, and not mine.
- Concurrency reader stats rest on only 8 samples, so read its p95/p99 loosely. p99 for workloads with 10–30 queries is similarly rough.
- Cold latency is the first request of each workload; percentiles cover the remaining requests.
- `patch_by_filter` leaves a `touched` attribute on the tenants it patched.
- The default and legacy wire formats are not compared yet (HANDOFF lists this). Running with `REEF_LEGACY_I8=1` set in the parent environment would not reach the server, because the harness strips REEF_* variables. `Server(extra_env=...)` exists but is not exposed as a CLI flag yet.
- The 100k baseline was not run; the scale checks above cover generation and ground truth only.