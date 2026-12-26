# Round 2, lane b: attribute indexes

Design (all items): the `ordered` table also gets strings, UUIDs and distinct array elements. A string above
REEF_ATTRIBUTE_POSTING_MAX_BYTES is stored cut just beyond the limit, which decides every comparison with an operand
within the limit; longer operands scan. String/UUID ids are not stored: ranges read docs.key. Float (and datetime)
equality uses the entries that exist. Glob: Span of the literal prefix; IGlob: one Span per case variant (filters._case_variants).
Index format 8, formats 4 and 6 are upgraded in the background; 6 stays in use meanwhile.
Switches: text-ranges, float-equality, array-ranges, glob-prefix.

Steps:
- read code, wrote design; scratch: bench.py (before.json/after.json) in the lane's scratch folder
- code written for B1-B4 (ordered, predicate, attributes, plan, counts, source, index_meta, index, builder); bench before/after done
  (all 7 filters 375-1100 ms -> 0.1-36 ms); upgrade of a format 6 file works. Left: tests/test_r2b_*.py, existing tests, Lean, final timing of writes
- tests/differential.py CHANGES_PLAN got the four switches; harness 26 families x 1500 requests seed 7: pass (8.5 min)
- tests/test_r2b_attribute_indexes.py: 34 pass. Existing tests changed: test_r9_ordered (2), test_predicate (1 number), test_plan_record (3 scans use "*red*", BM25+prefix glob now bm25-filtered), differential.py CHANGES_PLAN.
- left: broad run of touched tests, switches mode of harness, Lean (OrderedWalk: cut text, prefix range, eq/in, arrays) + refine script + READMEs, write timing
- verify() and void sets support format 6; test_text_rebuild ok. modes harness log in scratch modes.log
- Lean OrderedWalk (among, cut_compares, prefix_range) + refine script + README done, 0 different; checking other models, then modes.log failure, write timing
- ReadPaths model: Glob is .wider, check_refinement ok; modes switches (400) ok

## Final state (all items)
### B1 string and UUID ranges: DONE
### B2 float equality: DONE
### B3 Any* comparisons on arrays: DONE
### B4 Glob and IGlob prefixes: DONE
Tests: r2b + r2a_glob + no_comments 85 passed; r9_ordered, predicate, plan_record, switches, text_rebuild, index,
release_database pass. test_switches_documented fails until the README has the four switches.
test_differential_modes[format2-default] with REEF_DIFF_SEED=11 fails on the committed code too (74 > 100); default seed passes.
Models: OrderedWalk 66 theorems, refine_ordered_walk 0 different, ReadPaths 33 theorems, check_refinement ok.
Timing (100,000 documents, nothing else of this lane running): writes 12.5/13.8 s before, 19.4/19.3 s after; file 103.3 -> 137.8 MB.

## Needs
- README.md (lane c): switches array-ranges, float-equality, glob-prefix, text-ranges with the texts and paths of plan.SWITCHES;
  index format 8 (formats 4 and 6 are upgraded in the background, 6 stays in use);
  REEF_ATTRIBUTE_POSTING_MAX_BYTES also limits range operands and glob prefixes.
- API-MAP rows Q218, F67, F101, F104, F105, Q219, F72; Q35 stays partial (ANN with a rare Glob).
- VERIFICATION.md: theorem count of OrderedWalk; COMPAT-ROUNDS.md state table.
- Lane a: keep filters._case_variants; new glob syntax characters must also go in ordered._GLOB_SYNTAX.
