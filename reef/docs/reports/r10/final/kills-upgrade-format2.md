# Kills, upgrade and way back, and the suite with body format 2

25 December 2026, commit `f63121a`, compared with release `08db7a8`. All runs used exported copies of the trees on a shared machine with 4 cores, with `OPENBLAS_NUM_THREADS=1`. Nothing here is a speed measurement.

| Check | Result |
| --- | --- |
| Kills with signal 9 | **Pass.** 228 kills, no acknowledged write lost, no damaged database or index |
| Upgrade and way back, two seeds | **Pass.** No document and no returned row differs in any of the 16 comparisons of 1,000 queries |
| Suite with `REEF_BODY_FORMAT=2` | **11 failed**, 2,925 passed, 1 skipped, 12 subtests passed. 4 failures were known, 7 were not |
| Database of the release as a test fixture (A-3) | Proposed below, 4 tests pass. Not in the repository |

No failure points to a wrong answer. The 11 failing tests look at how documents are stored.

## 1. Kills

| Run | Kills | Result |
| --- | --- | --- |
| `REEF_DURABILITY_KILLS=100 REEF_DURABILITY_SEED=6312 pytest -s tests/test_durability.py` | 100 | 10,485 acknowledged writes, none lost; `reef.index check` clean after each kill |
| The same test with 40 kills and seed 92, on a server with body format 2 (see below) | 40 | 3,697 acknowledged writes, none lost |
| A server killed at a random moment of an index build, seed 77 (see below) | 60 | 58 kills fell into a running build, 2 came after its end; 2,301 acknowledged writes, none lost |
| `pytest tests/test_kill_background.py`, twice | 28 | pass: build, text options, training and drain, before and after a commit |
| `pytest tests/test_crash.py`, twice (with the line above and `tests/test_background_faults.py`: 35 passed each time) | 40 exits by `os._exit`, not counted as kills | pass |

**Kills during index builds.** No committed test kills a real server at a random moment of a build, so a scratch script did. The namespace had 12,000 documents. The script dropped the index and started the server. Four clients wrote until the kill, 0 to 1.2 seconds after the server first answered. The next start went on with the same build. After every kill the script ran `PRAGMA quick_check`, compared all documents and ran `reef.index check`. After every tenth kill a server finished the build, and the index was compared with the documents (6 times, no problem).

**`tests/test_durability.py` always tests format 1.** Its server gets no `REEF_*` variable of the caller, so `REEF_BODY_FORMAT=2 pytest` does not reach it. The 40 kills used a copy of the test with the variable in `SETTINGS`. Afterwards all 2,329 stored documents had format 2.

Killing a process does not test a power failure.

## 2. Upgrade and way back

I found no script of the Round 1 gate in the repository, so this is a new one with the same steps. It uses the worlds and requests of `tests/differential.py`: 4 worlds per seed, 62 and 65 writes, 1,000 queries over all 13 families, branches, one encrypted copy (seed 202), and f32, f16 and i8 vectors. Requests went through the application inside the process, not over a socket.

Steps, on one file per seed (101 and 202):

1. The release makes 60% of the writes and answers all queries.
2. The final commit opens the file, waits for background work and answers.
3. The final commit makes the next 20% of the writes and answers.
4. The release opens the file again and answers.
5. The release makes the last 20% of the writes and answers.
6. The final commit opens the file again and answers.

A second file, written by the release alone, is the control. The copy taken after step 1 was also opened by the release, which is the way back that the README supports.

| Compared, 1,000 answers each | Seed 101 | Seed 202 |
| --- | --- | --- |
| Release, then final commit (1 and 2) | 990 equal, 7 error texts, 3 billing | 982 equal, 16 error texts, 2 billing |
| Final commit, then release (3 and 4) | 988 equal, 9 error texts, 3 billing | 981 equal, 17 error texts, 2 billing |
| Release, then final commit again (5 and 6) | 984 equal, 12 error texts, 4 billing | 973 equal, 25 error texts, 2 billing |
| Control after 80% of the writes and final commit (3) | 988 equal, 9 error texts, 3 billing | 981 equal, 17 error texts, 2 billing |
| Control after all writes and final commit (6) | 984 equal, 12 error texts, 4 billing | 973 equal, 25 error texts, 2 billing |
| **Release after the final commit and control (4 and 5)** | **1,000 and 1,000 equal** | **1,000 and 1,000 equal** |
| **Release on the copy from before the upgrade (1)** | **1,000 equal** | **1,000 equal** |

* *Error texts*: the same status 400 with a more helpful message, for example the name of the attribute.
* *Billing*: the same rows. BM25 with a list, or with a single condition in `And`, is billed by the documents it read. [COMPATIBILITY.md](../../../../COMPATIBILITY.md) declares this (P12). All cases of steps 2, 4 and 6 have this shape.
* All documents were equal in every comparison, and the index verifier found nothing after any step.

