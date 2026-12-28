# U4 review: speed and rules

No product file was changed. New: `tests/test_u4_review_rules_and_speed_documents.py` (5 tests, all fail today).

## Speed

Before is a copy of ad39609, after is the working tree. Three runs each in turn under the timing lock, medians. Load average of the machine 1 to 3.

- atlassian, scale 0.1 (load, warm, updates, offboard): database 319.7 to 135.4 MB; load of the large tenant 1,210 to 1,424 documents/s; longest write of others during the removal 127, 465, 224 to 84, 67, 62 ms, p99 105 to 61 ms; removal 19.3, 15.7, 16.7 to 20.7, 16.7, 13.6 s. No timing is worse outside the spread of the runs.
- mem0, scale 0.1 (load, search, edit, mixed, cleanup): closed files 300 to 120 MB. Worse figures only in the mixed runs of 5 s, whose own spread is larger than the difference.
- notion, scale 0.05: file 47.5 to 23.3 MB, load 1,529 and 1,567 documents/s. **Edits beside readers are slower.** Second series (`load,mixed`, 3 runs), median edit in ms:

| Clients | before | after, format 2 | after, REEF_BODY_FORMAT=1 | before, REEF_BODY_FORMAT=2 |
| --- | --- | --- | --- | --- |
| 4 readers, 2 writers | 104 | 115 | 96 | 107 |
| 16 readers, 2 writers | 180 | 192 | 149 | 171 |
| 40 readers, 2 writers | 607 | 734 | 547 | 662 |

  In the first series after against before was +21, +17 and +14 %. On the same code format 2 costs 20 to 34 %, and no run of format 2 was as fast as one of format 1. Cause: an upsert that repeats a stored vector writes its index entries again in format 2. A shorter run (4 readers, 2 writers, 8 s): 9 to 15 % slower with repeated vectors, 1 to 9 % with new ones.
- Audit log: small queries, 1 client, p50 3.01, 2.99, 2.85 ms without, 3.18, 3.37, 3.16 with; 8 clients 50.5, 46.1, 45.6 and 51.5, 52.9, 51.9 ms. So 5 to 13 %, below the limit of 15 %. `required` is not slower than `1`.

## Rules

- Comments (test and a read of the diff), absolute paths, secrets, addresses, ruff, dead constants: nothing found in the changed or new files.
- compose.yaml, config and README agree on the settings; test_switches_documented passes.
- Models: TLC gives the 210,066 and 11,621 states of the README; refine_namespace_drop passes with another seed (77, 100 histories, 172 power failures).
- Changed tests: the format 1 half is as strict as before in all of them. The format 2 half of test_batched_writes_store_what_row_by_row_writes_store accepts a log that lacks changes: with the first key of each log entry list left out in format 2, all 53 tests of the file pass. test_vector_cache and test_differential_modes do find that fault.
- Real embeddings: the search, scan, hook, grow and large results in the kept output match the plan. The rows for 64 and 128 probes and the bullet about 8 of 89 clusters come from a scratch script whose output was not kept, and the plan names only the script in the repository. That script's own cut-off run of 64 gave p50 694 ms for its first 60 searches in the server log, against 630 in the plan. The copies are named synthetic everywhere.
- Documents that are out of step: see the new test file and the findings.
- `audit.py` has no row in the table "Coverage of every module" of VERIFICATION.md.
