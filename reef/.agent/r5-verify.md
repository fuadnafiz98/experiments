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

