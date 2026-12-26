# Round 1 gate

Started.
m7_schema: the fixture is a recording of the HOSTED service; there GET schema leaves sparse_knn out (metadata has it). A2 is a planned item, so kept; not hidden; reported as open decision. Expect compat 120/121. scripts.compat stops after a failed first part, so models part needs a scratch wrapper.
Decisions: B2 simplification (Needs 2 of lane b) not applied (untried, optional). D125 stays partial (estimate) with an exact gap step added to its case; other 14 rows done. COMPATIBILITY: 5 rows to verified (236/28/2), embed stays partial.
Step 2 documents: started
Step 2 documents: DONE (map 1329/209/49/143, COMPATIBILITY 236/0/28/2, manifest emptied, D125 case partial). Next: step 3 checks
ruff check/format, shoal typecheck run; halves started
14:57:26 pytest half 2 exit 0: 1839 passed, 1 skipped in 465.57s (0:07:45)
14:58:16 pytest half 1 exit 0: 1684 passed, 12 subtests passed in 526.06s (0:08:46)
15:01:30 compat exit 1: subprocess.CalledProcessError: Command '['/home/user/experiments/reef/.venv/bin/python', '-m', 'compat.cli', 'check', '--base-url', 'http://127.0.0.1:18787', '--api-key', 'Es9jAK7mQIHTKr0lIiz-wqckzbgj
15:01:42 compat_rest exit 1: exit codes of the parts: [0, 1, 0]
15:02:23 read_perf exit 0: run 0: valid
15:02:38 runner exit 0: 287 cases, 0 not as recorded, 0 pending
15:03:17 refinement exit 0: Lean checked the theorems of ArrivalOrder.lean
15:07:51 differential exit 0: 58 passed in 273.29s (0:04:33)
15:19:53 models exit 0: 52 of 52 passed in 997 s
15:19:53 rest finished
