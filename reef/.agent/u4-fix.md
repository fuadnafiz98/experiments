# U4 fix: findings of the two reviews and open hand-overs

All eleven review tests failed on the code as handed over. The review files are renamed: `test_audit_faults.py`, `test_body_format_lasts.py`, `test_documents_match_the_code.py`. No review test was removed.

## Hand-overs merged

- `reef/store.py`: `Store.__init__` settles the format, before the tables exist; `create_app` opens the store in one line again.
- `reef/legacy.py`: a `/v1` write leaves its row count for the audit log. New test in `test_audit.py`.
- Documents: README (removal time, audit log, embedding through OpenRouter, probing against memory), COMPATIBILITY, HANDOFF, VERIFICATION, NEXT, `proofs/README-bodies.md`, API-MAP.
- `benchmarks/use_cases/legora.py`: phase `walls` with two scoped keys. Run at scale 0.1: inside 200, outside 403, the log says the same for both keys.
- Not merged, a choice for the lead: the rest length of a removal (`REST_SHARE`), and the trial of the probes in `reef/ann.py`, `_tried` (accepts on the mean, so one question can miss all its rows).

## Findings

1. Older audit files deleted when the rename fails: fixed. The full file becomes `.0` first; the older ones move only after that. A stop in between leaves `.0`, and the next rotation goes on from there (new test).
2. Lines lost after a failed rename: fixed. The file goes on growing, the server log says so once, and rotation works again when the rename does (new test).
3. Write without a line after a cancelled request: fixed. The middleware also catches `CancelledError`, and the line is written on the log's thread even if the caller is cancelled again. Status 500. The README no longer promises more than that: a kill between commit and line leaves a write without a line.
4. `export load` in format 1: fixed by the first hand-over.
5. First start that ends early: fixed. The mark is set before the first table. The test now stops the start at three places.
6. `reef.rewrite --body-format 2` without a vector: fixed, a finished run marks the database.
7. Number of missing lines forgotten at a restart: left in memory, as a full disk has no place for it. README says so, and a server that stops logs the number.
8. Slower page edits: mostly fixed. An upsert that repeats a stored vector now leaves its index entries. `ivf.repeated` compares before the old document goes. See the measurement.
9. Conditions for the default: see the section below.
10. to 13. Documents: fixed.
14. Figures from a script without output: see the section below.
15. Weak half of a changed test: fixed. The test now demands equal logs in both formats again, and compares the log with the vectors that really changed. The original test compared two paths that share `_log`, so it was blind to that fault in format 1 too. With the reviewer's fault planted all 8 cases fail.

## Found on the way

- A patch in a namespace without vectors looked for vector references once the database was marked. Removed.
- `scripts/refine_bodies.py` took format 1 from the old default and stopped with an error; it now asks for it.
- Tests that set `store.body_format` after opening worked on a marked database, which a format 1 database is not. They now open it with `conftest.open_store`. The format 1 twin of `tests/differential.py` too.

## Measurement of finding 8

`edits.py` of the review, 2 writers, median edit in ms, shared machine, under the timing lock.

| Readers | Format 1 | Format 2 | Difference | Before the fix |
| --- | --- | --- | --- | --- |
| 4, stored vectors sent again | 87.5, 88.1 | 93.3, 93.9 | 7 and 7 % | 16 and 12 % |
| 4, new vectors | 98.7, 100.5 | 109.1, 103.7 | 11 and 3 % | 1 to 9 % |
| 16, sent again | 152.7, 155.6 | 162.1, 162.5 | 6 and 4 % | 29 % (review, other run length) |
| 40, sent again, about 25 edits a run | 542, 579 | 667, 616 | 23 and 6 % | 34 % (the same) |

Answers per second with 4 readers: 27.5 and 27.6 in format 1, 30.3 and 29.4 in format 2.

## Finding 9: the conditions for the default

1. Tests adapted; the whole suite and the SDK comparison with format 2 are for the gate. New databases have format 2 now, so the normal run covers it; format 1 needs `REEF_BODY_FORMAT=1`.
2. Not met. No tag exists, and `e6b11c4`, which brought the format, is in `merge-master` but not in `master` or `origin/master`. The owner has to accept that or ship first. NEXT.md says so.
3. Met. 60,000 documents, 1,536 dimensions: 2,355 MB in format 1; to format 2 in 172 s, 593 MB; back in 54 s, 2,471 MB. Backup restored in each format. The same rows for 90 queries (vector, vector with filter, BM25) in all five states, index check 0 problems. Times on a busy machine.
4. Eight replays instead of task 7.

## Finding 14: figures of the real embeddings

Repeated instead of marked. `real_embeddings.py` has a new option `--unfiltered` for `large`. On a copy of commit ad39609, database written again from the seed: default 0.970, 64 probes 0.9933 (worst 0.8) at 666 ms, 128 probes 0.9983 (0.9) at 1,301 ms; 8 of 89 clusters 0.8583, hit@10 0.867. The recalls are those of the plan; the times were 6 and 13 % higher and replace the old ones. The table says now that a p99 rests on 60 searches.

## API-MAP

A199, A200, A211 to A214 and A282 are partial instead of missing; A201, A207, A208, A215 and A218 stay missing with a new text. Counts by script: 1,436 done, 210 partial, 36 missing, 165 not applicable of 1,847. The section of gaps names each of the 246 open rows and no other (it said 247 before, which was already wrong).

## Existing tests whose expectation changed

- `test_write_path.py`: the two tests that U4-A1 had loosened for format 2 are strict again.
- `test_default_body_format.py`: two tests make their old database with `REEF_BODY_FORMAT=1` instead of removing the mark by hand; same expectation.
- `test_documents_match_the_code.py`: the table of coverage need not name the empty `__init__.py`, which VERIFICATION.md mentions below the table.
- Test helpers only: the five files with both formats open the database in the format.

## Open

- The audit log is off by default, as the plan says. The owner's answers contain "4. On by default", and no list of the eight questions is in the repository. If it meant this log: `AuditLog.from_env`, the README row, the module docstring, `test_the_log_is_off_by_default`.
- The removal of a large namespace misses both targets, see u4-delete.md.
- Format 2 still costs 4 to 7 % per edit, and more in some runs with 40 readers.
