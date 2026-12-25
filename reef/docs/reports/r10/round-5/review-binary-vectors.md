# Review of binary vector storage (commit e6b11c4)

Independent adversarial review. Findings are open unless a later commit says otherwise.

Review A, binary vector storage (HEAD e6b11c4): no wrong answer, data loss or crash found in priorities 1-4; the only product finding is a schema change with the setting unset (priority 5). Finished in about 14 of the 30 minutes.

Scratch scripts are in scratch/round5/reviewA/ (called S/ below); the log is .agent/round-5-review-A.md.

**Findings**

1. **A-1, undeclared change.** With `REEF_BODY_FORMAT` unset, the database schema differs from a43544c.
   - A new database has `payloads(pid, size, body)`; an old one gets `size` appended by ALTER.
   - Triggers `size_insert`, `size_delete`, `build_insert` and `build_delete` are rewritten to `coalesce(size,length(body))`.
   - This happens on merely opening an old database read-write, with no write requested (`bodies.install`, reef/bodies.py:396-407, called at reef/store.py:624).
   - README "Smaller documents" (README.md:255-270) does not mention it; only docs/IMPROVEMENT-PLAN.md:747 does.
   - Everything else is equal: 500 answers, dumps, verifier, and every table row by row apart from times and random stamps. `size` is NULL everywhere; the file is 302 pages against 300.
   - Release 08db7a8 and a43544c still read and write such a database. A read-only open leaves the file byte-identical.
   - Evidence: S/drive.py, S/cmp.py, S/ro.py, a43full.db against newfull7.db.

2. **A-2, test gap.** The suite cannot gate format 2.
   - tests/differential.py and tests/test_differential*.py have no body-format mode; only tests/test_body_format.py sets the format (36 passed at HEAD).
   - `REEF_BODY_FORMAT=2 pytest tests/test_r9p_pages.py tests/test_warm_hint.py` gives 25 failed, 30 passed.
   - The two test_r9p_pages failures I opened (`test_parts_of_a_multi_query_share_rows_and_billing`, `test_deep_pages_parse_only_the_returned_documents`) compare billing with a length-of-body sum; the product billed the JSON-text size (5543 against 5009). The rest I did not open.
   - `test_warm_hint.py::test_a_run_loads_vectors_and_reads_index_pages_but_no_document` fails under 2; I did not open it. The name suggests the warm hint now reads documents.

3. **A-3, test gap.** No committed test uses a database written by a real earlier release or an external kill -9.
   - test_body_format.py:394 uses `make_old` to stand in for an old database; test_body_format.py:471 dies by `os._exit` at three fixed places.
   - My runs of both were clean (items 1 and 2 under "Checked clean"), but they live only in scratch.

4. **A-4, quality (documentation).** README.md:263 says of an earlier release on format 2 "its queries fail". Observed with 08db7a8 on a fully converted database (S/drive_soft.py, r6.db):
   - 274 queries answered 400 with `'utf-8' codec can't decode byte ...`, 173 answered 500, and 53 answered 200 with correct rows (billing differs in 4).
   - 3 of its 4 writes answered 200. Nothing stops an old release writing into a format-2 database, and the README does not warn of that.

5. **A-5, test gap.** A null or missing dense vector cannot be produced through the API, so that path in reef/bodies.py:113-116 has only the engineer's unit test.
   - The API answers 400 "Upserts require indexed vector attribute", "Dense vectors require ann=true" and "cannot patch vector attribute".
   - Legacy data holding null vectors was not exercised end to end.

**Checked clean**

1. **Release database opened by HEAD in default format** (S/gen.py, plan7r.json: 44 writes, 9 namespaces with branches, 500 queries).
   - Rows, verifier, dumps and 487 of 500 answers equal the release's own; the other 13 differ only in error wording and are identical at a43544c, so they predate P51.
   - A split run (release 25 writes, HEAD 19) equals a HEAD-only run.
   - The release then reads and writes the database again without difference.

2. **Conversion killed with kill -9** (S/killtest.sh, S/slowrw.py, 5 documents per step).
   - Ten random kills in each direction (1 to 2, and 2 to 1), then resume.
   - Midway (after kill 4) and at the end: 500 answers, dumps and verifier equal format 1. `user_version` is 2 during and 0 after going back.

3. **Format 2 against format 1 and the scan** (plan7.json from tests/differential.py generators: 3 worlds, 500 queries, two thirds vector).
   - Format 2 written new, converted, and converted back are byte-equal to format 1, billing included.
   - Under `REEF_INDEX=0` the two formats are fully equal.
   - Index against scan: rows equal in both formats (S/rows.py); only billing and performance differ, identically in format 1.

4. **Edge cases** (S/edge.py modes A-F, S/ivf.py, S/conc.py, S/del.py).
   - Dimension 1, f16 including subnormal and ±65504, -0.0, i8 bounds.
   - Encrypted namespace created, copied and branched.
   - Branch, copy, patch, delete and patch_by_filter on a half-converted database, with the server in format 1 or 2, then conversion back.
   - Trained IVF, a header over 256 bytes, a vector member before `id`, `upsert_columns`.
   - Rewrite looping 2 to 1 to 2 in a thread with its own Store during 120 write steps: all 845 recorded writes and answers, plus dumps and verifier, equal the run without conversion.
   - Rewrite right after a namespace delete with a surviving branch.

**Not checked**

- Differential modes pinned, extensions and interleaved in format 2.
- Restore of an incremental backup.
- Rewrite as a separate OS process beside a live server (threads with separate Store objects only).
- Corpora over 3,000 documents, and any timing: the 50k figures in P51.md predate `bodies.resolved` and were not repeated.
- The full test suite in either format.
