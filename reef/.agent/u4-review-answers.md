# U4 review: correctness and durability

No product file was changed. Failing tests: `tests/test_u4_review_answers_audit.py` (3) and `tests/test_u4_review_answers_format.py` (3). All six fail on the code as reviewed.

## Defects

1. `reef/audit.py` `_rotate`: if the rename of the current file fails (EBUSY for a file that is itself a mount, EPERM for one with `chattr +a`), the older files were already moved up. Each later request moves them again until all are deleted. Tests: `test_a_rename_that_fails_deletes_no_older_file`, `test_a_rename_that_fails_loses_no_line`. Tried with a failing `os.replace`, not with a real mount.
2. The same failure drops every later line although the file can be written; with `required` all data requests get 503. Fix for both: rename the current file aside first, and go on appending if that fails.
3. `AuditMiddleware.__call__` catches `Exception`, not `CancelledError`. A stop that exceeds `--timeout-graceful-shutdown` cancels the request; the write can still commit. Real server, 20,000 documents, grace of 1 s: all stored, client got 500, log empty (1 of 5 stop times between 6 and 8 s hit the window; in the others nothing was stored). Test: `test_a_write_whose_request_is_cancelled_by_a_stop_has_a_line`.
4. `python -m reef.export load` (any `Store(path)` without the server) writes format 1 into a database with format 2. Test: `test_a_load_keeps_the_format_of_the_database`. The hand-over of U4-A1 names only new databases; `load` refuses a missing file, so the existing one is the usual case. The change to `reef/store.py` proposed there should repair it (not tried here).
5. A process that ends between `Store(path)` and the note of the format leaves a database that counts as existing: format 1 for good. Test: `test_a_first_start_that_is_killed_leaves_a_new_database_new`.
6. `python -m reef.rewrite --body-format 2` does not mark a database without a document to convert, so the next start writes format 1, against the README. Test: `test_a_conversion_to_format_2_holds_without_a_vector_to_convert`.
7. The number of missing audit lines is in memory only, so a restart while the log cannot be written forgets it. No test: read in the code (`self.lost`).

## Checked without a defect

- Removal: 181 processes with a removal in steps beside a writer, 170 of them killed with kill -9 at a random call of a step, window, log copy or rest; half created the name again. After the restart no row of the old namespace, every index verified, integrity_check ok, branch and other namespace whole.
- Formats: 4 seeds, 4,600 random requests, to four servers: format 1, default, default with REEF_INDEX=0, and one converted in both directions between restarts. Upserts by row and column, base64, f32 and f16, patches, filter writes, conditions, copies, branches, deletes, export, searches; backup, restore and kill -9 of the default server. No difference (apart from billed bytes queried of the scan, which I left out). The namespaces were too small to train IVF.
- Audit log: 4,800 requests from 12 threads, about 30 % of them cut off by the client, a file of 5,000 bytes: 4,800 lines in 149 files, rows equal to the documents stored, no key and no content.

Not checked: power failure on a real disk, the measured times of U4-delete, SDK comparison, whole suite.
