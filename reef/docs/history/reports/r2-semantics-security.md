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

## 5. No work budget or deadline on queries (HIGH)
- Found: reproduced: a filter `["missing","In",[20,000 ints]]` costs ~2.5 ms per row (5,000 rows ~ 12 s) with no bound; nothing checked time anywhere.
- Changed:
  - New module reef/reef/deadline.py: `query_deadline()` context manager (contextvar; nested deadlines never extend an outer one), `check()`, `checked(items, interval)`, `guard(function, interval)`, `configured_timeout()` reading `REEF_QUERY_TIMEOUT_SECONDS` (default 30, 0 disables, malformed/negative/nan/inf -> ValueError), exception `QueryTimeout`. Checks read the clock every `CHECK_INTERVAL` (16) rows/calls; outside a deadline the cost is one contextvar lookup.
  - Entry points: reef/reef/query.py `query()` and reef/reef/models.py `search()` now wrap `_query` / `_search` in `query_deadline()`.
  - Loops: reef/reef/filters.py `compile_filter` now returns a deadline-guarded predicate (recursive part renamed `_compile_filter`), so every filter scan (query._single, source.py, index planners, filter-as-score) is covered without touching unowned files; Glob/IGlob/Regex/Fuzzy predicates call `deadline.check()` per evaluation (one value can take tens of ms). reef/reef/ranking.py: BM25 corpus/row loops and late-interaction loop iterate `checked(...)`. reef/reef/query.py: `_aggregates` and `_group_aggregates` row loops. reef/reef/highlight.py: per-row loop checks every row.
  - Minimal edits in reef/reef/api.py (not owned, recorded): import, `@app.exception_handler(QueryTimeout)` -> HTTP 503 `{"status":"error","error":"Query exceeded the REEF_QUERY_TIMEOUT_SECONDS limit; ..."}`, and one line in `create_app` calling `configured_timeout()` so a malformed value fails at startup.
  - README.md: one line in "Storage and access" documenting the setting.
- Tests: test_query_deadline_stops_a_slow_filter_scan (0.05 s timeout, a 12 s scan stops in < 2 s), test_query_deadline_covers_aggregates_and_slow_patterns, test_disabled_deadline_and_outside_queries_do_not_raise (0 disables; nested deadline cannot extend), test_malformed_query_timeout_fails_at_startup, test_query_timeout_returns_503 (HTTP, REEF_INDEX=0).
- Doubts: work still continues inside a single numpy call or a single SQLite statement until it returns (not interruptible cooperatively); writes do not run under a deadline (write-side filter budget is a separate finding); the partitioned dense path (readers.partitioned, not owned) calls query() per shard, so each shard gets its own deadline; the deadline starts when search()/query() is entered (after admission), not at request arrival. The thread keeps running after client disconnect only until the deadline.

## 6. One read query can trigger an unbounded number of outbound embedding-provider requests
- Found: confirmed by reading and test: `_resolve` called `embed()` (one provider HTTP request per distinct text) while walking rank_by/compute_attributes, before `query()` validated anything; an invalid query still made every call.
- Changed (reef/reef/models.py):
  - `_resolve` no longer calls a model: it validates the Embed shape, text and (for external models) model/dims/dtype via `validate_model_shape`, and replaces the Embed with a frozen `EmbedRequest(model, dims, dtype, text)` placeholder collected in an ordered dict.
  - `_search`: if there are requests, it first runs `query()` over an empty `ListSource` with placeholder vectors (`[1.0] * dims`) so the whole query is validated with no rows and no model call; then `_embed_requests` embeds all texts with ONE `embed()` call per (model, dims, dtype) group (the existing batching/concurrency of `_remote_embeddings` applies) and `_with_vectors`/`_substitute` put the vectors in.
  - Named cap `MAX_PROVIDER_EMBEDDINGS_PER_QUERY = 16` distinct texts for external models (local hash model uncapped, it makes no outbound call); over the cap -> 400 before any call.
  - The rerank model is validated up front too (`_check_rerank_model`, shared by `_rerank_options` and `_scores`), so an unknown rerank model no longer costs embedding calls.
  - README.md: one sentence in the embeddings section.
- Tests: test_invalid_query_makes_no_provider_call (5 invalid bodies incl. multi-query, compute_attributes, unknown rerank model -> zero provider calls), test_provider_embeddings_are_capped_and_batched (16 texts -> one provider request with 16 inputs; 17 -> 400 and no call; repeated text deduplicated).
- Doubts: the empty-source validation pass skips checks that need data (e.g. Sum type errors on actual values), which is acceptable since those cannot be known before execution. The cap of 16 matches the 16-subquery limit; compute_attributes with many Embeds beyond 16 now fail (previously allowed up to 256 sequential provider calls).

## 7. A write-only grant can read document contents through write conditions, filter writes and return_affected_ids
- Found: confirmed by reading: `Grant.authorize` maps POST /v{1,2}/namespaces/{ns} to `write` only and nothing checked the body. The reference (section 1) lists roles admin/write/read/list but defines no write-only semantics; README treats read and write as separate permissions (copy sources need read). Decision: the safe rule -- fields that evaluate filters over stored rows or report which rows matched need `read` as well.
- Changed: reef/reef/access.py: constant `READ_DEPENDENT_WRITE_FIELDS` (built from writes.CONDITIONS + writes.FILTER_FIELDS + "return_affected_ids"), new `Grant.check_reads_in_write(body)` raising Forbidden("read permission required for <field>") (HTTP 403) when a non-read grant uses any of them with a non-null/non-false value; called at the start of `Grant.check_sources`, which api.payload already calls for V1, V2 and V2/async write routes, so no api.py change was needed. README.md: one sentence in the scoped-access paragraph.
- Tests: test_write_only_grant_cannot_inspect_documents_through_writes[v2, v1] (six inspecting bodies 403 for write-only, 200 for read+write; plain upsert with return_affected_ids false still allowed).
- Doubts: POST /schema with {} still returns the schema (attribute names/types, not contents) to a write-only grant; plain patch_rows/deletes still report `rows_affected`, which reveals whether given ids exist (an existence oracle, not content). Left as is.

