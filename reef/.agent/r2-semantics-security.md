# Review-2 semantics and security items (agent: semantics-security)

Test file: tests/test_review2_semantics.py

## 1. Float literal with an int/uint operand is silently rounded to an integer, giving wrong arithmetic
- Found: reproduced by reading and test: `literal()` in `compile_expression` passed floats to `_convert`, which rounds half away from zero for int/uint (`["Mul","i",0.5]` left values unchanged, `["Div","i",0.4]` gave "division by zero").
- Changed: reef/reef/aggregate_expr.py `compile_expression.literal`: a non-integral float literal (also inf/nan) with an int/uint operand raises ValueError "A fractional literal requires a float operand; Cast the int operand to float". Integral floats (2.0) still work.
- Tests: test_fractional_literal_with_integer_operand_is_rejected (6 cases, both operand orders), test_integral_float_literal_and_cast_still_work.
- Doubts: none; chose rejection over promotion (promotion would change result kinds of Sum/Distinct/group keys).

## 2. Sum over int/uint is not range-checked and returns integers outside 64 bits
- Found: confirmed; `_aggregates` only checked float finiteness.
- Changed: reef/reef/aggregate_expr.py `_RANGES` renamed to public `INTEGER_RANGES`; reef/reef/query.py `_aggregate_spec` now carries the expression kind as a 4th tuple element, new helper `_fits`, and the Sum branch of `_aggregates` raises "Sum exceeds the 64-bit {kind} range" (HTTP 400). Covers grouped sums too.
- Tests: test_integer_sum_is_range_checked (int max, int min, uint max; single row fits, three rows overflow, grouped form).
- Doubts: none.

## 3. Signed Attribute inside Max is rejected unless Max also contains a non-negative numeric literal
- Found: confirmed: ranking.py `_score` only guarded Max children when a non-negative literal was present, contrary to reference 5.2.
- Changed: reef/reef/ranking.py `_score`: every child of Max is guarded (`clamp = op == "Max"`), and the Max result is clamped at 0 (`max(0, *values)`) so scores stay non-negative as the reference states ("Scores are non-negative"); rows whose Max is <= 0 are then dropped like any zero score. A Max whose children are already non-negative is unchanged.
- Existing test changed: tests/test_query_validation.py::test_signed_attribute_ranking_requires_protection no longer expects `["Max", [-1, value]]` to be rejected (it is now valid by the reference); all other assertions kept.
- Tests: test_max_protects_signed_attribute_without_a_literal.
- Doubts: the clamp at 0 is my decision (the reviewer flagged it as needing one); hosted behaviour for an all-negative Max is unknown. COMPATIBILITY.md line ~35 contradiction not edited (file not owned).

## 4. A multi-query with 9 to 16 kNN subqueries is permanently rejected with 400
- Found: confirmed: `slots()` returned up to 32 and `QueryGate.admit` raises ValueError (400) above LIMIT=16.
- Changed (minimal edit outside owned files, recorded): reef/reef/admission.py `slots()` now returns `min(LIMIT, ...)` for multi-queries (docstring added). `QueryGate.admit` (the Lean-checked function) is unchanged and keeps its ValueError as an internal invariant. A 17-subquery body is now admitted and then rejected by the existing count check ("queries must contain one to sixteen subqueries"). README.md "Query and write contracts" sentence "A request over budget gets HTTP 400" replaced with the capped behaviour.
- Existing test changed: tests/test_admission.py::test_v2_legacy_and_async_recall_share_query_admission line 82 asserted 400 for 9 kNN subqueries; now asserts success (the only change in that test).
- Tests: test_multi_query_with_nine_to_sixteen_knn_subqueries_is_admitted (9 and 16 -> 200, 17 -> 400 with the count message).
- Refinement check: `python -m scripts.check_refinement` -> "Lean and SQLite agree on 7203 traces / Lean and the Python query gate agree on 2187 traces / Lean and the Python aggregate evaluator agree on 1248 cases".
- Doubts: COMPATIBILITY.md line 108 ("Combined requests over budget return 400") is now stale; not edited (not owned).
