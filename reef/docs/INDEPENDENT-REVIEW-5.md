# Independent review of `reef-read-performance`

Reviewed: candidate `c3fd98b` (one commit) on top of base `80231e2` (`reef-self-hosted`).
Method: a planning reviewer read the code diff and directed three implementation agents, never more than two at a
time: verification, differential equivalence, then latency alone on a quiet machine. Their full reports, with every
command, are in [`reports/r5/`](reports/r5/); the scripts they used are beside them. Nothing in the audited commit
was changed; this file and `reports/r5/` are the only additions on the review branch.

## Recommendation

**Merge the code change. Do not make the `read-performance` CI job a required check as written.**

No client-visible defect was found in either fast path. The latency gate fails unchanged code about one time in six
per workload and should be fixed or left advisory.

## What was confirmed

| Claim | Result |
|---|---|
| 998 tests, 12 subtests, 121 SDK fixtures, model, retry and TypeScript checks, Lean 7,203 / 2,187 / 1,248 | Reproduced exactly with `scripts/verify.sh`, nothing skipped |
| No assertion weakened in edited tests | Confirmed: `tests/test_index.py` gained a parametrized heap case only |
| Count and BM25 responses equal the base | About 5,600 queries (fixed cases plus two seeded random runs) across candidate, base and `REEF_INDEX=0`: zero mismatches, including billing fields, tie order by typed ID, both sides of the posting budget, branches and copies, and counts during concurrent writes |
| Fast paths are used only where intended | Confirmed by instrumentation: filtered, field, mixed-aggregate, multi-query, encrypted, pinned and legacy v1 counts, and composite or filtered BM25, keep the old paths |
| Count p99 about 67% lower | Reproduced and larger here: median p99 78.6 ms to 13.6 ms |
| Mixed p99 about 56% lower | Reproduced: 56.3 ms to 17.6 ms |
| BM25 p99 about 31% lower | Partly: median -24%, but pairings range from -59% to +42%; p50 and p95 improve consistently |
| 192 locked cases | True, but only 62 distinct response digests |

Latency figures are medians over 14 clean base runs and 20 candidate runs on a 4-vCPU VM (Python 3.12.3,
SQLite 3.45.1, k6 v1.3.0). At 50,000 documents unfiltered Count went from about 146 ms to 12 ms; BM25 gains apply
only to queries inside the posting budget, and a term present in every document is unchanged at about 210 ms.

## Findings

None blocks merging the code.

1. **The CI latency gate is unreliable (blocks making it required).** It fails an operation when both candidate
   p99 values exceed the slower baseline p99, with no margin. For identical code that happens with probability 1/6
   per operation. Measured: base against base failed 32% of pairings, candidate against candidate 49%, and this
   clearly faster candidate failed 10 of 60 CI-style pairings, 9 of them on metadata. A 25% p99 regression is caught
   about half the time. p50 and p95 are never checked. Each p99 is the second or third slowest of about 162 samples.
2. **Behaviour change: an unfiltered Count can now outlive the query deadline.** The count is one SQL statement that
   the cooperative deadline cannot interrupt. With a 20 ms deadline on 40,000 documents the candidate returns 200
   where the base returns 503. This follows from the speedup and is bounded (about 12 ms at 50,000 documents), but
   it is undocumented.
3. **ANN p50 rose by about 0.7 ms (+9%), repeatably** (higher in 7 of 8 back-to-back pairs, permutation p = 0.006).
   ANN code is unchanged; the cause was not established. ANN tails improved.
4. **Test gaps.** Mutating the candidate showed the suite does not catch a count that ignores the namespace (every
   test namespace is alone in its database) or the removal of the encrypted-namespace exclusion.
   `tests/test_count_read.py` has no BM25 test; the heap path is covered only by the two new `test_index.py` cases.
5. **`PERF.md` numbers cannot be traced.** No run output was committed. Its stated stack (CPython 3.12.14,
   SQLite 3.53.1) was not the one measured here, and "neither ANN nor metadata showed a reliable tail improvement"
   did not hold on this host.
