# r3 gate log
step 0: started, builder/index_meta/plan/store diffs read
step 1: index.py needs of lane a applied (verify, status, backfill request_sets); vector-probe record and cache_size left open; tests to add to test_r3a_sparse_index.py
step 1b: tests/test_operability.py seed used version-1 (now upgradable 8) -> version 7; 3 tests added to test_r3a. Next: step 2 docs
step 2: compat cases (filters/trigrams.json, S87 in schema/gaps.json) and all docs written; COMPAT-ROUNDS gate row has placeholder GATE; README 'not done twice' script docs.py. Next step 3 runs
step 3: suite halves started, outputs in /tmp/claude-0/s/917863154995/scratchpad/g/{a,b}.out
half a: 2 failed 2029 passed (test_r7_bm25_stream interrupted_*[reef.attributes])
fixed test_r7_bm25_stream fixture (bool attribute 'flag', only booleans use attrs now)
half b: 2179 passed 2 skipped exit 0; test_r7_bm25_stream rerun 41 passed. Next: read_perf, runner, differentials, compat, refinement, models, shoal; outputs in /tmp/claude-0/s/917863154995/scratchpad/g
modes: exit 0
refinement: exit 0
compat: exit 0
runner: exit 0
diff: exit 0
models: exit 0
ALL DONE: perf 207, compat 121, models 52/52, refinement, runner 489, diff 58, modes 12, shoal typecheck 0; COMPAT-ROUNDS gate row filled
