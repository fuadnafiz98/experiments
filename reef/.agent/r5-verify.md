# r5-verify: independent verification of c3fd98b (reef-read-performance) vs 80231e2

Scratch: /tmp/claude-0/s/917863154995/scratchpad/r5-verify
Both checkouts treated read-only. requirements-dev.txt identical between BASE and CANDIDATE (diff empty) -> nothing installed.

## Item 5 (partial): CI pins and k6

- `git ls-remote https://github.com/actions/checkout refs/tags/v4.2.2` -> 11bd71901bbe5b1630ceea73d27597364c9af683 (matches the pin used in read-performance and in verify job).
- `git ls-remote https://github.com/actions/setup-python refs/tags/v5.6.0` -> a26af69be951a213d495a4c3e4e4022e16d87065 (matches). The new job's `uses:` lines omit the `# vX.Y.Z` comments the other jobs carry (cosmetic) and setup-python has no pip cache (cosmetic/time only).
- k6: downloaded k6-v1.3.0-linux-amd64.tar.gz to scratch/k6dl; `sha256sum` = 84d26fc1f7bc03e02f2e016b3b1b20c032e05dfe461fca82de4e3a6ebe72ddbd -> `sha256sum -c` OK. Also matches Grafana's published k6-v1.3.0-checksums.txt line for linux-amd64.tar.gz. Archive contains only `k6-v1.3.0-linux-amd64/k6`, so the CI `tar --strip-components=1 k6-v1.3.0-linux-amd64/k6` member path is correct.
- Extracted binary left at /home/user/tools/k6/k6 (`k6 version` -> k6 v1.3.0 (commit/5870e99ae8, go1.25.1, linux/amd64); binary sha256 ff13de59574619d759fe9643aca215fe52f7d17324f52a87c2c02d4d6444b3b2).

## Item 1: full verify.sh on CANDIDATE (c3fd98b)

Command (from /home/user/wt/perf/reef, venv active, `reef.__file__` = /home/user/wt/perf/reef/reef/__init__.py, ruff 0.17.7, Python 3.12.3, Node /opt/node22/bin/node, Lean 4.8.0 on PATH, OPENBLAS_NUM_THREADS=1):
`export REEF_TEST_SEEDS="$(seq -s, 0 31)" REEF_TEST_STEPS=512 REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000; scripts/verify.sh /home/user/tools/blowfish/x`
Log: /tmp/claude-0/s/917863154995/scratchpad/r5-verify/verify-cand.log. Exit 0, wall 3m06s.
- ruff check: "All checks passed!"; ruff format --check: "142 files already formatted".
- pytest: **998 passed, 12 subtests passed in 146.75s** (matches claim). No skips/xfails reported.
- check_refinement: "Lean and SQLite agree on 7203 traces", "Lean and the Python query gate agree on 2187 traces", "Lean and the Python aggregate evaluator agree on 1248 cases" (matches 7,203 / 2,187 / 1,248). The `gzip -cd proofs/contract-v1.jsonl.gz | cmp -` step produced no output (identical) under set -e.
- scripts.compat: "models: 7/7 passed", "sdk-retry: 4/4 passed", "121/121 passed" (121 SDK fixtures, matches).
- scripts.compat_node ran (node/npm present, not skipped): "models: 7/7 passed", "PASS TypeScript write, ANN, BM25, metadata, async start/poll, and transparent polling", "PASS TypeScript retries a 429 after the advertised retry-after-ms".
- `grep -i skip` over the whole log: no matches. Nothing skipped.

## Item 2: BASE lint/tests and the edited BASE test

