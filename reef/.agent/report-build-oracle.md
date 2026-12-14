The oracle and the differential tests are in place and green. The full suite gives 304 passed, 4 xfailed and 12 subtests passed in 12.1 s. The new tests alone give 112 passed and 4 xfailed in 5.7 s with the default 6 seeds, inside the 20 s budget. They found two engine bugs (both marked strict xfail) and one ambiguous behaviour that I kept out of the random corpora. All eight seeded engine mutations made the tests fail.

## Files created (no existing file was edited)
- `/home/user/experiments/reef/tests/oracle/__init__.py`
- `/home/user/experiments/reef/tests/oracle/values.py`: its own ISO‑8601 to milliseconds parser, type lookup and an `Ambiguous` exception.
- `/home/user/experiments/reef/tests/oracle/distance.py`: f32/f16 round-half-to-even written with `Fraction` and `frexp` (no struct, no numpy). Cosine and euclidean distances are computed in exact rationals. A zero vector on either side gives cosine distance 1.0, as Reef and Blowfish document.
- `/home/user/experiments/reef/tests/oracle/bm25.py`: Okapi BM25 with k1, b and k3 query-term saturation, over pre-tokenized documents. Statistics come from the whole namespace. `last_as_prefix` adds a flat 1.0.
- `/home/user/experiments/reef/tests/oracle/filters.py`:
  - recursive evaluator for Eq/NotEq/In/NotIn, Lt/Lte/Gt/Gte, Any*, Contains/ContainsAny and their Not forms, And/Or/Not;
  - null treated as the lowest value;
  - its own backtracking glob matcher with `{a,b}`, `[!..]` classes and ranges.
- `/home/user/experiments/reef/tests/oracle/aggregation.py`: Count/Sum/Avg/Min/Max, group_by and ForEachUnique, with null groups first.
- `/home/user/experiments/reef/tests/oracle/ranking.py`: vector, score-expression (BM25, Sum/Max/Product, filter-as-score, score-0 rows dropped), attribute ordering, limit.per pagination and RRF in exact `Fraction`s. Each ranked entry carries a tie key.
- `/home/user/experiments/reef/tests/oracle/query.py`: evaluates a turbopuffer query body, single or multi-query.
- `/home/user/experiments/reef/tests/oracle/compare.py`: the comparator.
- `/home/user/experiments/reef/tests/test_oracle.py`: engine registry, corpus and query generators, differential tests, checks of the oracle against recorded fixtures, and targeted tests.

Nothing under `tests/oracle/` imports from reef (checked with grep; the only hit is the package docstring).

## How it works
- **Engine registry:** `ENGINES = {"exhaustive": fn, "sharded": fn}`, each `fn(store, namespace, body) -> result`, plus `LAYOUTS = {"exhaustive": {}, "sharded": {"sharding": {"num_shards": 4}}}` for the namespace-creation options. A new execution path needs one entry in each.
  - `exhaustive` is `store.snapshot` plus `reef.models.search`.
  - `sharded` follows the order in `reef/api.py`: `readers.partitioned` first, then `readers.scan` plus `search`. A test asserts the branch has 4 shards and that the partitioned path is actually taken for ANN queries.
- **Corpus per seed:** about 200 documents with:
  - f32, f16 and i8 vectors, including duplicate vectors (exact ties) and zero vectors;
  - int, float, string, category, datetime (date-only, naive, Z and offset forms) and `[]string` attributes, with nulls written both as missing and as explicit null, and some empty arrays;
  - two full-text fields, one with custom k1=2.0 and b=0.3.
