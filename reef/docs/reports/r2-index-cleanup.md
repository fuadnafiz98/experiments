# R2 index cleanup (behaviour-preserving) - report

Owned: reef/reef/{index,attributes,text_index,source,store,admission,recall,operations,backup,layout,readers}.py, new config.py and new ann.py / ivf.py / index_cli.py; tests/conftest.py.
Gate after each item: tests/test_index.py test_index_maintenance.py test_oracle.py test_simulation.py test_crash.py test_storage_edges.py.

## 1. One settings module
- Found: three copies of "integer env var, fail fast": admission.env_count (min 1, msg "got ..."), index.env_int (min 0), attributes._posting_limit (min 1). store.py also parsed REEF_WRITE_BYTES_PER_SECOND by hand and the REEF_DB default "data/reef.sqlite3" was repeated in index.main and backup.main (and api.py, not owned).
- Changed: new reef/reef/config.py with `env_int(name, default, minimum=0)`, `DEFAULT_DB_PATH`, `db_path()`. Used from admission.QueryLimit.from_env, attributes.MAX_POSTING_BYTES, index.settings.drain_pause, store.Store.__init__ (REEF_WAL_CHECKPOINT_BYTES and REEF_WRITE_BYTES_PER_SECOND), recall.max_rows/max_result_bytes, operations (REEF_MAX_PENDING_RECALLS), backup.main and the index CLI (db_path()). Removed index.env_int and attributes._posting_limit. Kept `admission.env_count` as a 2-line alias (min 1) because api.py (not owned) imports it.
- Tests: gate green (235 incl. test_request_limits); test_request_limits / test_admission green.
- Doubts / tiny differences: error text is now uniformly "X must be an integer, not 'v'" (was "got 'v'" for the admission variables; tests match only the variable name). A blank REEF_ATTRIBUTE_POSTING_MAX_BYTES or REEF_WRITE_BYTES_PER_SECOND now means the default instead of a ValueError at import; REEF_WRITE_BYTES_PER_SECOND<0 message is now "must be at least 0" instead of "Invalid write byte limit". api.py still reads REEF_DB with its own literal default (not owned).

## 2. index_meta and centroid rows read by position
- Found: as described (meta[0..3], newest[0..3], fabricated meta tuple in update, 6-tuple training state, 6-tuple plan, mutable [gen, order, count] lists in Candidates.plans, (kind, dims, metric) column tuples).
- Changed (reef/reef/index.py, later moved by item 3): NamedTuples `IndexMeta(version, docs, signature, changes)` returned by `_meta`; `Centroids(gen, k, trained, data)` returned by `_newest`; `Column(kind, dims, metric)` returned in `columns()`; `TrainingState(identity, schema, metric, column, gen, count)` from `_training_state` (and `_publication_key` uses field names); `VectorPlan(column, dims, metric, query, exact, needed)` from `plan`; a small mutable dataclass `_Probing(gen, order, count)` for Candidates.plans. The fabricated tuple is now `IndexMeta(FORMAT, docs=0, signature=current, changes=removed + len(changed))` with a comment saying why. `_migrate` unpacks its rows by name. Column is still a tuple, so the JSON signature (stored) is byte-identical.
- Tests: gate green (221 passed).
- Note: one `ruff format reef` run during this item formats the whole package; other agent's files may have been reformatted if they were unformatted at that moment (format only, no content change). From here on I format only my files.

