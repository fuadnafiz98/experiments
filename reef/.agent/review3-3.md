# review3-3 (area 3)
Scratch: /tmp/claude-0/s/917863154995/scratchpad/rv/3 (empty.py fuzz of empty arrays, globfuzz.py against globset, slow.py)
## F1 confirmed, wrong answer: aggregation with a filter on an untyped attribute ignores its empty arrays
test_counts_see_empty_arrays_of_an_attribute_without_a_type. rows [{id:1,t:[]},{id:2}], Count with ["t","NotEq",null]: 0 instead of 1 (scan and row query give 1).
Place: source.py IndexedSource._aggregate_rows: `names = mentioned(part) & schema.keys()` drops untyped names.
## candidate: Glob "**/" alone matches everything in globset 0.4.22, in Reef only "" and texts ending in "/"
## candidate: IGlob class of 340 wide ranges takes 0.25 s to compile, not under the deadline
## F2 confirmed, slow: names of attributes with only empty arrays are unlimited and never removed
600 rows x 1000 new names each [] accepted (typed attributes stop at 1024). Then query limit 1: 0.8 s instead of 0.01; one-row write: 3.1 s under the write lock instead of 0.006; also after all those rows are deleted. Place store.py _untyped_arrays/_plan/_save_untyped_arrays, schema.py validate_row. (names.py)
## F3 confirmed, slow (also before 6aaa0bc): 20 IGlob patterns of 340 wide ranges: 6 s with REEF_QUERY_TIMEOUT_SECONDS=1. filters.py _class_variants (slow2.py)
## annfuzz.py clean on 35 seeds; misc.py encryption clean
## F3 also Regex: (?i)\pL{300}N takes 0.19 s each to compile (17 bytes); 256 cached = 788 MB RSS. Test: test_translating_patterns_stops_at_the_query_timeout. Place filters._regex/_glob_regex/_compile_filter: no deadline.check.
## F4 confirmed, minor: Glob "**/" test_a_pattern_of_only_a_directory_prefix_matches_everything
## notes: DELETE of a missing namespace no longer cancels a queued copy into it (raise before operations.forget); write-only key sees stored size of a document in billing.query of patch_rows (old behaviour)
empty.py (26 seeds with F1 worked around) and annfuzz.py (109 seeds) clean; DONE