- **Write path:** everything goes through `Store.transaction(write=True)` and `store.write` into a temp SQLite DB. Phases: initial write, then upsert-replace, inserts, patches (including a patch to a missing id) and deletes (including a missing id). Then `branch_from_namespace`, an independent mutation round on the branch, and a further round on the parent. Expected state is tracked in plain dicts. Parent and branch are both queried.
- **Seeds:** `REEF_ORACLE_SEEDS`, default `0..5`.
- **Queries:** 7 per family per namespace, so 84 per seed per engine. Families: vector (ANN/kNN, both metrics, filters, offset), bm25 (multi-term, repeated terms, `last_as_prefix`, Sum/Max/Product across both fields, filter-as-score, filters), filter (random And/Or/Not trees, full result sets), order (one or two keys, asc/desc, limit.per), aggregate, and rrf (2–3 legs, default or custom `rank_constant`, weights, outer limit/offset).
- **Tolerance:** 1e-9 relative, with an absolute floor of 1e-9 below magnitude 1. The oracle rounds an exact rational once; the engine accumulates in float64.
- **Tie rule:**
  - Ids must match exactly, including the ascending-id tie-break, wherever every candidate within tolerance has the same tie key, meaning the engine's float arithmetic is necessarily identical (same stored vector, same term frequencies and length, same RRF positions).
  - Where there is a near-tie computed through different arithmetic, the rows are compared as a set: each slot's score must match the expected slot within tolerance.
  - Attribute ordering is always compared exactly, with ties broken by ascending id (the engine's deterministic choice).
- **Query vectors:** coordinates are exactly representable in f16, so it cannot matter whether the query is rounded to f32.
- **Checks of the oracle itself:**
  - 24 filter scenarios and 10 ranking scenarios from the recorded Blowfish compat fixtures, BM25 and ANN scores included, plus aggregates, group_by, ForEachUnique (null group first, an empty array joins no group) and RRF.
  - f32/f16 rounding checked against `struct` on 2,000 values; glob checked against `fnmatchcase` on 500 cases.
  - The BM25 formula reproduces the fixture values (1.2199391, 0.72615427, 0.60996956).

## Commands run
- `ruff check .`: All checks passed. `ruff format --check .`: 68 files already formatted.
- `python -m pytest -q` (whole suite): 304 passed, 4 xfailed, 12 subtests passed in 12.07 s.
- `python -m pytest -q tests/test_oracle.py`: 112 passed, 4 xfailed in 5.67 s.
- `REEF_ORACLE_SEEDS=$(seq -s, 0 39)` on the differential test: 480 passed in 38.7 s, so no flakiness across 40 seeds. An earlier run at 40 seeds exposed a bug in my own generator (an `id In` leaf with a scalar operand), which I fixed.

## Disagreements in the existing code
1. **Bug: attribute ordering puts nulls last in ascending order.** The reference says "Nulls and missing values sort first in asc and last in desc" (turbopuffer-api.md §5.2 and §14). `reef/ranking.py` `_attribute_sort` always appends nulls after the populated rows.
   - Repro: rows `{id:1,n:2}`, `{id:2}`, `{id:3,n:1}` with `{"rank_by":["n","asc"],"top_k":10}`. Expected `[2,3,1]`, got `[3,1,2]`, on both engines.
   - Marked by `test_attribute_order_puts_nulls_first_ascending`, strict xfail.
   - In the random order family, every asc key gets an `[attr,"NotEq",null]` filter so only this input class is excluded. Descending order with nulls, and nulls in secondary keys, match the reference and stay covered.
2. **Bug: the reversed `["Product", expr, weight]` form is rejected.** The reference documents both operand orders (§5.2). `_score` calls `_number(expr[1])` and raises "expected finite number".
   - Repro: `{"rank_by":["Product",["n","Eq",1],2.0],"top_k":10}` over `{id:1,n:2}`, `{id:2,n:1}`. Expected `[(2, 2.0)]`, got ValueError.
   - Marked by `test_product_accepts_weight_after_expression`, strict xfail. The random corpora use only the forward form.
3. **Ambiguous: whether documents with null text count in BM25's N and mean length.** Reef counts them as length 0; Blowfish's bf-engine README says null text is excluded. Neither the docs nor the fixtures settle it.
   - Repro: `{id:1,t:null}`, `{id:2,t:"beta"}`, query `["t","BM25","beta"]`. Reef returns 0.49191 (N=2); excluding the null document gives a different score.
   - The oracle raises `Ambiguous` for null text, and the generated full-text fields are never null, with a comment saying why.
4. **Partly verified: BM25 corpus statistics are namespace-wide under filters.** `test_bm25_statistics_span_the_whole_namespace_under_filters` passes on both engines. The only support is indirect: Blowfish's DESIGN.md and bf-engine README. The turbopuffer reference and fixtures have no filtered-BM25 case.
5. **Observation: turbopuffer's cosine distance looks like float32 arithmetic.** The ann fixture value 0.024099886 differs from exact arithmetic by 4e-8 absolute. Reef computes in float64; the fixture check allows 1e-7 absolute. This doesn't affect the engine-versus-oracle tolerance.

## Mutation check
Each run used a private copy of the repo in a temp directory under the scratchpad, ran `tests/test_oracle.py` with the copy as cwd, and was deleted afterwards.

| Mutation | Result | Failing tests |
|---|---|---|
| Dense tie-break by descending id (`reef/ranking.py` `_dense`) | 22 failed | vector, rrf |
| idf uses population − 1 | 16 failed | bm25, rrf, filtered-stats test |
| Swap Lt/Lte in `reef/filters.py` | 42 failed | every family |
| Drop the last shard in the `partitioned` merge | 6 failed | vector on the sharded engine (all 6 seeds) |
| BM25 statistics from filtered candidates (`corpus=candidates`) | 20 failed | bm25, rrf, filtered-stats test |
| RRF rank off by one | 12 failed | rrf |
| limit.per allows one extra row | 12 failed | order |
| Score tie-break by descending id | 24 failed | bm25, rrf |

## Not done, and changes outside my scope
- **Null or missing vectors can't be produced through the write path.** Reef forces `ann=true` on dense columns, requires them on every upsert, and refuses vector columns after namespace creation. That case is only tested at snapshot level against `reef.query.query`, in `test_rows_without_vectors_are_not_candidates`.
- **Not covered:** Regex, Fuzzy, token filters, Attribute/Saturate/Decay/Dist scores, sparse vectors, late interaction, highlights and model rerank.
- **Import path:** the tests import `tests.oracle...`, so they rely on `python -m pytest` from the repo root, which is the documented way to run them and also what makes `reef` importable.
- **Suggested fixes in existing code:**
  - `reef/ranking.py` `_attribute_sort`: put nulls first for asc keys.
  - `reef/ranking.py` `_score`: accept `["Product", expr, weight]`.
  - Decide the null-text BM25 rule and record the source for it.