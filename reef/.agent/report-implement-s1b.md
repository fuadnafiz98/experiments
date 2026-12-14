S1b is in: the read path now goes through a row source, and every required check passes. Existing callers that pass a plain list still work, because `query`/`search` wrap the list themselves.

**Files changed**
- `/home/user/experiments/reef/reef/source.py` (new): `ListSource(rows, size=0)`.
  - `select(part, schema, metric)` returns `(self.rows, self.rows)`.
  - `lookup(ids)` returns `{id: row}` for ids that exist, from an id map built once and cached (`functools.cached_property`).
  - `all()` returns `self.rows`; `count` and `examined` are both `len(rows)`; `size` is the constructor value.
- `/home/user/experiments/reef/reef/query.py`:
  - `query` wraps a list with `ListSource(rows) if isinstance(rows, list) else rows`.
  - `_single(source, ...)` calls `rows, corpus = source.select(body, schema, metric)`; both `corpus=rows` uses (`rank` and `_computed_attributes`) now pass `corpus`.
  - `_fuse(source, ...)` uses `originals = source.lookup(ordered)` instead of building a dict from all rows.
- `/home/user/experiments/reef/reef/models.py`: `search` wraps a list the same way and passes the source to `query`. The rerank block uses `originals = source.lookup(candidates)` instead of scanning `rows`.
- `/home/user/experiments/reef/reef/api.py`: the search handler now has three branches.
  - **Pinned** (`future` set): unchanged, `total = examined = len(rows)`.
  - **Unpinned, not partitioned**: builds `ListSource(rows, size)` and passes it to `run_search`. `total`, `examined` and `size` come from `source.count`, `source.examined` and `source.size`.
  - **Partitioned** (`split`): unchanged, plus `examined = total`.
  - `exhaustive_search_count` now reports `examined`; `approx_namespace_size` still reports `total`. The values match today's.
- `/home/user/experiments/reef/tests/test_source.py` (new, 13 tests):
  - **(a) The engine stays inside the source.** A `Recording` source returns a strict subset from `select()` and records `select`/`lookup` calls; its `all()` raises.
    - Ranking, filters, `aggregate_by` (with and without `group_by`), RRF and the local lexical model rerank all return subset-only results.
    - RRF and rerank fetch their rows through `lookup` (the rerank test asserts the exact id list `[2, 3, 5, 6]`).
    - A BM25 test shows `corpus` is honoured: with the subset as rows and the full list as corpus, scores equal the full-list scores and differ from subset-corpus scores.
  - **(b) ListSource matches a plain list.** Seven bodies give identical results via `ListSource` and via the plain list, for both `models.search` and `query.query` (`query` only where `rerank_by` is not a model dict). The bodies cover ANN, BM25 with a filter, grouped aggregation, multi-query, RRF with options, lexical rerank, and a Highlight `compute_attributes`.
  - A small accounting test checks `count`, `examined`, `size`, `all()`, `lookup` with a missing id, and the default `size` of 0.

**Commands run (venv python/ruff, from `/home/user/experiments/reef`)**
- `ruff check .` → All checks passed.
- `ruff format --check .` → 71 files already formatted.
- `python -m pytest -q` → 350 passed, 12 subtests passed (23.02s).
- `PATH=/home/user/tools/lean-4.8.0-linux/bin:$PATH python -m scripts.check_refinement` → "Lean and SQLite agree on 7203 traces".
- `python -m scripts.compat /home/user/tools/blowfish/x` → 121/121 passed, models: 7/7 passed, sdk-retry: 4/4 passed, and a second "models: 7/7 passed".
  - That second line comes from the `--models` run against the fake HTTP provider, i.e. the HTTP models check. I inferred this from `scripts/compat.py`; the output does not label it.
  - This script binds its own fixed ports 18787–18789.
- `REEF_TEST_SEEDS="$(seq -s, 0 15)" REEF_TEST_STEPS=256 python -m pytest -q tests/test_simulation.py` → 16 passed.
- `REEF_WIRE_SEED=82 REEF_WIRE_STEPS=1500 python -m pytest -q tests/test_wire_fuzz.py` → 1 passed.
- I also ran `pytest -q tests/test_source.py` on its own → 13 passed. Two of my first expected values were wrong (aggregate sum and rerank order) and I corrected them before that run.

**Judgement calls and deviations**
1. **Where `select` is called in `_single`.** The spec says `_single` "starts with" `source.select(...)`. I put the call after the existing body checks (dict type, unknown fields, `distance_metric`, rank_by/aggregate_by) and just before `candidates = rows`. That way a future indexed source only sees a checked body and gets the per-part effective metric (`body.get("distance_metric", metric)`) rather than the namespace default. The output is the same either way.
2. **Lookup arguments.** `_fuse` passes `ordered` (every fused id) and the rerank block passes the `candidates` dict (its keys). A missing id still raises `KeyError` at `originals[key]`, as before.
3. **List detection.** `query` and `search` both use `isinstance(rows, list)`. Every current caller (api, legacy, readers, recall, tests, `store.snapshot`) passes a list. A tuple would now be treated as a source and fail.
4. **`ListSource.all()` is never called by the engine.** It exists only as the spec asked.
5. **Pinned and partitioned paths.** `readers.Readers.submit` (pinned) and `readers.partitioned` are untouched; they still pass plain lists, which get wrapped inside `query`/`search`.

**Not done**
- No changes to `proofs/`, `scripts/`, `tests/oracle/`, `PLAN.md` or `HANDOFF.md`, so the S1b row in the PLAN.md status table still reads "todo".
- No git state changes.
- `scripts/verify.sh` was not run.