## 8. Admin key strength is not checked: a one-character REEF_API_KEY is accepted
- Found: confirmed by reading: `access.load` only checks nonempty printable ASCII.
- Changed: reef/reef/access.py: `MIN_ADMIN_KEY_LENGTH = 16` and `admin_key_from_env()` which returns REEF_API_KEY and raises RuntimeError (message names the variable, never the key) when it is shorter than 16 characters unless `REEF_ALLOW_WEAK_KEY=1`. reef/reef/api.py `create_app` (minimal edit, recorded): `key = key or access.admin_key_from_env()` instead of `os.environ.get("REEF_API_KEY")`. Keys passed explicitly as `create_app(path, key)` (all tests) are not checked, so no test changed. Benchmarks/compat scripts already use `secrets.token_urlsafe(24)` (32 chars). README.md: one line in "Storage and access".
- Tests: test_short_admin_key_from_environment_is_refused (1 char refused; override works; 16 chars accepted; explicit short key accepted).
- Doubts: REEF_READ_KEY and access-file keys are not length-checked (tests use short ones such as "viewer"); no failed-auth rate limiting.

## 9. Local reranking_tokens counts the query once, not once per candidate, and is non-zero with no candidates
- Found: confirmed: lexical `_scores` started `count = terms.total()`; the byte-estimate fallback added the query estimate once. Reference 5.6: "counts the query once per candidate plus the candidate text".
- Changed: reef/reef/models.py `_scores`: lexical `count = len(passages) * terms.total() + passage tokens`; fallback `len(passages) * _estimated_tokens(text) + sum(...)`. Zero candidates now report 0 on every path. Provider-reported usage is unchanged.
- Existing test changed: tests/test_local_extensions.py::test_rerank_performance_reports_local_provider_or_estimated_tokens expected values lexical 5 -> 6 and remote estimate 6 -> 7 (query "red" now counted once per each of the 2 candidates); nothing else changed.
- Tests: test_local_reranking_tokens_count_the_query_per_candidate (3 x 3 + 9 = 18; empty -> 0; HTTP-less search with no BM25 match -> 0).
- Doubts: COMPATIBILITY.md line 44 stale statement not edited (not owned).

## 10. Several requests the reference treats as invalid are still accepted with 200
- Found: reproduced (c) `rank_by ["nope","asc"]` -> all rows and (d) `["nope","ANN",[1,0]]` -> empty rows with 200. The reference (5.2) requires the query vector to match the column; Blowfish rejects unknown attributes; Reef already rejects unknown names elsewhere. Not changed, as the verifier concluded they are not confirmed by the reference: (a) offset with group_by (documented deliberate divergence), (b) limit on ungrouped aggregation, (e) extra Saturate/Decay keys, (f) BM25 length unit.
- Changed: reef/reef/query.py: `VECTOR_OPERATORS` constant and `_check_ranked_attributes(rank_by, schema)` (order keys, single or multi-key, and the ANN/kNN/VectorDist field must be in the schema or be `id`); called in `_single` before `source.select` (so indexed, partitioned and scan paths are all covered) and for VectorDist computed attributes in `_computed_attributes`. Done at the query layer so `ranking.rank(..., schema=None)` unit callers are unaffected.
- Tests: test_ranking_by_an_unknown_attribute_is_rejected (4 rank_by forms + VectorDist computed attribute; ordering by id still works).
- Doubts: a namespace whose schema lacks an attribute because no document ever set it now gets 400 instead of empty rows/unsorted rows (intended).

## Final verification
- `ruff check .` -> All checks passed; `ruff format .` -> 112 files left unchanged (after renaming a loop variable that shadowed `urllib.request` in models.py).
- `python -m pytest -q` (whole suite) -> 893 passed, 12 subtests passed in 53.45 s.
- `python -m scripts.check_refinement` (Lean 4.8.0 on PATH) -> Lean and SQLite agree on 7203 traces; Lean and the Python query gate agree on 2187 traces; Lean and the Python aggregate evaluator agree on 1248 cases.

## Edits outside owned files (all minimal)
- reef/reef/admission.py `slots()`: cap at LIMIT (item 4); `QueryGate.admit` untouched.
- reef/reef/api.py: import of `QueryTimeout, configured_timeout`; `@app.exception_handler(QueryTimeout)` -> 503; `configured_timeout()` call at the top of `create_app`; `key = key or access.admin_key_from_env()`.
- README.md: kNN multi-query sentence; REEF_QUERY_TIMEOUT_SECONDS line; REEF_API_KEY length / REEF_ALLOW_WEAK_KEY line; embedding-cap sentence; write-only grant sentence.
- Tests changed (old behaviour): tests/test_query_validation.py (drop `["Max",[-1,value]]` rejection), tests/test_admission.py (9 kNN subqueries now succeed), tests/test_local_extensions.py (reranking token expectations 5->6, 6->7).
- New: reef/reef/deadline.py, tests/test_review2_semantics.py (30 tests).
- Stale docs not edited (not owned): COMPATIBILITY.md lines ~35, ~44, ~108.