From /home/user/experiments/reef (reef.__file__ = /home/user/experiments/reef/reef/__init__.py), default seeds, OPENBLAS_NUM_THREADS=1:
- `ruff check .` -> All checks passed!  `ruff format --check .` -> 137 files already formatted.
- `python -m pytest -q -p no:cacheprovider` -> **965 passed, 12 subtests passed in 82.26s** (log scratch/base-pytest.log).
- For comparison, CANDIDATE with default seeds: `python -m pytest -q -p no:cacheprovider` -> 969 passed, 12 subtests passed (= 965 + 2 new test_count_read tests + 2 new `heap` parametrizations). The 998 in item 1 comes from REEF_TEST_SEEDS=0..31 (test_simulation.py parametrizes per seed: 32 vs 3 seeds = +29).
- CANDIDATE `python -m pytest -q tests/test_index.py` -> 38 passed.
- The test_index.py edit (git diff 80231e2 c3fd98b -- reef/tests/test_index.py):
  ```
  -def test_common_bm25_terms_stream_exact_pages_across_batches(tmp_path, monkeypatch, id_kind):
  +@pytest.mark.parametrize("budget", [5, 5000], ids=["stream", "heap"])
  +def test_common_bm25_terms_exact_pages(tmp_path, monkeypatch, id_kind, budget):
  -    monkeypatch.setattr(index.settings, "posting_budget", 5)
  +    monkeypatch.setattr(index.settings, "posting_budget", budget)
  -        pytest.fail("common BM25 queries should stream postings without querying all payloads")
  +        pytest.fail("common BM25 queries should avoid scanning all payloads")
  ```
  Verdict: no assertion removed or weakened. The original budget=5 case still runs (as `[stream-*]`) with identical assertions (`actual == expected` vs ListSource, `source.examined == len(rows)+offset`, and the no-full-scan guard). Only the pytest.fail message text changed. The edit adds a budget=5000 case that exercises the new heap path (`bm25_page`). Mutants D/F (below) confirm the `[heap-*]` cases fail when the heap ordering or page size is wrong.

## Item 3: new tests (tests/test_count_read.py) against BASE code