## 3. index.py does four jobs -> split
- Found: as described; index.py was 944 lines at HEAD (lifecycle + IVF + ANN planning + CLI).
- Changed: split mechanically (function bodies unchanged except names from item 2):
  - reef/reef/index_meta.py (new, lowest layer): FORMAT, index_meta DDL + change-count TRIGGERS, TABLES entry, DENSE, IndexMeta, Column, enabled, columns, signature, read_meta (was _meta), valid. Needed because ivf maintenance re-checks `valid()` inside its own transactions; putting it in index.py would force ivf -> index (cycle), putting it in ivf.py would make the vector module own attribute/text trust. This is one extra module beyond the three named in the task.
  - reef/reef/ivf.py: vector DDL/TABLES, Centroids, TrainingState, _blob, _matrix, _nearest, _kmeans, _newest, _centroids, _count, _apply, _training_state, _publication_key, _train, _migrate, _pause_between_chunks, _has_generation_zero, _drain_initial, maintain (+ the per-process training lock).
  - reef/reef/ann.py: Fallback, VectorPlan, JOINED, probes, _Probing, Candidates, _margin, plan, select, _walk. `from .filters import candidate_safe, compile_filter` hoisted to module top (no cycle).
  - reef/reef/index_cli.py: main, _selected_namespaces, _outdated_tables, _check; `python -m reef.index check|rebuild` still works (index.py's `__main__` block delegates; verified both commands on a scratch db) and `python -m reef.index_cli` works too.
  - reef/reef/config.py: `index_settings` (was index.settings; drain_pause still from REEF_INDEX_DRAIN_PAUSE_MS). `reef.index.settings` is the same object, so `monkeypatch.setattr(index.settings, ...)`, `vars(index.settings).update` and the subprocess `index.settings.train_min = 32` keep working.
  - reef/reef/index.py keeps install, indexed, drop, update, rebuild, clone, backfill, verify, DDL, TABLES (same key order as before, so DDL/TABLES content is identical) and re-exports FORMAT, Fallback, columns, enabled, maintain, select, settings, signature, valid (`__all__`).
  - reef/reef/source.py: uses ann.select / ann.Fallback / config.index_settings directly.
- Imports: lifecycle (index) -> ivf, ann -> index_meta -> attributes, text_index; index_cli -> index, store. Remaining function-level imports: ann.plan's `from .query import _parse_limit` (pre-existing; query -> source -> index -> ann -> query is a real cycle that can only be removed by moving the paging helpers out of query.py, which I do not own) and the `if __name__ == "__main__"` block of index.py importing index_cli (index_cli imports index, so a top-level import would be circular).
- Tests (mechanical edits, recorded): tests/test_index.py and tests/test_index_maintenance.py now monkeypatch `ivf._kmeans`, `ivf._migrate`, `ivf._pause_between_chunks` (the functions moved; patching index.X would no longer reach the caller) and call `index_cli.main(...)` instead of `index.main(...)`; import lines extended accordingly. Gate green: 221 passed.

## 4. Attribute-posting maintenance split between index.py and attributes.py
- Found: confirmed. attrs DDL and TABLES entry lived in index.py, the update logic in index._update_attributes with a different argument convention (before tuple, stringified gone) from text_index.update(store, db, name, old_schema, schema, deleted, changed); the "fields to backfill" dict comprehension was duplicated.
- Changed: attributes.py now owns `DDL`, `TABLES = {"attrs": "field,value,key"}`, `update(store, db, name, old_schema, schema, deleted, changed)` (same shape as text_index.update; same statement order as the old helper: drop postings of reconfigured fields, backfill untouched documents, delete postings of deleted/changed keys, insert changed rows) and `fields_to_backfill(old_fields, new_fields, old_schema)`, which text_index.update now uses too. index.update calls `attributes.update(...)` and `text_index.update(...)` with identical arguments (`old_schema = before[0] if before else {}`). index.DDL / index.TABLES are assembled from index_meta, ivf, attributes, text_index in the original order, so the executed DDL and the TABLES key order are unchanged.
- Tests: gate green (221).
- Doubt: with `old_schema={}` the new function issues an empty executemany for field deletes where the old code skipped it (no rows, no effect).

## 5. index.update: 10 positional parameters, training-due rule twice, repeated count queries
- Found: confirmed (codec only used for `.cipher is not None`; rule written at update and, negated, in _training_state; `_count` queried up to twice per column per write; `db.index_work.add` at four sites with no explanation).
- Changed:
  - index.py: `IndexedWrite(encrypted, before, schema, metric, deleted, changed, removed)` NamedTuple (commented fields); `update(store, db, name, write)`; local `accounted = removed + len(changed)` names the trigger-count check; `request_maintenance(db, name)` used at every former `db.index_work.add` site (update, rebuild, clone, backfill).
  - ivf.py: `_training_due(count, trained)` is the single training rule, used by `_training_state` and by new `ivf.update(db, name, found, deleted, changed) -> bool` (the per-column apply/migrate/resume-drain/training check that was inline in index.update; `_count` read once per column; `trained = newest.trained if newest else 0` is equivalent to the old `newest is None or ...` because growth*0 = 0). New `ivf.insert(db, name, found, rows)` used by rebuild.
  - store.py: Store.write builds `index.IndexedWrite(codec.cipher is not None, before, schema, metric, deletes, changed, removed)`; `_Connection` got a docstring explaining `index_work`.
- Not done: _training_state still uses its own `SELECT gen,trained` instead of `_newest`, deliberately: `_newest` also loads the centroid blob (MBs at production dims), so reusing it would add work for no readability gain.
- Tests: gate green (221).

## 6. index.verify is a 101-line function checking three structures through one closure
- Found: confirmed.
- Changed (index.py): one pass over the documents fills a small `_Expected` dataclass (found columns, field maps, docs, vectors, attrs, postings, lengths, totals; `add(row)`); `verify` now does the not-indexed shortcut, the docs-count check and then concatenates `verify_vectors`, `verify_attributes`, `verify_text` and `verify_clusters` (stray columns, cluster placement, drained generations, ivf_state counts), each `(db, name, expected) -> list[str]`. The `report` closure became `_differences(name, label, items) -> list`. Problem texts and their order are unchanged (checked by hand on a deliberately corrupted scratch db: vectors missing, attrs missing, postings missing, cluster entries, ivf_state count all reported). The per-table row counts are now only computed on the not-indexed branch that uses them.
- ivf.py: `_blob` -> public `vector_blob`, `_count` -> public `stored_count` (used by index.verify; tests did not patch them).
- Tests: gate green (221).

## 7. Layout, pinned-pool and merged-schema tuples indexed by number
- Found: confirmed in index.py (5x `read_layout(...)[1] is not None`), operations.py (layout[1]/[2], a hand-built (1, key, salt)), store.py copy (defaults[1], origin[1:], origin[0] == destination[0], merged_schema(...)[3]), readers.py (read_layout(...)[0], pools tuples current[0]/[1], old[1]).
- Changed:
  - layout.py: `Layout(shards=1, key_name=None, salt=None)` NamedTuple with an `encrypted` property; read_layout and create_layout return it (read_layout wraps its default too). Still a tuple: api.py's `shards, key, _ = read_layout(...)`, Codec's unpacking and the tests' `== (4, None, None)` comparisons keep working.
  - index.py: `.encrypted`; operations.py: `.key_name` / `.salt`, `Layout(1, key, salt)`; readers.py: `.shards`; store.py copy: `defaults.encrypted`, `defaults._replace(key_name=origin.key_name, salt=origin.salt)` (same as `(defaults[0], *origin[1:])`), `origin.shards == destination.shards`.
  - readers.py: `Pinned(generation, pool, rows, size)` NamedTuple for Readers.pools, all index reads replaced by field names.
  - store.py: `MergedSchema(old, previous, metric, schema)` returned by Store.merged_schema; `.schema` used in prepare; the existing 4-name unpacking in write unchanged.
- Tests: gate + layout/pinning/readers/write-path files green (255).

## 8. Unnamed numeric limits (owned files only)
- Found: confirmed for the owned modules. Literals in query.py, ranking.py, api.py, models.py, schema.py, writes.py (8192, 709, 96, 512_000_000, 10752, the API's 3600, ...) are not mine and were left alone.
- Changed (each a module constant with a one-line comment):
  - ivf.py: NEAREST_BLOCK_ELEMENTS (4_000_000), MIN_CLUSTERS / MAX_CLUSTERS / CLUSTERS_PER_ROOT (16 / 4096 / 2).
  - ann.py: TIE_RELATIVE_MARGIN / TIE_ABSOLUTE_MARGIN (1e-9 / 1e-12), MAX_QUERY_COMPONENT (1e100), MIN_FETCH_CHUNK / FETCH_CHUNK_PER_NEEDED (256 / 4).
  - index.py: REBUILD_BATCH_ROWS (1000).
  - text_index.py: MAX_EXPRESSION_DEPTH (64), KEY_BATCH (500, used twice), MIN_STREAM_BATCH (1024), MAX_STREAM_TERMS (256).
  - attributes.py: CANDIDATE_FRACTION (4) and `candidate_cap(attribute_cap, count)`, replacing the duplicated `min(cap, max(1, count // 4))` in source.py and text_index.py.
  - admission.py: ADMISSION_TIMEOUT_SECONDS (0.8).
  - layout.py: KEY_BYTES (32), NONCE_BYTES (12, used 6 times), KEY_CHECK_AAD (b"reef-key-check", twice), MAX_SHARDS (256, also interpolated into the unchanged error text).
  - store.py: BACKPRESSURE_WINDOW_MS (1000, twice), MIN_RETRY_AFTER_MS (500), EMBEDDING_WRITE_ATTEMPTS (3). BUSY_TIMEOUT_SECONDS already existed.
  - operations.py: OPERATION_TTL_SECONDS (3600, now a bound SQL parameter in expire), TOKEN_BYTES (24).
  - recall.py: DEFAULT_NUM (25), DEFAULT_TOP_K (10).
- Not done: the metric tuple ("cosine_distance", "euclidean_squared") in store.merged_schema (valid metrics) and index_meta.columns (indexable metrics) are left as two literals: they are two different rules that happen to coincide today, and the canonical place (schema.py) is not mine. api.py's two "3600" SQL literals should use operations.OPERATION_TTL_SECONDS (api.py not owned).
- Tests: gate + layout/operations/request-limits/write-path/admission green (269).

## 9. One-line docstrings for public functions and classes (owned files)
- Found: 73 public functions/classes/methods without a docstring across the owned files (AST walk, script in the scratchpad), e.g. every public text_index function, attributes.fields/entries/insert/filter_keys, Store and most Store methods, ListSource/IndexedSource methods, QueryGate, operations.*, readers.*, layout.*.
- Changed: added a one-line docstring to each (what it returns / guarantees, e.g. text_index.select "(rows, BM25Corpus) holding every row that can reach the page, or None when the query needs the scan"; Store.window "(window start ms, bytes written in it), (None, 0) without a byte limit; raises Backpressure"). Exception classes whose body was only `pass` now have the docstring instead. AST check now reports 0 public defs without a docstring in the owned files (index, ivf, ann, index_cli, index_meta, config, attributes, text_index, source, store, admission, recall, operations, backup, layout, readers). Also corrected the `Pinned.generation` annotation to bytes (pins.generation is randomblob(16)).
- Tests: gate green (221).

## 10. Tests: no conftest.py, the same fixture and helpers redefined per file
- Found: confirmed. Byte-identical copies: `small` fixture, `write(store, name, body)` and `verified(store, name)` in tests/test_index.py and tests/test_index_maintenance.py; the `client` fixture of tests/test_limits.py (admin key "k", test.db). Other `client` fixtures differ (keys "local-test"/"local"/"test-key", other db names, raise_server_exceptions=False, access files) and other `write` helpers have different signatures; the two `both()` helpers differ (one catches Exception), so they were left alone. No file defined an identical `store` fixture (tests build `Store(tmp_path / ...)` inline with differing file names), so I did not add an unused one.
- Changed: new tests/conftest.py with fixtures `client` and `small` and plain helpers `write`, `verified` (imported as `from conftest import verified, write`). Removed the local copies from test_index.py, test_index_maintenance.py (small/write/verified) and test_limits.py (client + its now-unused imports). No test renamed or changed otherwise.
- Tests: those three files plus the gate: 224 passed.

## Final
- `ruff check .` clean; `ruff format .` 113 files unchanged.
- Whole suite: `python -m pytest -q` -> 893 passed, 12 subtests passed (58 s). One earlier gate run during item 1 showed a single failure that did not reproduce on three reruns (likely a timing test or the other agent's concurrent edits).
- `REEF_TEST_SEEDS=0,1,2,3,4,5,6,7 REEF_TEST_STEPS=256 python -m pytest -q tests/test_simulation.py` -> 8 passed.
- Line counts: reef/index.py 337 (was 944), reef/ivf.py 367, reef/ann.py 221, reef/index_cli.py 87, reef/index_meta.py 104, reef/config.py 51, tests/conftest.py 42.
- Remaining function-level imports in the new modules: ann.plan `from .query import _parse_limit` (pre-existing cycle via query -> source; fix needs the paging helpers moved out of query.py, not mine) and index.py's `__main__` block importing index_cli.
- Files outside my list touched: none (api.py still imports admission.env_count, kept as a 2-line alias). Test files touched: test_index.py, test_index_maintenance.py (ivf.* monkeypatch targets, index_cli.main, conftest imports), test_limits.py (client fixture removed in favour of conftest).
- Follow-ups for the owner: api.py should use config.db_path() and operations.OPERATION_TTL_SECONDS; a shared metric tuple belongs in schema.py; the paging helpers should leave query.py to remove the last lazy imports.
