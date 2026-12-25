# r6-harness report (benchmarks/read_perf and the read-performance CI job)

Worktree branch reef-read-performance-review. Scratch: <scratch>/r6-harness.
Inputs read: docs/history/INDEPENDENT-REVIEW-5.md, docs/history/reports/r5/r5-verify.md (4c, 5), r5-perf.md (per-run table, gate, fdtest), reports/r5/gate_sim.py.
Note: another agent runs the test suite concurrently, so no latency conclusions are drawn from runs made here.

## H3 DeprecationWarning for "?1" bound with a sequence: FIXED
- Reproduced: `python -W error::DeprecationWarning -c "from benchmarks.read_perf.run import seed; seed(<tmp>/d.db)"` -> DeprecationWarning at run.py seed() ("Binding 1 ('?1') is a named parameter, but you supplied a sequence").
- Change: run.py seed() now uses `created=?,updated=?,last_write_at=?` with `("2026-01-01T00:00:00Z",) * 3`.
- After: same command passes under -W error::DeprecationWarning; all three columns are 2026-01-01T00:00:00Z in every namespace (same values as before). Full harness run under -W error is recorded under H1/H4 below.

## H4 ~44 ms per request for keep-alive Python clients on the --fd server: FIXED (one socket option)
- Reproduced with <scratch>/fdtest.py (seeded DB from run.seed, uvicorn reef.api:create_app, 12 sequential keep-alive httpx POST Count requests, ports 19611-19634):
  - `fd`   : [52.8, 48.0, 48.0, 48.0, 51.9, 47.8, 48.2, 47.9, 48.0, 48.4, 51.5, 48.0] ms
  - `port` : [7.1, 4.9, 4.4, 4.7, 4.5, 4.7, 4.5, 4.1, 6.9, 6.3, 6.9, 4.2] ms
  - `fd` + TCP_NODELAY set on the listening socket before passing it: [6.9, 5.5, 6.9, 5.5, 4.9, 4.8, 4.5, 4.3, 4.2, 6.5, 5.0, 4.6] ms; plain `fd` again right after: ~48-52 ms.
- Cause: uvicorn wraps --fd as `socket.fromfd(fd, socket.AF_UNIX, socket.SOCK_STREAM)` (uvicorn/config.py:569), and asyncio's `_set_nodelay` only sets TCP_NODELAY when the Python socket object says AF_INET/AF_INET6 and IPPROTO_TCP. So accepted connections keep Nagle on; a response written in two sends (headers, body) waits for the client's delayed ACK (~40 ms). k6 (Go) was not visibly affected per r5 (its p50 3-8 ms).
- Change: run.py sets `TCP_NODELAY` on the listening socket before bind/listen (Linux copies it to accepted sockets). The --fd mechanism (no port race) is kept.

## H1 regression gate: FIXED (redesigned), with a documented trade-off
Reproduced the old rule's behaviour without new timing: gate_sim.py includes the previous rule (both candidate p99 above both baseline p99) and, under the same resampling model, it fails identical code 52% of the time per job (the review measured 49% candidate-vs-candidate); analytically 1/6 per operation.