Setup: scratch/t3/tests/{conftest.py (BASE copy; identical to CANDIDATE's), test_count_read.py}; run from BASE reef/: `python -m pytest -q -p no:cacheprovider --rootdir $S/t3 $S/t3/tests/test_count_read.py`
- Result on BASE: 1 failed, 1 passed, 1 error. `test_count_uses_stored_bytes_without_document_decode` fails ONLY at the implementation guard `pytest.fail("A plain Count should not read document bodies")` (BASE reads bodies via Store.scan); the teardown error is "This portal is not running" fallout from that exception inside the TestClient. `test_count_preserves_access_validation_and_multi_query_accounting` passes on BASE.
- With the `monkeypatch.setattr(Store, "scan", ...)` line removed (scratch/t3/tests/test_count_read_noguard.py): **2 passed on BASE**. So the value assertions (counts, billing, exhaustive_search_count, validation 400s) are equivalence checks that hold on both; only the no-scan guard distinguishes the revisions.

Mutation probes (copies of CANDIDATE under scratch/mut/<name>, mutate with scratch/mut/mutate.py; ran tests/test_count_read.py alone, then with tests/test_index.py; surviving mutants also run against the full default suite):
| mutant | change | test_count_read.py | +test_index.py | full suite |
|---|---|---|---|---|
| B_bytes | count_all size += 1 | FAIL (1) | 2 fail | - |
| G_billing0 | count_all size = 0 | FAIL (1) | 2 fail | - |
| C_count | count_all returns examined+1 | FAIL (1) | 1 fail | - |
| A_noname | count_all SQL without `WHERE name=?` (counts all namespaces) | pass | pass (40) | **969 passed - survives** |
| E_nocipher | drop `source.codec.cipher is None` guard (shortcut on encrypted ns) | pass | pass (40) | **969 passed - survives** |
| D_tie | bm25_page tie order on ID reversed | pass | 4 fail ([heap-uint],[heap-string], 2 others) | - |
| F_needed | bm25_page keeps needed-1 entries | pass | 4 fail (same) | - |
Judgement: the new tests catch a wrong count and wrong billable bytes on the single-namespace unencrypted path, but every test namespace is alone in its DB, so a count that ignored the namespace filter would pass the whole suite (A), and nothing tests the encrypted exclusion (E; removing it would bill ciphertext length - see below). test_count_read.py has no BM25 at all; BM25 page order is caught by the edited test_index.py heap cases. These are test-coverage gaps, not defects in the shipped code: the shipped count_all uses `WHERE name=?` and keeps the cipher guard.

Equivalence probe (scratch/eq/count_equiv.py; run with PYTHONPATH=<checkout>/reef from each checkout): 6 namespaces (two plain multi-namespace incl. deletes+patch+non-ASCII, encrypted with REEF_KEYS_FILE, emptied, vector, missing) x 17 bodies (plain/multiple Count, Count on field, eventual consistency, base64 encoding, filters, include_attributes, limit, top_k, bad distance_metric, Sum, invalid specs, rank_by+aggregate_by, single-element multi-query) + metadata = 108 responses. After masking timings and `last_included_write_at` (wall clock): **0 differences BASE vs CANDIDATE**. Instrumented run (scratch/eq/shortcut_hits.py) shows the shortcut was actually taken 4x on each of a, b, empty, vec and never on enc. Example encrypted count still bills logical bytes: `{"aggregations":{"n":9},"billing":{"billable_logical_bytes_queried":351,...}}` identical on both.

## Item 4: response-contract harness (benchmarks/read_perf)

Runs performed (k6 = /home/user/tools/k6/k6 v1.3.0, OPENBLAS_NUM_THREADS=1 GOMAXPROCS=2), log scratch/perfdoc/perf.log:
- PERF.md reproduction recipe literally (base tree from `git archive 80231e2 reef` run inside reef/ -> scratch/perfdoc/base, candidate harness copied in): `(cd $W/base && python -m benchmarks.read_perf.run --runs 2 --out $W/reference)` -> "192 contract cases passed", exit 0, 1m27.7s. Candidate `python -m benchmarks.read_perf.run --runs 2 --out $W/proposed` -> "192 contract cases passed", exit 0, 1m25.7s. `python -m benchmarks.read_perf.compare reference proposed` -> exit 0:
  ```
  count: baseline 93.15–106.10 ms, gap 12.95, candidate [12.89, 13.16]
  ann: baseline 71.82–74.91 ms, gap 3.09, candidate [10.71, 15.66]
  bm25: baseline 51.91–61.40 ms, gap 9.49, candidate [29.64, 40.10]
  metadata: baseline 14.78–17.75 ms, gap 2.97, candidate [7.22, 10.13]
  mixed: baseline 74.69–75.31 ms, gap 0.62, candidate [12.03, 15.46]
  ```
  All runs: errors 0, dropped 0. Note on this host ANN and metadata p99 also fell ~5x/2x although their code did not change (PERF.md says they did not improve) - consistent with tail latency of every request being dominated by queueing behind ~35 ms GIL-holding counts in the base mix. So per-operation p99s in this harness are not isolated per-operation measurements; ANN/metadata "improvements" or "regressions" mostly reflect other operations.
- Contract-only driver (no k6): scratch/contract/contract_only.py, run from a checkout dir. CANDIDATE: 3 repeated passes over all 192 cases on one server -> 0 mismatches each. Body dumps in scratch/contract/dump/.

(a) 192 cases: yes. `cases()` = 12 namespaces (catalog-00..11) x 4 kinds (count, ann, bm25, metadata) x 4 roles (admin, reader, anonymous, bad) = 192; responses.json is a list of 192 `[status, content-type, retry-after, sha256]`. But only 62 distinct digests: 48 distinct 200 bodies (12 ns x 4 kinds), ONE 401 body shared by all 48 anonymous cases, ONE 400 body shared by all 36 bad query cases (every bad query is the same `top_k: -1` rejection), 12 distinct 404 bodies (missing-<ns> metadata). admin == reader for all 48 pairs, so the reader role adds no body coverage (it only checks the read key is accepted). Path coverage (in-process instrumentation, scratch/contract/paths_hit.py): the 24 count 200 cases hit `IndexedSource.count_all` (new shortcut) and the 24 bm25 200 cases hit `bm25_page` (new heap path), so the new code IS exercised. Not covered: filtered/field/grouped counts, multi-query, encrypted namespaces, deleted rows, offsets/pagination, BM25 beyond top_k 5 (all 5 BM25 results for "habitat 0" tie at 2.857041313549333 and are ordered by id only), euclidean metric, eventual consistency. Each namespace has exactly 1,400 rows and no deletes.
  Side observation (pre-existing, not from this change): every `bad` query (`top_k: -1`) is rejected only after `IndexedSource.all()` (full document scan, called twice by `return self.all(), self.all()` in source.select) because `_single` calls `source.select` before `_parse_limit`. 72 full-scan calls for 36 invalid requests in the instrumentation run. Invalid requests therefore cost a full scan.

(b) Masking: Python `re.sub(r'("(?:server_total_ms|query_execution_ms)":)[0-9.eE+-]+', r"\g<1>0", text)`; k6 uses the same regex with replacement `'$10'` (JS treats `$10` as group 1 + "0" when there is only one group, so it matches Python). Only the numeric values of those two keys are zeroed; everything else (billing, $dist floats, ids, order, cache_hit_ratio, cache_temperature, approx sizes, last_included_write_at, index status, error messages) is in the digest (confirmed from dumps). A body difference can hide only (i) inside the numeric value of those two timing fields, or (ii) in headers other than Content-Type and Retry-After (not compared at all - e.g. losing a WWW-Authenticate or any x-reef-* header would not be detected). The regex does not check for a preceding backslash, so the same key text inside a JSON string value would also be masked, but no seeded value contains it. I consider (b) sound for bodies; the header gap is minor.

(c) compare.py rule: fail iff `min(candidate p99 x2) > max(baseline p99 x2)` for any of 5 groups; no margin. Concrete consequences (scratch/gate_sim.py, lognormal p99 with per-run log-sigma 0.194 estimated from the 10 run pairs in PERF.md):
  - False failure with NO change: for exchangeable runs P(both candidate > both baseline) = 1/C(4,2) = **1/6 per group**; up to 1-(5/6)^5 = 0.60 if the 5 groups were independent (they are correlated, so between ~17% and ~60% per PR). The gate will flag unchanged code regularly.
  - Missed regressions: detection probability at sigma 0.194: x1.1 -> 0.30, x1.25 -> 0.51, x1.5 -> 0.80, x2.0 -> 0.98. A 25% p99 regression passes about half the time; any p50/p95 regression is never checked.
  - p99 over ~162 samples is the ~2nd-3rd largest sample, so one GC pause or scheduler hiccup decides it. Base runs strictly before candidate on the same runner, so drift is not randomised.
  - Docstring "faster reference plus its measured spread" == slower baseline; consistent with code.
  - pair() rejects runs with dropped arrivals or mixed errors (mixed counts every request, so all errors are covered).

(d) Stability: seeds fixed (random.Random(173) for data, 77 for query vectors); namespaces' created/updated/last_write_at overwritten to 2026-01-01; port ephemeral; temp DB. Responses contain no wall-clock values after that (dumps show fixed timestamps, cache_temperature "cold", cache_hit_ratio 0.0 stable across 3 repeats). Lock re-checked under: NumPy SIMD forced down to AVX2 (`NPY_DISABLE_CPU_FEATURES="AVX512F AVX512CD AVX512_SKX AVX512_CLX AVX512_CNL AVX512_ICL AVX512_SPR"`) and to SSE4 (also AVX2 FMA3 F16C AVX disabled), OPENBLAS_NUM_THREADS=4, OPENBLAS_CORETYPE=Haswell, TZ=Pacific/Kiritimati -> 0 mismatches in every case. dense_distances uses einsum/row norms, not BLAS matmul. Host is Intel Xeon with AVX-512; I could not test on an AMD CPU or different NumPy/SQLite versions, so residual risk remains (PERF.md itself warns). Lock also matches BASE 80231e2 and older commits c259954, 4c1f26d, 16b0e2a, c406b51 (0 mismatches each).
  Minor: run.py `UPDATE namespaces SET created=?1,...` passes a tuple to `?1` -> `DeprecationWarning: Binding 1 ('?1') is a named parameter, but you supplied a sequence ...` on every run; it becomes sqlite3.ProgrammingError on Python 3.14 (CI pins 3.12, so not failing today).

## Item 5: CI job read-performance (rest)

- Sparse checkout simulated (scratch/ci-sim: clone, `git sparse-checkout set --cone reef/reef`, checkout 80231e2): tree contains root files, reef/* top-level files and reef/reef (33 entries), no reef/benchmarks. `[[ -f reef/reef/api.py ]]` true. After `mkdir -p reef/benchmarks; cp -R read_perf`, `import reef` from .perf-base/reef resolves to the base package; contract_only -> 0 mismatches; `python -m benchmarks.read_perf.run --runs 1` -> "192 contract cases passed", 51.8 s. `benchmarks` works as a namespace package (no __init__.py needed). Dependencies for both revisions come from the CANDIDATE's requirements-dev.txt (base is measured with candidate's pins).
- Order of the two checkouts is correct (main checkout first; a later clean checkout would have deleted .perf-base). `../.perf-base` resolves correctly from working-directory reef. persist-credentials false on both; top-level permissions contents: read.
- Fallback branch only tests for base `reef/reef/api.py`. If the base has api.py but lacks what run.py needs, the job FAILS instead of falling back. Reproduced: base 5afbee6 (first commit with api.py) -> `AttributeError: 'Store' object has no attribute 'submit'`. Practical impact low (only very old bases). Other hard requirements on base: Store.transaction(write=True), namespaces.created/updated/last_write_at columns, /healthz `x-reef-startup: done`, REEF_READ_KEY support.
- Design consequence (by reading run.py; not a crash): the CANDIDATE's responses.json is asserted against the BASE server too. Any PR that intentionally changes a locked response (billing, error text, metadata shape, score) will fail at the base contract check with an AssertionError and can never go green until the lock and base agree; the error points at the base run, which is confusing.
- 12-minute timeout: measured here 87.7 s + 85.7 s for the two --runs 2 invocations (k6 is fixed at 2 x 36 s each, so ~2.9 min of k6 is irreducible) plus compare; pip install without cache (numpy, cryptography, mecab-ko-dic, etc.) is the unknown. Probably fits on a 4-vCPU runner; margin is thinner on 2-vCPU runners. Not run on GitHub, so unverified.
- k6 thresholds (`errors_mixed rate==0`, `dropped_iterations count==0`) make run.py exit non-zero via `completed.check_returncode()` after writing run-N.json; verified `dropped` is present (0) in summaries.

## Item 6: PERF.md claims vs files

Searched the CANDIDATE tree (excluding .git) and /home/user for every table number (55.00, 24.36, 69.34, 75.61, 19.85, 25.15, 36.68, 23.96, 34.63, 23.82, 22.24, 67.48, 43.19, 39.24, 31.96, 39.54, 41.61, 39.65, 22.17, 47.06, 12.33, 30.15, ...): none appears in any committed artifact or run output (`find / -name run-0.json` etc. found nothing outside my scratch; the few hits are coincidental numbers in unrelated benchmarks/results/*.json and other repos). **No table number in PERF.md traces to a committed file**: results table, trace table and all trial numbers (count-only BM25 43.19/39.24, dictionaries 41.42/31.96, SQL frequency pass 39.54/41.61, batches 39.65/22.17, tuple cursors 7.23/6.85, 47.06/50.90, 12.33/13.43) are unbacked by artifacts; run-*.json / trace.jsonl were not committed.
Internally consistent (checked arithmetic): count 67% (1-25.15/75.61=66.7%), BM25 31% (1-23.82/34.63=31.2%), mix 56% (1-24.36/55.00=55.7%); gap column = |run1-run2| for every row; "slower final beat faster reference" holds for count/BM25/mix; ANN (+10.01 < 14.41) and metadata (+2.54 < 3.17) first-run rises within spread; medians rose; trace rows sum (59.83+0.08+7.57=67.48, 14.22+0.25+5.07=19.54, 30.84+0.26+3.08=34.18, 2.15+2.13=4.28); compare.py would pass on the PERF.md numbers.
Traced to code: 192 cases and their roles; 12 x 1,400 docs, 64-dim vectors; 24 arrivals/s, 36 s, 16 VUs; replay every fourth cycle; ~162 samples per operation (my runs: 162-163); masking of only server_total_ms/query_execution_ms; gate rule; count shortcut excludes filtered/field/encrypted/multi-query (confirmed by instrumentation in item 3); heap order (-score, id).
Could not trace / contradicted on this host: "CPython 3.12.14, SQLite 3.53.1" (this venv: Python 3.12.3, SQLite 3.45.1; FastAPI 0.141.1, Uvicorn 0.52.1, k6 1.3.0 do match); "initial 64 arrivals/s pilot saturated"; all prediction narrative. My own runs reproduce the direction (count/BM25/mix large improvements, zero mismatches, zero drops) but with different magnitudes (base count p99 93-106 ms vs PERF 69-76; candidate ANN p99 10.7/15.7 vs base 71.8/74.9, contradicting "Neither ANN nor metadata showed a reliable tail improvement" on this host - see item 4 for the queueing explanation).

## State

Both checkouts unchanged: `git status --short` empty in /home/user/wt/perf (HEAD c3fd98b) and /home/user/experiments (HEAD 80231e2) after all runs. k6 left at /home/user/tools/k6/k6.
