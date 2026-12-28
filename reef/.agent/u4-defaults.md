# U4, lane defaults: U4-A1 and U4-B1

## U4-A1. Body format 2 for new databases

State: partly. The server does it. The tools that open a database without the server do not, see hand-over 1.

**Reproduced.** The whole suite with `REEF_BODY_FORMAT=2` on a copy of the commit, in two halves: 11 failed, 4,761 passed, 10 skipped. The 11 are the known ones. None is a wrong answer; all look at how format 1 is stored, so no product code was changed for them. `tests/test_default_body_format.py`, written first: 3 of 10 failed before the change.

**Design.** `bodies.settled_format(db, new)` decides. `REEF_BODY_FORMAT` wins. Without it, a new database gets format 2 and notes that at once in `PRAGMA user_version`; an existing one keeps what it has, 2 if it is marked and 1 if not. So a database made with `REEF_BODY_FORMAT=1` or converted back to 1 stays in 1 when the setting is removed, and one converted to 2 goes on in 2. `create_app` calls it after it opened the store. New means that the file is missing or empty.

**A change to know.** A database that already has documents of format 2 is now written in format 2 also without the setting; before, unsetting it meant format 1. The README's way back to an old release therefore says "set `REEF_BODY_FORMAT=1`", no longer "unset".

**Existing tests whose expectation changed, with the reason.** All now state the format; the part for format 1 checks what it did before.

| Test | Cause | Now |
| --- | --- | --- |
| `test_r9p_pages.py::test_filtered_pages_leave_vectors_out_of_the_parse` (3) | Looked for `"vec":[` in the stored text | Both formats; for 2 it checks the documents that `bodies.read` gives |
| `test_warm_hint.py::test_a_run_loads_vectors_and_reads_index_pages_but_no_document` | In format 2 the vectors are only in the documents | Format 1: no read of `payloads`. Format 2: only the statement that follows the references |
| `test_index.py::test_float32_sidecar_is_lossless` | `vectors.vec` is a reference in format 2 | Both, read as the product does; also checks the type of the column |
| `test_vector_cache.py::test_many_changes_are_stored_with_the_column` | The same | Both, through `bodies.resolved` |
| `test_write_path.py::test_batched_writes_store_what_row_by_row_writes_store` (4) | Its reference path indexes a patched row like a new one, which in format 2 logs unchanged vectors as changed | Both; for 2 `vector_changes` of the batched path must be a part of the reference's, all other tables equal |
| `test_write_path.py::test_a_patch_touches_only_the_index_of_its_attributes` | An upsert that sends a stored vector again writes its index entries again in format 2 (documented in the README) | Both, with the counts 0 and 0, or 1 and 2 |

**Changed files.** `reef/bodies.py`, `reef/api.py`, `README.md` (settings, sizing, Smaller documents), the five test files above, new `tests/test_default_body_format.py`.

**Tests run.** 20 test files, each with the setting unset, 1 and 2: 513 passed and 1 failed each time. The failure, `test_every_help_section_exists`, came from a help link of U4-B1 and is gone since that link was removed; that file and `test_audit.py` pass (63).

**Model.** `Bodies.lean` checks; `refine_bodies`: 3,003 documents, 3,000 texts, 450 stored, 278 written in format 2, no difference. The model does not cover which format a database has, and neither did it before; `test_default_body_format.py` tests it.

**Measurement.** `readwise.py`, vectors `[1536]f16`, shared machine, under the timing lock.

| | Before (format 1) | After (format 2) |
| --- | --- | --- |
| Database file per document, scale 0.05, `load,onboard`, 7,452 documents, 2 runs | 41.5 KB | 6.8 KB (target 11) |
| Import alone, scale 0.1, `load`, 4 runs each in turn on the same code | 518, 478, 548, 543 documents/s (mean 522) | 540, 512, 544, 512 (mean 527) |
| Import beside two chatting clients, scale 0.05, `onboard`, 2 runs | 535, 499 documents/s; 98 and 118 chats answered | 458, 388; 205 and 193 chats |

The rate of an import alone is the same. Beside chatting clients the import is 18 % slower. These clients ask again as soon as they have an answer, and they got about twice as many, which is the likely reason; it was not separated further.

