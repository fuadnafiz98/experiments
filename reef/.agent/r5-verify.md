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

