# Round 2, lane a: settings and filter syntax

Reading finished. Order: A1, A2, A3.

## A1 The same encryption sent again: DONE

- Reproduced: 7 tests of tests/test_r2a_encryption.py fail with the old check.
- Cause: `_changes_layout` in store.py answered True for every `encryption` field.
- Fix: Layout.encryption (layout.py) is the setting of a stored layout; `_changes_layout` compares with it and then checks the key with Codec. Missing or wrong key: 503 as for any write. Different setting: 400 with the old message.
- Tests run: r2a_encryption, r1a_layout_and_schema, layout, body_format, export, reference_parity, contract: pass.

## A2 Glob syntax: in progress

- Reference: the filtering page points to the globset syntax page, latest release 0.4.22. It allows nested {...} (100 levels) and the 12 POSIX classes, ASCII only.

- Glob parser rewritten in filters.py (_glob_class, _glob_regex); 300,000 random patterns agree with globset 0.4.22 (scratch program). Tests: tests/test_r2a_glob.py. Left: filter nesting (F13).

- F13: And, Or and Not nest 64 levels (MAX_FILTER_NESTING in filters.py; the JSON limit in api.py follows from it). tests/test_r2a_filter_depth.py.
- A2 DONE.

## A3 Leftovers: in progress

- (i) QuerySchema (schema.py) carries the names of untyped_arrays from Store.info to query.py. tests/test_r2a_untyped_attribute.py. Next: run r1a tests, then (ii).

- (ii) simpler form kept: declare_embedding_targets removed; two redundant checks in schema.py _embedding_config removed so that the message for a wrong dims stays. r1b, models, schema, provider tests and D59 pass. Left: Lean check of Schema, wider tests, report.
- Lean Schema, refine_schema and refine_filter_writes pass. 915 wider tests pass; 9 failures in test_plan_record.py and test_predicate.py come from lane b's work in progress (they pass on HEAD plus only the lane a files).
- A3 DONE.

## Needs

- Lane c, compatibility cases that now answer as documented: F13, F63 (filters/gaps.json), F65, A168 (service/gaps.json; it also shows K12). W117 stays: a different encryption on an existing namespace is refused.
- Lane c, documents: API-MAP rows F13 (now 64 levels for And, Or and Not; the page names no limit), F63, F65, W117 (the sentence about sending the same object), A168, K12 and the summary lines on glob forms and encryption; COMPATIBILITY.md rows `glob` and `Glob`, `NotGlob`; README section on encrypted payloads may say that the same setting can be sent with every write.
- Lane b: a literal prefix of a glob ends at `*`, `?`, `[`, `{` and an escape; braces nest now.