**Left.** Hand-over 1. Of the four conditions in `docs/NEXT.md`, the first is met for the suite; the SDK comparison with format 2 belongs to the gate. Converting and restoring a database of several GB was not tried here, and whether a release that reads format 2 has shipped is for the lead to confirm.

## U4-B1. Audit log

State: done, except for the rows of the older `/v1` write (hand-over 2).

**Reproduced.** There was no such log. No failing run was recorded: `tests/test_audit.py` was written together with the module and first run with it in place.

**Design.** `reef/audit.py`. `REEF_AUDIT_LOG` is `0` (default), `1` or `required`; `REEF_AUDIT_LOG_BYTES` (100 MB) and `REEF_AUDIT_LOG_FILES` (10) rotate `DATABASE.audit.log`, mode 0600. One JSON line per request below `/v1/namespaces` and `/v2/namespaces` that carries a valid key: time, first 16 digits of the SHA-256 of the key, method, route template, namespace, status, rows affected, and for copies and branches the source namespace. It is written on a thread of its own before the answer goes out. Refusals with 403 are in it; 401 is not, since anyone could fill the log with those. No key, body, filter or unknown path is written; a name that is not a valid namespace name becomes null.

A line that cannot be written is counted, the server log says so once, and the next line that can be written is preceded by the number of missing ones. With `required` the answer is replaced by 503 and later requests are refused before they run. A write whose own line fails has been carried out by then; the message and the README say so.

**Changed files.** New `reef/audit.py` and `tests/test_audit.py`, `reef/api.py`, `compose.yaml`, `README.md` (settings, new section Audit log). `reef/access.py`, `reef/config.py` and `reef/layout.py` needed no change.

**Tests run.** `test_audit.py` (16), `test_reference_parity.py`, `test_switches_documented.py`, `test_no_comments.py`, the access and error files in the 20 above. `refine_access`: 0 differences. No model covers the log.

**Measurement.** `legora.py` at scale 0.1, `load,across`: with the log the answers have the same statuses and 102 lines were written; search over the matters of a lawyer p50 8.7 ms without and 7.7 with (noise). The server had no keyring, so the story's 26 writes to keyed namespaces got 400 in both runs. The story uses one admin key only, so a probe with two scoped keys on `legora-firm00-matter80000` was added in the scratch folder: the log names the key that read it (200) and the key of the other firm that was refused (403), each by the hash that `sha256sum` gives. 3,000 small queries, p50 of three runs: 3.48, 3.03, 2.86 ms without, 3.81, 3.01, 3.14 with. Writing one line takes 7 microseconds (20,000 lines).

**Limits.** The end of a background copy has no line. A deletion of a namespace has `rows` null. Lines are not flushed to the disk.

## Hand-over

1. `reef/store.py`, so that `python -m reef.export load` into a new file, and every other `Store(path)`, gets the same default. Until then such a new database is in format 1 and stays so. Tried on a copy: `test_default_body_format.py` and `test_body_format.py` pass (47); the rest of the suite was not run with it.
   - remove the three lines that read `bodies.FORMAT_VARIABLE` in `Store.__init__`;
   - `new = db.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] == 0`, then `if new:` before `PRAGMA auto_vacuum`;
   - after `bodies.install(db)`: `self.body_format = bodies.settled_format(db, new)`;
   - then in `create_app` the lines from `path = Path(...)` to `store.body_format = ...` become `store = Store(path or db_path(), exclusive=True)` again.
2. `reef/legacy.py`, `write`: take `request: Request` and set `request.state.rows = result["rows_affected"]`; then remove "and for writes to the older `/v1` endpoint" from the README.
3. `COMPATIBILITY.md`, entry `REEF_BODY_FORMAT=2` (P51): "Off by default" is no longer true for new databases. The same in `HANDOFF.md` row 5, `docs/NEXT.md`, `VERIFICATION.md` line 124 (11 failed) and the last points of `proofs/README-bodies.md`.
4. `docs/PLAN-USE-CASES.md` state table and the rows A199 to A215 and A282 of `docs/API-MAP.md`; a phase with two scoped keys in `benchmarks/use_cases/legora.py`.
5. For the owner: the list of answers has "4. On by default". This lane had the audit log as off by default and could not see which question number 4 was. If it was the audit log, change the last argument of `env_choice` in `AuditLog.from_env` and the README row.
