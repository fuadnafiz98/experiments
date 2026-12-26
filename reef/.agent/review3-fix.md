# review3 fix log
step 1: all 11 findings' tests run: 33 failed as reported (3.3 Regex passed on this machine). Design decided:
 1.1 posted_in -> index_meta, _insert_sets uses it; 1.2 _maintain deletes dropped fields from attrs; 1.3+3.1 _aggregate_rows declines untyped;
 1.4 candidate_safe untyped; 1.5 planner pattern budget; 2.1/2.2 _Unknown; 2.3 grams.Counts budget+memo on the source; 3.2 limit 1024 in store._plan;
 3.3 deadline.check + _class_variants merged; 3.4 (**/)+ matches all
step 2: code edits for all findings applied; next run review tests, then restructure tests, docs
step 3: measured (scratchpad/rv/fix/m.py, n.py); test 2.1 example {100000000} wrong (RE2 refuses 9 digits), use {1000000000}; found besides: Or of 250 wide int ranges count 4.2 s vs scan 0.19 -> Still open. Now regrouping tests into test_schema_change_during_upgrade, test_empty_arrays_without_type, test_pattern_planning
step 4: tests regrouped, oracle, docs, cases done; next targeted tests then full checks (outputs scratchpad/rv/fix/*.out)
step 5: targeted 659 passed; full suite halves started -> /tmp/claude-0/s/917863154995/scratchpad/rv/fix/{a,b}.out
step 6: suite a 2469 passed 1 skipped exit 0, b 1806 passed 1 skipped exit 0; other checks running -> /tmp/claude-0/s/917863154995/scratchpad/rv/fix/c_*.out
step 7: compat, runner 489, diff 58, modes 12 ok; refinement failed on an empty namespace (budget 0 -> None instead of empty): fixed in attributes._Planner.beginning (cap >= 0); add test; read_perf needs k6 on PATH. Rerun: refinement, perf, pattern tests + diff
step 8: refinement, perf 207, models 52/52 exit 0; final rerun of pattern tests, runner, diff after the one-line fix