Not covered: databases of real size, a kill during an upgrade, and a file with documents of format 2 opened by the release. The README forbids the last one.

## 3. The suite with `REEF_BODY_FORMAT=2`

The 96 test files in alphabetical order, odd and even ones in two processes at the same time, each on its own copy of the tree. All 2,937 collected tests ran.

| Half | Result |
| --- | --- |
| Odd files | 7 failed, 1,266 passed, 1 skipped (`REEF_SEQ_REPLAY` is not set), 12.5 minutes |
| Even files | 4 failed, 1,659 passed, 12 subtests passed, 11.6 minutes |

The same 11 tests pass in format 1. They also fail in format 2 on `e6b11c4` and `a65c5c5`, so no change after Round 5 broke them. The "4 known failures" in [NEXT.md](../../../NEXT.md) and [full-run.md](../round-5/full-run.md) are too few.

| Test | Known | Why it fails |
| --- | --- | --- |
| `test_r9p_pages.py::test_filtered_pages_leave_vectors_out_of_the_parse[uint]`, `[string]`, `[uuid]` | yes | Looks for the text `"vec":[` in the stored document; a binary vector is not stored as that text |
| `test_warm_hint.py::test_a_run_loads_vectors_and_reads_index_pages_but_no_document` | yes | Expects no read of `payloads`; in format 2 the vectors are only there |
| `test_index.py::test_float32_sidecar_is_lossless` | **new** | Decodes `vectors.vec` as bytes; in format 2 it holds the number of the document |
| `test_vector_cache.py::test_many_changes_are_stored_with_the_column` | **new** | Compares the cached vectors with the same column, which holds numbers |
| `test_write_path.py::test_batched_writes_store_what_row_by_row_writes_store[5-3]`, `[5-500]`, `[23-3]`, `[23-500]` | **new** | Only the table `vector_changes` differs: writing row by row also logs patched documents whose vector stayed the same |
| `test_write_path.py::test_a_patch_touches_only_the_index_of_its_attributes` | **new** | Expects no statement on `vectors` and `ivf` when a document is replaced with the same vector; format 2 makes 1 and 2 |

**Closer look at `test_batched_writes…`.** First failure: seed 23, step 1, a `patch_columns` of `rank` for six documents. I ran all 120 steps for each of the four cases without stopping at that table. Responses, all other tables and the index verifier agreed at every step. `vector_changes` differed in 111 steps with seed 5 and in 116 with seed 23. In the first difference of each case the extra rows were on the row-by-row side only. Those are vectors that did not change, so the batched path has no reason to log them.

**One cost to know.** Replacing a document with an equal vector writes its vector index entries again in format 2. In format 1 it does not. The answers are the same. I did not measure the cost.

All 11 look like expectations about format 1 that need a second version for format 2. That is a reading of the tests, not a fix that was tried.

## 4. Proposed fixture: a database written by the release (A-3)

Not added to the repository. The files are in the scratch directory of this check and must be copied from there before it is cleaned.

| File | Content |
| --- | --- |
| `tests/data/release-08db7a8.db.gz` | 91 KB packed, 377 KB unpacked. Written by the release's own code |
| `tests/data/release-08db7a8.json.gz` | 25 KB packed. 42 queries with the release's answers, without `billing` and `performance` |
| `tests/test_release_database.py` | The tests |
| `make_release_database.py` | Writes both data files; run it with the release tree in `PYTHONPATH` |

The database has three namespaces: `main` (87 documents after replacements, patches and deletes), `branch`, and `sealed`, an encrypted copy. It has text with stemming, vectors of all three types with trained clusters, a multi-vector and a sparse attribute. The key in the test is made up.

The four tests check that

1. a read-only open reads the documents and leaves the file unchanged, byte for byte;
2. every answer is the release's, right after opening and after the background work, and the index is consistent;
3. every answer is the release's with `REEF_INDEX=0`;
4. the answers stay the same after conversion to format 2 and back, and documents of format 2 can then be replaced, patched and deleted.

They pass with `REEF_BODY_FORMAT` 1 and 2 in a few seconds, and `ruff` is clean. Two changes to the product code were tried against them:

* Without the new column `size`, 2 of the 4 tests fail, as they should.
* Without the rewriting of triggers in `bodies.install`, all pass. For this file that code is not needed: the release has no `namespace_sizes.rev` either, and adding that column already replaces the two size triggers. A database written by a later commit, such as `a43544c`, would be needed to test it.

`.gitignore` excludes `*.db` but not `*.db.gz`.

## Not run

Everything asked for ran. Not part of it: a power failure, upgrades at real size, and an upgrade over HTTP with a real server process.
