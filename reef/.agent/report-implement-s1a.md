All three parts are done and every required check passes. Full pytest is now 337 passed with 0 xfailed. Your spec expected test_oracle.py to end with 2 fewer xfails and the suite to keep 2 others. That premise is wrong: the 4 xfails in the baseline were all in test_oracle.py, the two strict-xfail tests times the two engines (exhaustive and sharded). After C there are no xfails left anywhere.

## Files changed
- **reef/store.py**
  - New `Rows` lazy mapping:
    - `get` is a memoised point lookup (misses are memoised too).
    - Iterating, `values()` or `items()` runs one memoised full scan. The scan reuses row objects already fetched by point lookup, so both stay consistent.
    - `__contains__` is provided.
    - `loaded()` returns the rows read so far, for billing.
    - A private class flag `_eager` forces a full scan at construction.
  - New `embed_signature(schema)`: canonical JSON of the sorted (source name, embed config) list.
  - New `Prepared` namedtuple: (signature, stats, size).
  - New helpers, now used by both `prepare` and `write`:
    - `Store.window()`: the backpressure check.
    - `Store.merged_schema()`: metric validation, `merge_schema`, the vector-column check and the default embed metric.
  - New `Store.prepare()` (runs in a read transaction) and `Store.submit()`.
  - `Store.write(..., prepared=None)`:
    - Raises `Stale` if the embed signature changed.
    - Builds `Rows` only when the namespace exists and the request needs rows (same condition as the old `needs_rows`); otherwise it uses `{}`.
    - The backpressure window counts the original request size.
- **reef/writes.py**
  - `apply(..., embedded=None)`: when given, its stats are carried into the response and `auto_embed` runs with `prepared=True`.
  - `billable_logical_bytes_queried` is now `rows.loaded()` when available, else all rows.
  - `billable_logical_bytes_returned` now uses `rows.get`.
- **reef/models.py**: new `Stale` exception and `embed_sources()`. `auto_embed(..., prepared=False)` raises `Stale` instead of embedding if a row still needs a vector.
- **reef/api.py** and **reef/legacy.py**: the v2 non-async write and the v1 write now call `store.submit`.
- **reef/ranking.py**
  - Nulls and missing values now sort first for asc and last for desc.
  - `["Product", expr, weight]` is accepted alongside `["Product", weight, expr]`.
- **reef/highlight.py**: `_fragment_expression` finds the Product child in the reversed form. Without this, highlight fragment ranking was wrong for that form; a new test fails on the old highlight.py and passes now. `models._resolve` needed no change because it recurses into every child.
- **tests/test_oracle.py**: removed both strict-xfail markers and the asc `[attr,"NotEq",null]` workaround in `order_queries`. Nothing else changed.
- **tests/test_query.py**: added `test_highlight_accepts_weight_after_expression`.
- **tests/test_write_path.py** (new, 28 tests):
  - **Scan counting**, using `set_trace_callback` on a 300-row namespace:
    - These do zero full scans and only point SELECTs: deletes, patch_rows, patch_columns, conditional upsert, conditional patch, conditional delete, and a mixed request.
    - These do exactly one full scan: delete_by_filter, patch_by_filter, both together, and a schema drop.
    - A plain upsert does no reads at all.
  - **Billing.**
  - **Id-type regression test.**
  - **Lazy vs eager differential**: 2 seeds × 200 requests mixing every write field, with partial filter limits, schema drops and some invalid requests. It compares the namespace state and the response (minus queried bytes and performance) against `Rows._eager=True`.
  - **Encrypted, sharded, and encrypted+sharded namespaces**: id writes do no scans, the state is correct, shards are consistent and no plaintext appears in payloads.
  - **Provider tests**, using a real HTTP server on port 0:
    - Stalled provider: writes to B and to A, plus a raw `store.write` to B, all finish while the provider is blocked.
    - Concurrent namespace delete and recreate with m3/3 dims triggers a re-prepare. Provider calls are `[m4/4, m4/4, m3/3]` and every vector ends up 3-dimensional.
    - `read_only` set while blocked: the write is rejected and the state is unchanged.
    - 500 and 429: nothing committed, no namespace created, schema unchanged.
    - A normal write makes exactly one provider call, and supplied vectors and `$embed_` values are not sent.
    - A backpressure-rejected write makes zero provider calls.
    - Retries stop after 3 attempts and raise `OperationalError`.
    - HTTP status and messages: 400s, 502, and 429 with Retry-After, for both v2 and legacy v1.
  - The provider itself checks for a write lock on every call: it runs `BEGIN IMMEDIATE` with timeout=0 inside each request, and the tests assert that always succeeds.