Changes:
- run.py: `--runs N` for any N >= 1 (argparse type `positive`); all runs still use one server (as before). Every k6 run writes run-N.json in the same format as before. A run is invalid if k6 exits 99 (thresholds) or the summary has dropped arrivals or mixed errors; it prints `invalid run N: <dropped> dropped arrivals, <errors> errors`, keeps the file, and is measured again once (RETRIES = 1). A second invalid run stops the invocation. Exit 3 when fewer than N valid runs were collected; other k6 exit codes or a missing summary still raise. Old run-*.json in --out are removed first so stale files are never compared. Output lines kept ("192 contract cases passed" in strict mode).
- compare.py: reads all run-*.json, lists invalid runs (no ValueError any more), statistic = median over valid runs of each run's p50/p95/p99, fails a check only when candidate > baseline * (1 + rel) AND candidate - baseline > floor. MARGINS at top: p50 (30%, 1 ms), p95 (60%, 2 ms), p99 (200%, 5 ms), with the reasoning in a comment. Prints a table; exit 0 pass, 1 regression or candidate with no valid run, 3 baseline with no valid run (latency not compared; MIN_RUNS = 1). Prints a note when a side has fewer than 5 valid runs (margins sized for 5). Old two-run directories still compare, so the PERF.md recipe keeps working.
- Invalid base decision: retried once inside run.py. If the base still lacks N valid runs (run.py exit 3), the CI job prints a ::warning:: and does not compare latency (the base is not the pull request's code); the candidate's own runs must still all be valid, or the job fails.
- gate_sim.py (new, seeded, no clock): embeds the 34 clean per-run rows of r5-perf.md (20 candidate runs / 10 invocations, 14 base runs / 8 invocations; the 4 collapsed base runs left out). Model: per simulated invocation a shared offset (measured invocation mean minus median, shrunk by one-way random-effects moments) plus, per run, a whole measured run's residual vector drawn with replacement (keeps correlation and tail skew). Conservative because residuals still contain their own invocation offset; a "runs only" variant drops offsets.

`python -m benchmarks.read_perf.gate_sim` (5 runs per side, 20000 trials, seed 1), 39 s:
```
identical code, candidate spread with invocation offsets: job fails 1.01%
identical code, candidate spread, runs only: job fails 0.47%
identical code, base spread with invocation offsets: job fails 22.41%
old two-run rule, identical code, candidate spread: job fails 52.18%
p99 x1.25 on one operation, caught: count 0%, ann 2%, bm25 0%, metadata 0%, mixed 0%
p99 x1.5 on one operation, caught: count 0%, ann 4%, bm25 1%, metadata 1%, mixed 1%
p99 x2.0 on one operation, caught: count 3%, ann 14%, bm25 7%, metadata 3%, mixed 9%
p99 x3.0 on one operation, caught: count 46%, ann 49%, bm25 49%, metadata 49%, mixed 50%
p50, p95 and p99 x1.25 on one operation, caught: count 32%, ann 35%, bm25 33%, metadata 34%, mixed 31%
p50, p95 and p99 x1.5 on one operation, caught: count 95%, ann 92%, bm25 94%, metadata 95%, mixed 95%
```
Trade-off (targets cannot both be met): within one revision a run's p99 varies up to 4.7x (ann 10.2-48.5 ms) and the median of 5 runs still swings ~2-3.5x at the 99.8th percentile, so any p99 margin that catches 1.25x or 1.5x fails identical code far above 2% (grid in scratch: p99 margin 50% -> 31% A/A failures, 80% -> 15-20%, 100% -> 6-10%). Picked the low-false-failure side: p99 only catches a tail that roughly triples; p50/p95 catch a uniform 1.5x slowdown 92-95% of the time and 1.25x about a third of the time. With the OLD base's spread (bimodal ann/bm25 p95 from queueing behind 35 ms counts) identical code would fail 22%: that spread belongs to 80231e2, which future pull requests no longer use as their base, but it is the main residual risk.
Margin search scripts: <scratch>/grid.py, grid2.py (also tried "candidate median must exceed every baseline run"; it did not reach 2% with useful detection either).

Checks of compare.py on r5 numbers (<scratch>/cmp, built from the r5 table): base(6 runs incl. the collapsed base-2/r1) vs cand -> "invalid run: .../run-3.json (154 dropped arrivals, 96 errors)", exit 0; reversed -> fails count/bm25/mixed (exit 1); cand r0 vs cand r1 -> exit 0; bm25 x1.5 at all percentiles -> FAIL bm25 p(50); metadata p99 +8% -> exit 0; 1 valid base run -> exit 3 "latency not compared"; 1 valid candidate run -> exit 1.
run.py retry logic checked with a fake k6 (<scratch>/fakek6, plans vvvvv / vivvvv / vivivv / iivvv / vx): 5 valid; 1 invalid then retried (6 files, 5 valid); second invalid stops (2 valid -> exit 3 path); k6 crash (exit 107) raises CalledProcessError.
Real run: `python -W error::DeprecationWarning -m benchmarks.read_perf.run --runs 2 --out <scratch>/real` -> "192 contract cases passed", run 0 valid, run 1 valid, 77 s, no warnings. (Latency not interpreted: another agent was running tests.)

## H5 more locked shapes: DONE (15 contract-only cases appended; the 192 existing entries untouched)
- How: run.py gains `contract_cases()` (15 requests, admin key, all 200) that are checked strictly before load together with the 192 load cases, but are NOT written to requests.json, so k6's rotation, workload and the 192-entry indexing in reads.js are unchanged. responses.json grows from 192 to 207 entries; `git diff` shows only additions after the last old entry.
- Seed: new `edit(store)` adds namespace catalog-edits (300 rows, own RNG seed 311, ids 0,7,14,.. deleted = 43 rows, every 9th from 1 patched to region east). k6 never reads it. With it seeded, the 192 old digests are unchanged (checked: regenerated list[:192] == old lock).
- Shapes: filtered Count (Eq, In), multi-query (Count + BM25, ANN + Count), BM25 offset 5 and offset 20, mixed-score BM25 ("species 21 habitat 2": scores 5.79 / 2.91; on catalog-edits 5.08 / 3.36 / 2.64), filtered BM25, `rank_by id asc` with offset 100, and on the edited namespace: Count (257 = 300 - 43), filtered Count (29), BM25, ANN, id order (ids 0 and 7 absent, patched regions visible), metadata. 15 distinct digests.
- Generated from the unmodified c3fd98b code (git archive c3fd98b reef/reef into scratch + this harness; <scratch>/regen.py rewrites responses.json with json.dumps(indent=1), which reproduces the existing file format byte for byte), not from the worktree, because another agent is editing reef/reef in the worktree.
- Confirmed strict (no load; <scratch>/contract.py stubs only the k6 loop): 80231e2 (git archive) -> "207 contract cases passed"; worktree code at the time of the check (includes the other agent's uncommitted reef/query.py and reef/source.py edits) -> "207 contract cases passed"; both under -W error::DeprecationWarning.
- Bodies inspected (<scratch>/peek.py): counts 354 / 684 / 1400, offsets return the next tie group, multi-query results ordered as requested.

## H2 CI job: FIXED
Workflow changes (read-performance job only): `shell: bash` default (GitHub then runs `bash --noprofile --norc -eo pipefail`), `READ_RUNS: "5"` job env, `# v4.2.2` / `# v5.6.0` comments on the unchanged SHA pins, pip cache keyed on reef/requirements-dev.txt; k6 URL and sha256 pin unchanged; timeout stays 12 min.
Step logic: (a) base is run in a subshell; exit 0 -> compare; exit 3 (invalid after one retry) -> ::warning::, candidate still runs strictly, latency not compared; any other non-zero exit (import error, missing attribute, k6 crash) or no base api.py -> ::warning:: and candidate-only. (b) base runs with `--lock report`: differing cases are printed one per line (`response differs from responses.json: case i: kind role path <locked> -> <base>`), plus a ::warning:: line; k6 on the base then checks the base against its own responses. The candidate keeps the strict lock (and snapshot's status assertion). (c) `--runs "$READ_RUNS"` on both sides, then compare.py.
Budget: 5 + 5 runs x 36 s = 6.0 min of k6, worst case 7.2 min with one retry per side, plus ~5-20 s seeding/contract per side; r5 measured ~16 s overhead per invocation on this VM. Install (pip with cache, k6) adds about 1-2 min; fits 12 min but not with much slack on a slow runner.

Validation:
- YAML: `/usr/bin/python3 -c "import yaml; yaml.safe_load(...)"` (PyYAML 6.0.3) parses; jobs verify/read-performance/indexed-smoke present; the step's script extracted from the parsed YAML passes `bash -n`.
- Local simulation as in r5-verify section 5: `git clone --no-checkout <worktree> .perf-base; git sparse-checkout set --cone reef/reef; git checkout 80231e2`, candidate = copy of the worktree's reef/ beside it, the step script extracted from the YAML run with `bash --noprofile --norc -eo pipefail` from reef/, RUNNER_TEMP in scratch, k6 v1.3.0, READ_RUNS=1 (runner: <scratch>/runci.sh):
  - normal (base 80231e2): base "207 contract cases passed", base run 0 INVALID on this busy host (244 dropped arrivals, 173 errors, HTTP 429 from admission - the collapse r5 saw), retried, run 1 valid; candidate 207 passed, run 0 valid; compare printed the invalid run, the table and exit 0. Job exit 0. (An earlier attempt the same way also had an invalid first base run with 182 dropped / 134 errors.)
  - old base 5afbee6 (has api.py, lacks Store.submit): base AttributeError traceback, "::warning::Base could not run the read benchmark (exit 1). Running the candidate checks only.", candidate 207 passed, run valid, job exit 0.
  - pull request that changes a locked response (candidate copy with the top_k/limit error text changed in reef/query.py and responses.json regenerated from it): base printed 36 "response differs from responses.json: case N: <kind> bad <path> ..." lines and "36 of 207 contract cases differ (reported only)", ran k6 valid, "::warning::Base responses differ ..."; candidate 207 passed; compare ran; job exit 0. Negative check: the same changed code with the old lock fails strictly with the list of differing cases (AssertionError).
  - fake k6 (<scratch>/runci-fake.sh): base invalid twice -> "invalid run: only 0 of 1 runs were valid", "::warning::Base runs stayed invalid after one retry. Latency is not compared.", candidate valid, job exit 0; candidate invalid twice -> job exit 3 (fails).

- Full-length step (READ_RUNS=5, same simulation): base run 0 invalid (171 dropped, 110 errors) and retried, base runs 1-5 valid; candidate runs 0-4 valid; compare exit 0; wall time 6m49s for the whole step (11 k6 runs) on this busy host. No latency conclusions drawn.

## H4 follow-up
- k6 with the TCP_NODELAY listener (short runs above): candidate p50 count 5.3-6.9 ms, ann 7.5-9.6, metadata 4.4-5.2, same scale as r5's candidate runs (5.7 / 8.3 / 5.0 medians); k6 is unaffected (not a latency claim; host was busy).

## Final state
- Files touched: reef/benchmarks/read_perf/run.py, compare.py, responses.json (15 entries appended), gate_sim.py (new); .github/workflows/reef.yml (read-performance job only). No tests, reef/reef, PERF.md or docs edited. ruff check / ruff format --check clean on benchmarks/read_perf.
- Last strict contract check against the worktree code (with the other agent's current edits): "207 contract cases passed".
- I removed a stray reef/srv.log that my H4 repro script had written into the worktree (uvicorn log for ports 19611/19633, created 18:22); nothing else of mine is in the repo.
- Doubts: (1) p99 is effectively a "tail tripled" check; (2) the 2% target holds for the candidate's spread, not for the old base's spread (22%); (3) PERF.md still documents `--runs 2` (works, but compare prints that margins were sized for 5) and does not mention --lock report or the new cases - PERF.md is outside my ownership; (4) TCP_NODELAY inheritance from the listening socket is Linux (and BSD) behaviour; CI is ubuntu.
