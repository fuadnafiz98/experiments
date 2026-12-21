export const meta = {
  name: 'reef-read-performance-review',
  description: 'Independent review of reef-read-performance (c3fd98b) against reef-self-hosted (80231e2): verification, equivalence, then latency',
  phases: [
    { title: 'Verify and equivalence', detail: 'two Opus agents: full checks, and count/BM25 differential', model: 'opus' },
    { title: 'Latency', detail: 'one Opus agent alone on the machine: k6 base vs candidate', model: 'opus' },
  ],
}
const COMMON = `
You are an independent reviewer of the Reef project (a self-hosted turbopuffer-compatible search engine; Python 3.12, FastAPI, SQLite).
Two checkouts exist, both READ-ONLY for you (do not edit, commit, stash, checkout or otherwise change git state or tracked files in either):
- BASE      /home/user/experiments/reef   at commit 80231e2 (branch reef-self-hosted)
- CANDIDATE /home/user/wt/perf/reef       at commit c3fd98b (branch reef-read-performance; exactly one commit on top of BASE)
See the change with: git -C /home/user/experiments diff 80231e2 c3fd98b -- reef/reef reef/tests .github
Python: use the venv /home/user/experiments/reef/.venv (activate it; run python -m ... from inside the checkout's reef/ directory so that checkout's code is imported; check with python -c "import reef;print(reef.__file__)"). If CANDIDATE's requirements-dev.txt differs from BASE's, say so and install the difference into the venv.
Lean 4.8.0: export PATH=/home/user/tools/lean-4.8.0-linux/bin:$PATH. Pinned Blowfish checkout for the SDK suite: /home/user/tools/blowfish/x. Set OPENBLAS_NUM_THREADS=1.
Write every script and scratch database under your own scratch directory (given below), never inside a checkout.
DURABILITY: append to your report file after EVERY item you finish (what you ran, the exact command, the result, numbers), so that nothing is lost if you are cut off. Do not wait until the end.
HONESTY: report only what you ran and saw. For each defect give: the exact failing command or minimal reproducing script path, expected vs actual, and whether it is client-visible. If something could not be run, say so and why. Do not fix anything.
Never write secrets, email addresses or personal names into files.
Your final answer: a short summary (under 60 lines) of results and defects; the full detail lives in the report file.
`
phase('Verify and equivalence')
const [verify, equiv] = await parallel([
  () => agent(COMMON + `
Scratch: /tmp/claude-0/s/917863154995/scratchpad/r5-verify   Report: /home/user/experiments/reef/.agent/r5-verify.md
YOUR TASK: reproduce the verification claims and review the non-algorithm parts of the change.
You are the ONLY agent allowed to run scripts/verify.sh and python -m scripts.compat (they bind fixed ports 18787-18789, 18897-18898). Run them one at a time.
1. On CANDIDATE, run the full suite exactly as the handoff says:
   export REEF_TEST_SEEDS="$(seq -s, 0 31)" REEF_TEST_STEPS=512 REEF_WIRE_SEED=82 REEF_WIRE_STEPS=3000; scripts/verify.sh /home/user/tools/blowfish/x
   Claimed: 998 tests, 12 subtests, 121 SDK fixtures, model/retry/TypeScript checks, Lean agreeing on 7,203 / 2,187 / 1,248 cases. Record the real numbers and anything skipped (read the script's output for skips; Node is at /opt/node22/bin). If verify.sh fails early, run its steps individually and report each.
2. On BASE, run ruff check, ruff format --check, and python -m pytest -q (default seeds). Record counts. Then in CANDIDATE run the BASE test-suite files that the commit edited (tests/test_index.py) and show the diff of that edit: was any assertion weakened or removed? Quote it.
3. Run CANDIDATE's new tests (tests/test_count_read.py) against BASE code (copy the test file into your scratch and run it with BASE on the import path): do they pass on BASE too (meaning they test equivalence, fine) or fail (say how)? Judge whether these tests would catch a wrong count, wrong billable bytes, or a wrong BM25 order.
4. Review the response-contract harness in CANDIDATE: benchmarks/read_perf/run.py, reads.js, compare.py, trace.py, responses.json. Answer with evidence: (a) are there really 192 locked cases and what do they cover; (b) what exactly is masked before digesting, and could a real body difference hide behind the mask; (c) does compare.py's pass rule ("fail only if BOTH candidate p99 values exceed the SLOWER baseline p99") let a real regression through or fail on noise - reason about it concretely; (d) does anything in the harness depend on wall-clock, random seeds, or machine-specific values that would make responses.json unstable.
5. Review the new CI job read-performance in .github/workflows/reef.yml of CANDIDATE: pinned action SHAs, the k6 sha256 pin (download https://github.com/grafana/k6/releases/download/v1.3.0/k6-v1.3.0-linux-amd64.tar.gz into scratch and check the sha256 matches 84d26fc1f7bc03e02f2e016b3b1b20c032e05dfe461fca82de4e3a6ebe72ddbd; then leave the extracted k6 binary at /home/user/tools/k6/k6 for a later agent), the sparse checkout of the base, the fallback branch, the 12-minute timeout, and whether copying the candidate's harness into the base can fail when base lacks modules the harness imports.
6. Check PERF.md's claims against the files: every number in its tables should trace to something; list claims you could not trace.
`, {label: 'verify', phase: 'Verify and equivalence', model: 'opus', effort: 'medium'}),
  () => agent(COMMON + `
Scratch: /tmp/claude-0/s/917863154995/scratchpad/r5-equiv   Report: /home/user/experiments/reef/.agent/r5-equiv.md
Do NOT run scripts/verify.sh or scripts.compat (another agent owns their fixed ports). Use in-process FastAPI TestClient or servers on ports you pick above 19500.
YOUR TASK: try to break the two new fast paths in CANDIDATE by differential testing against (i) BASE code on the same data and (ii) CANDIDATE with the index disabled (REEF_INDEX=0, the exhaustive path). Compare FULL HTTP responses (status, body) and the performance/billing fields, masking only server_total_ms and query_execution_ms. Build one driver script that takes a checkout path and writes JSON results, run it under both, and diff. Read the diff of the change first, and read reef/reef/query.py, source.py, ranking.py and text_index.py in CANDIDATE to understand dispatch.

A. Standalone unfiltered Count fast path (query.py: body core keys == {"aggregate_by"}, IndexedSource, indexed, no cipher, every aggregate has no field getter -> source.count_all()).
   Cases to cover, each compared to BASE and to REEF_INDEX=0: empty namespace; namespace that does not exist; namespace created via schema endpoint only; after deletes, patches, overwrites; after copy_from_namespace and branch (shared payloads); Unicode and large payloads; multiple Count aggregates under different labels; Count mixed with Sum/CountDistinct/Count of a field (must NOT take the fast path - confirm results still right); aggregate_by with filters, group_by, limit/top_k, rank_by, include_attributes, exclude_attributes, consistency, vector_encoding, queries (multi-query) - which of these are in COMMON_FIELDS and therefore still take the fast path, and does the fast path skip any validation that BASE performs (invalid aggregate spec, invalid extra fields, wrong types -> must still be 400 with the same message)? encrypted namespace; pinned namespace; sharded layout; REEF_INDEX=0; the legacy v1 route; read-only and scoped keys; the query deadline (REEF_QUERY_TIMEOUT_SECONDS tiny) and admission. Check the billing/performance fields exactly (billable_logical_bytes_queried, rows examined / exhaustive counts, whatever the response exposes): the fast path sets examined and size from sum(length(body)) - is that the same number BASE reports from its scan for every case above (think: shared payloads, encoded vs logical size, null handling)? Also check a count taken while a concurrent write commits (snapshot consistency: count and bytes from one statement).
B. Simple unfiltered BM25 page (text_index._select_keys -> ranking.bm25_page with heapq.nsmallest over (-score, key)).
   Compare complete rows, $dist/scores, order and accounting between BASE, CANDIDATE and REEF_INDEX=0 for: integer IDs, string IDs, UUID IDs; many exact score ties (identical documents) so the tie order by typed ID matters - include ids like 2 vs 10 as ints and "2" vs "10" as strings, and UUID ordering; multiple terms, repeated terms, stopwords-only query, empty match, query with no indexed term; last_as_prefix and any other BM25 options the API accepts; negative or zero-weight scores if constructible (the heap drops score == 0 - does BASE's rank() also drop them? what about a negative score?); limit 1, limit = number of matches, limit > matches, deep offset, offset beyond matches; both sides of the posting budget (find the budget setting in text_index.py/config.py and force both paths); composite ranks (Sum/Product/Max of BM25, BM25 plus attribute) and filtered BM25 must not use bm25_page - confirm dispatch and equal results; documents updated/deleted after indexing; non-ASCII and CJK text.
   The commit also changed stats.documents values from Counter to plain dict and _bm25 to words.get(term). Grep CANDIDATE for every reader of BM25Field.documents / words[...] (ranking.py, text_index.py, highlight.py, recall.py, anything else) and find any path that still indexes a missing term on a dict (KeyError -> 500) or relies on Counter methods (.total(), arithmetic). Exercise each such path through HTTP.
C. Randomized differential: a seeded generator that builds namespaces (mixed id types per namespace kept consistent, 200-3000 docs, heavy duplicate text for ties), interleaves writes/deletes/patches, and fires at least 3,000 queries drawn from count and BM25 shapes above; compare CANDIDATE vs BASE vs CANDIDATE-REEF_INDEX=0. Report mismatches with the minimal reproducing request and data. Keep the seed and script in scratch and name them in the report.
Classify each mismatch: real defect in CANDIDATE, pre-existing in BASE too, or an intended documented difference.
`, {label: 'equivalence', phase: 'Verify and equivalence', model: 'opus', effort: 'medium'}),
])
phase('Latency')
const perf = await agent(COMMON + `
Scratch: /tmp/claude-0/s/917863154995/scratchpad/r5-perf   Report: /home/user/experiments/reef/.agent/r5-perf.md
You are now the only agent running, so the machine is quiet. Do not start anything else CPU-heavy alongside a measurement.
YOUR TASK: independently reproduce the latency comparison in CANDIDATE's PERF.md.
1. k6 v1.3.0 should be at /home/user/tools/k6/k6 (if missing: download https://github.com/grafana/k6/releases/download/v1.3.0/k6-v1.3.0-linux-amd64.tar.gz, verify sha256 84d26fc1f7bc03e02f2e016b3b1b20c032e05dfe461fca82de4e3a6ebe72ddbd, extract there). Put it on PATH.
2. Read PERF.md "Reproduction" and benchmarks/read_perf/*. Follow it: export BASE into your scratch (git -C /home/user/experiments archive 80231e2 reef | tar -x -C <scratch>/base), copy CANDIDATE's benchmarks/read_perf into it, and run each revision SEQUENTIALLY with python -m benchmarks.read_perf.run. Do not change responses.json. If a response digest mismatches, stop that run, fetch the actual response and say exactly which field differs.
3. Run at least 5 runs per revision, alternating base/candidate (B C B C ...) to spread machine drift. For every run and each workload (count, BM25, ANN, metadata, mixed) record p50, p95, p99, error count, dropped arrivals, response mismatches and sample count. Then run CANDIDATE's compare.py on the first two runs of each, as CI would.
4. Report: a table per workload with min/median/max of p50, p95, p99 across runs for each revision; whether the claimed improvements (count p99 about -67%, BM25 about -31%, mixed about -56%) reproduce; whether ANN and metadata show a repeatable regression (the handoff admits their medians rose slightly - quantify, and say whether it exceeds run-to-run spread); how often the two-run CI rule would have flipped if you take every pair of runs from your samples (count pass/fail over all pairs).
5. One scale check beyond the fixed workload, if the harness allows a parameter or with a small script of your own: a single namespace of 50,000 documents with one text field; time unfiltered Count and a simple BM25 query (limit 10) on BASE and CANDIDATE, 30 requests each after warm-up; report p50/p95. This shows whether the gains hold at a size closer to real use.
6. Record hardware (nproc, CPU model, memory), Python, numpy, SQLite and k6 versions.
Context from the earlier agents (may help; do not re-do their work):
VERIFY: ${''}` + (verify ? String(verify).slice(0, 2500) : 'no result') + `
EQUIVALENCE: ` + (equiv ? String(equiv).slice(0, 2500) : 'no result'),
  {label: 'latency', phase: 'Latency', model: 'opus', effort: 'medium'})
return {verify, equiv, perf}
