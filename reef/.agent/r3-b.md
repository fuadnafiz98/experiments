# Round 3, lane b: string indexes and write cost

Scratch: r3/b in the scratchpad (wb.py: write benchmark; before/ = 3d1851a, r2/ = 96bc13b, made with git archive).

## Notice to the other lanes
Lane b bumps index_meta.FORMAT to 9 (upgrades in place from 4, 6, 8). If you need tables filled for existing
databases, record a field_sets row in state "building" when the index is still in an older format (see index.install);
do not bump the format a second time.

## B1 write cost
- Reproduced: before round 2 13.0-15.0 s, 103.3 MB; round 2 20.2-22.4 s, 137.8 MB (wb.py, 100,000 documents).
- Cause (profile): 2/3 is SQLite inserting; 13 index entries per document in two B-trees each instead of 8, because
  strings, UUIDs, integers and array elements are in both `attrs` and `ordered`.
- Tried: dropping from attrs what ordered has -> 13.6/13.8 s, 103.5 MB. PRAGMA cache_size=64 MB for writes: -8 % (store.py, a Need).
- Design: attrs keeps only what ordered lacks (scalar bools, string/uuid ids); equality, group counts and value reads of the
  others use ordered. Format 9; format 8 is read as 9 (ordered is complete), its surplus attrs rows are deleted in steps;
  4 and 6 go through 8.

## B2/B3 design
- grams.py: tables grams(field,gram,key) and gram_texts(field,key,text); trigrams of the casefolded text; only attributes with
  regex, glob or fuzzy: true (documented opt-in). FieldSet kind "grams" for schema changes and existing databases.
- Conditions: literal runs from the RE2 pattern (own conservative parser; Glob via filters._glob_regex(...).pattern);
  Fuzzy: one of distance+1 pieces (filters._pieces), each >= 3 characters by the documented minimum.
- Code of B1 written (attributes, ordered, counts, predicate, source, index, builder, index_meta). 21 existing tests assert the old storage shape; adjusting them one by one.
- B1 result: 13.1/13.8 s and 96.3 MB against 14.4/15.1 s and 103.3 MB before round 2 (same minutes). Tests of index, predicate, write_path,
  plan_record, counts, r9, r2b, bulk adjusted (storage shape) and pass. Left: own tests test_r3b_postings.py, other suites, refine_worker_builder (FILTER entries).
- tests/test_r3b_postings.py written; test_differential fault, refine_worker_builder adapted; running them
- B2/B3: reef/grams.py written, wiring into index_meta, builder, index, attributes, predicate, plan in progress (edit10)
- grams parser fuzzed against RE2, IGlob and Fuzzy (scratch fuzz.py): sound; case folding checked for every character
- B2/B3 wired: SET kind grams, switches pattern-grams and fuzzy-grams, builder.request_grams at install for older formats. Existing suites pass
  (index, predicate, plan_record, switches, text_rebuild). check_refinement and refine_ordered_walk ok. Left: tests/test_r3b_grams.py, harness entries
  in tests/differential.py, refine_worker_builder run, timings, Lean ReadPaths theorem for pieces/choices, READMEs, final log.
- tests/test_r3b_grams.py passes (25). Bug found and fixed there: the unbuilt mark of trigrams must not be in the signature, or older indexes become invalid.
  Left: timings, suites again, Lean ReadPaths, READMEs of proofs, final log.
- Timings (100k docs): write 13.4/13.4 s, 96.5 MB; before round 2 15.4/14.6 s, 103.3 MB; round 2 24.8/24.3 s, 137.9 MB.
  With `name` opted in 18.2/20.2 s, 123.3 MB. Queries: scratch qb.py.
- Existing tests whose pattern now has a usable trigram: test_bm25_filtered (`*sand` -> `*nd`), test_cancellation (`*absent*` -> `*zz*`), because they are
  about reads of every document. A 30,000-document database written by the round-2 release was opened and got its trigrams within about 2 s.
- check_refinement, refine_ordered_walk, refine_worker_builder, OrderedWalk, ReadPaths ok on the final code.

## B1 DONE  ## B2 DONE  ## B3 DONE
Needs (other lanes): README switch rows `fuzzy-grams` and `pattern-grams`; README index format 9 (4, 6 and 8 upgraded in place) and the trigram index;
API-MAP rows F68, F72, F77, F88, F108, S61, S65, S68, Q222, Q223 and the state table of COMPAT-ROUNDS; `PRAGMA cache_size=-65536` for write connections in store.py (about 8% faster).
