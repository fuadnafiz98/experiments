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