6. **CI job details.** The fallback only checks that the base has `api.py`, so an older base fails the job instead
   of falling back. The candidate's `responses.json` is also enforced against the base server, so a pull request
   that intentionally changes a locked response always fails at the base step. `run.py` binds `?1` with a sequence,
   which is an error on Python 3.14.
7. **Base runs collapsed 4 times in 18** (p99 about 2 s, 52 to 146 HTTP 429 responses from admission, dropped
   arrivals); candidate runs never did. Cause not established. A periodic git snapshot job was running on the same
   machine and may have contributed, although its log shows no activity at two of the stalls. Those runs are
   excluded from the medians above, which favours the base.
8. **Pre-existing, not from this change.** An invalid query such as `top_k: -1` scans the namespace twice before
   returning 400. Starting uvicorn with `--fd`, as the harness does, adds about 44 ms per request for keep-alive
   Python clients; the shipped Dockerfile uses `--port` and is not affected.

## Limits of this review

- Equivalence ran through the in-process test client, not a real HTTP server; admission was not exercised there.
- One machine, Intel only; no other NumPy or SQLite versions; the CI job was never run on GitHub.
- The base branch's own review priorities (upgrade, backup and restore, full disk, Docker, ANN recall above the
  exact threshold) were not re-examined here.
- The planning reviewer read the code diff and the agents' reports; it did not re-run their measurements.

## Suggested follow-ups

- Gate on a margin and more samples (for example median of five runs, fail above 1.25x), or keep the job advisory.
- Add a two-namespace count test and an encrypted-namespace count test; add a BM25 page test with ties.
- Note the Count deadline behaviour in the README, or check the deadline before running the statement.
- Commit the benchmark outputs that `PERF.md` quotes, or mark its tables as illustrative.

## Fixes made after the review

The commit after this report addresses the findings on this branch. Reports: `.agent` notes were folded into
[`reports/r6/`](reports/r6/).

| Finding | Outcome |
|---|---|
| 1 CI gate | Replaced: five runs per revision, median of each run's p50, p95 and p99, failing only above a relative margin and an absolute floor. Simulated false-failure rate for identical code about 1% per job (22% if the base is as erratic as the old base runs were). It reliably catches an operation that is 1.5x slower across its percentiles (92-95%); a shift in p99 alone is caught only near 3x, because p99 of 162 samples varies up to 4.7x between identical runs. |
| 2 Count and the deadline | Mostly not a defect: a statement that ends after the deadline already returned 503. Fixed the real gap (the statement still ran when the deadline had already passed) and documented that one SQL statement is not interrupted. |
| 3 ANN median | Not reproduced in-process (median difference +0.05 ms over 12 alternating runs, identical call counts). The HTTP-level shift is not from ANN code; its cause is unproven. Nothing changed. |
| 4 Test gaps | Closed: every mutation named in the review now fails a test. The encrypted-namespace guard is unreachable over HTTP, so its test calls the query function directly. |
| 5 PERF.md | Rewritten from committed outputs in `benchmarks/read_perf/results/`. |
| 6 CI job | Base failures fall back to candidate-only checks; base response differences are listed, not fatal; Python 3.14 deprecation fixed. |
| 7 Base collapses | Not investigated further. Invalid runs are now reported, retried once, and never crash the comparison. |
| 8 Invalid query scans first | Fixed for unfiltered queries with a bad limit (invalid requests that scanned: 83 of 113 before, 22 after; error bodies byte-identical on 226 responses). Other validation orderings were left alone to keep the same error winning. The 44 ms harness artefact was a missing TCP_NODELAY on the inherited socket; fixed in the harness. |

Checks on the fixed tree: `scripts/verify.sh` exit 0 (1,007 tests, 12 subtests, Lean 7,203 / 2,187 / 1,248,
121/121 fixtures, model, retry and TypeScript checks) and all 207 locked responses pass.