## Commands run
All commands were run from /home/user/experiments/reef with the venv on PATH.
- `ruff check .`: All checks passed.
- `ruff format --check .`: 69 files already formatted.
- `python -m pytest -q`: 337 passed, 12 subtests passed. Baseline before my changes was 304 passed, 4 xfailed.
- `PATH=/home/user/tools/lean-4.8.0-linux/bin:$PATH python -m scripts.check_refinement`: "Lean and SQLite agree on 7203 traces".
- `python -m scripts.compat /home/user/tools/blowfish/x`: exit 0; 121/121, models 7/7, sdk-retry 4/4, models (HTTP provider) 7/7.
- `REEF_TEST_SEEDS="$(seq -s, 0 15)" REEF_TEST_STEPS=256 python -m pytest -q tests/test_simulation.py`: 16 passed.
- `REEF_WIRE_SEED=82 REEF_WIRE_STEPS=1500 python -m pytest -q tests/test_wire_fuzz.py`: 1 passed.
- **Scratch HTTP differential.** /tmp/claude-0/s/917863154995/scratchpad/s1a/httpdiff.py runs 15 embedding scenarios over v2 and v1 against the original code and the new code. The original code is a copy taken with `git show HEAD:` into /tmp/claude-0/s/917863154995/scratchpad/s1a/old. Status codes, Retry-After, bodies (minus timings and queried bytes), provider call counts (9 vs 9) and final rows were identical.

## Timing at 10,000 × 384
Script: /tmp/claude-0/s/917863154995/scratchpad/s1a/bench.py. Each operation was run 15 times inside a write transaction.

| Operation | Before (median) | After (median) |
| --- | --- | --- |
| Delete by id | 912.60 ms | 1.96 ms |
| Patch by id | 922.91 ms | 2.80 ms |
| Upsert 1 row | 1.76 ms | 2.10 ms |

## Id-type behaviour today (A1)
- **Not reachable through the API.** The id type is fixed per namespace and `normalize_id` rejects the other type ("Expected id type uint").
- **Below the API:** I inserted a stored row `{"id":"7"}` into a uint namespace. A lookup by int 7 is a miss:
  - `deletes:[7]` and `patch_rows:[{id:7}]` do nothing: rows_affected 0 and the row survives.
  - A conditional delete does nothing.
  - An upsert of id 7 with an `upsert_condition` is treated as a new row: the condition is not evaluated and the row is upserted. Because the key is the same, it physically replaces the stored `"7"` row.
  - `delete_by_filter` matches it and reports `deleted_ids:["7"]`.
- **Preserved:** `Rows.get` treats a decoded row as a hit only if `row["id"] == row_id`, which is the same rule a dict lookup used. Old and new code gave identical results across 7 such requests (scratch idtype.py). The only difference is `billable_logical_bytes_queried`, which is 0 for the miss instead of the old all-rows total. `test_ids_of_another_type_do_not_match` pins this.

## Judgement calls
1. **Request size for backpressure.** `submit` passes the shallow-copied body with prepared `upsert_rows`, as you specified. `Prepared` also carries the original request size, so the backpressure window still counts the client's bytes and not the larger body with vectors in it.
2. **Every `submit` call is strict.** When preparation is skipped it passes `Prepared(None, {}, None)`, so a race that adds embed sources raises `Stale` and re-prepares instead of embedding under the lock. Direct `store.write(...)` callers without `prepared` behave exactly as before (test_models, operations, check_refinement).
3. **Retry exhaustion returns 503.** It raises `sqlite3.OperationalError`, which the existing handler turns into 503 "Storage unavailable". It is transient contention, like a locked database, and SDKs retry 5xx but not 400. A ValueError would become a 400, which clients would treat as their own error.
4. **Billing.** The rule lives in `Rows.loaded()`: all rows after a scan, otherwise only the point-lookup hits. Plain-dict callers of `apply` (test_writes) keep the all-rows total.
5. **`prepare` skips on doubt.** It returns no plan for anything `write` would reject before reaching `apply`: non-dict body, unknown fields, non-bool `create_namespace` or `disable_backpressure`, missing with `create_namespace` false, read-only, copy or branch, layout keys on an existing namespace, or malformed upsert documents. `write` then raises the usual error. Backpressure and schema or metric errors are raised from `prepare` with the same messages.
6. **Changed error precedence.** In a request that has both an embedding-validation error and an error `apply` used to raise earlier, the embedding error is now reported first. For example: empty text plus an invalid `patch_by_filter`, or plus a non-bool `return_affected_ids`. Likewise, a request that `apply` later rejects (for example a bad `patch_rows` field) now calls the provider before failing; the old code also embedded before row validation, but not before the patch and filter checks. Single-error requests behave the same, as the HTTP differential showed.
7. **Codec timing.** The codec for `Rows` is built only when rows are needed, which is the same point the old code read rows. Plain upserts keep the original error order on namespaces whose key is unavailable.
8. **update_schema and operations.complete never embed.** `update_schema` sends `{"schema":…, "create_namespace": False}` with no upsert documents, so `auto_embed` gets an empty list and never calls the provider. `operations.complete` only writes copy bodies, which return from `copy()` before `apply`. Both still call `store.write` inside their own transaction.

## Not done or caveats
- No git state was changed. benchmarks, oracle, proofs, scripts, PLAN.md and HANDOFF.md are untouched.
- HANDOFF.md still describes the provider-under-lock problem and the old test counts; I did not update it, per the rules.
- The scratch scripts are under /tmp/claude-0/s/917863154995/scratchpad/s1a/: bench.py, idtype.py, httpdiff.py, and a copy of the old code.