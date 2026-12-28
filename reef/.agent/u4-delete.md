# U4 delete: the miss of U2-A1

## Reproduced

Probe: the gate's probe of a delete beside one writer and one searching client (100,000 documents, 128 dimensions, 882 MB), with every SQLite call and every sync of a file timed. Unchanged code, 60 s of the removal, two runs: longest write of the other tenant 956 and 514 ms, longest `drop` step 544 and 509 ms, no 503, 1.5 of 6.5 million word entries removed in 60 s.

## Cause

1. A removal step writes one page of 4 KB for each entry that it deletes. Of 6.5 million `postings` rows 1.0 row goes per page written, measured in the middle of the removal. The rows are deleted in the order of the primary key (field, term, key), so all pages of the table go one after the other, but each row lies in another page of the second tree `postings_keys` (name, key). A step of 3,000 rows writes 12 MB of log. In 60 s: 10.5 GB of log and 2.2 GB of scattered pages in the database file.
2. The time in the long turns is the commit, and in the commit the sync of the log: 495 of 502 ms, 513 of 544 ms, 910 of 915 ms. The delete statements of a step take 30 to 40 ms and are not the outliers (p99 of one statement 11 ms).
3. The sync is slow because the device is. The checkpoint after each step writes thousands of scattered pages and syncs the database file: median 33 ms, up to 741 ms. A script without Reef and SQLite that writes scattered pages of 4 KB to a file of 900 MB shows the same: a 64 KB sync of another file takes 0.3 ms in the median and up to 270 to 1,570 ms at 10,000 pages per second or more. Sequential writing at 1,600 MB/s does not do this (7 ms at most), nor does cutting the log (23 ms at most).
4. Of less weight: a TRUNCATE checkpoint about every 3 s holds the write lock while it waits for readers (other writers waited 104 ms for it in one case of ten, 430 ms at worst).

The guess of the gate, a commit that copies the log, is not it: the removal copies the log itself, outside the write lock. That copying is what fills the device.

The test machine itself has stalls: with 100 pages per second written and nothing else of ours running, one 64 KB sync in 60 s took 180 ms while other engineers' tests ran.

Repeated later on a quiet machine: 3,000 scattered pages per second for 40 s, longest sync of another file 21 ms; 15,000 per second, 3 of 1,300 syncs over 80 ms, longest 504 ms.

## Design

- `builder._Windows`: the words (and the entries of `ordered` and `attrs`) go in windows of the first documents by key, 100,000 rows each, and in term order inside a window. The window is read outside the write lock as one JSON answer, and a step deletes with one statement for about 500 rows, because one statement for each row passes the interpreter lock to other threads each time (1.5 ms instead of 4 us for a row beside two busy threads). Measured: 2.4 to 2.8 rows for each page written to the log instead of 1.0, about 5 for each page of the database instead of 1.
- The steps commit with `synchronous=NORMAL` (`Store.transaction(durable=False)`), so a slow disk does not hold the write lock. The delete itself, which is acknowledged, stays at FULL. A power failure can undo only steps, and the next start repeats them.
- `Store.keep_log`: while a removal runs, it alone copies the log, every 4 steps; commits of clients do not. The log begins anew without the TRUNCATE checkpoint, which stays as the way out when the log reaches half of its limit.
- A step aims at 25 ms (40 before) and has a page cache of 16 MB; with 2 MB the pages of the second tree were written to the log several times in one step.
- While other namespaces are written to, the removal rests for 4 times its last step (at most 0.5 s), because the disk stalls all syncs if more scattered pages come than it takes. Alone, or when a client waits for the name, it does not rest.

Not chosen: hiding the second tree from SQLite and deleting page by page (the file is inconsistent between two steps); an order by document alone (1.3 to 1.6 rows for each page, and 1.6 times the time for a row); executemany (see above); windows of 200,000 rows (2.4 rows for each page).

## State: partly

The lock is no longer the cause of long waits, and the removal costs other writers much less. Both targets are missed: single writes still wait about 0.5 s, and the rows of a 100,000-document namespace are gone in 68 s without traffic and in 220 to 250 s with it.

## Measured

Whole removals of the 100,000-document namespace (882 MB). These runs last longer than 90 s, so they ran outside the timing lock, where work of others can disturb them. "Busy" is one writing and one searching client without pauses.

| Run | rows gone | writes answered | p50 | p99 | longest | over 250 ms | device writes/s |
| --- | --- | --- | --- | --- | --- | --- | --- |
| before, busy (1 run) | 241 s | 3,758 | 42 ms | 505 ms | 1,547 ms | 74 | 23,109 |
| after, busy, run 1 | 220 s | 8,298 | 13 ms | 51 ms | 420 ms | 10 | 7,607 |
| after, busy, run 2 | 250 s | 8,795 | 14 ms | 51 ms | 499 ms | 9 | 6,942 |
| no delete, busy, 240 s | - | 9,220 | 16 ms | 23 ms | 139 ms | 0 | 4,715 |
| after, no traffic | 68 s | - | - | - | - | - | 14,671 |

No 503 in any run. These runs had the final code except for the last copy at the end of a removal, which was changed afterwards from one passive checkpoint to `_copy_log`.

The rest between steps, 60 s from the start of the removal, under the timing lock. All runs with these rests are listed. Longest write of the other tenant in ms:

| Rest | runs | device writes/s | word entries removed in about 60 s |
| --- | --- | --- | --- |
| 4 times (chosen) | 982, 544, 501, 516; traced, on an earlier version, 334 | 7,900 to 8,400 | 1.7 to 2.0 million |
| 10 times | 289, 487, 136, 503; traced 511, 385 | 4,700 to 4,900 | 0.85 to 0.97 million |
| 20 times | traced 231, 512, 170 | 2,700 to 2,800 | 0.44 to 0.51 million |
| 40 times (at most 1 s) | 177, 196 | 2,000 | 0.25 million |
| unchanged code | 835 | 24,500 | 1.6 million |

The namespace has 6.2 million word entries. One whole removal with 10 times took 492 s with a longest write of 540 ms. So a longer rest makes the stalls rarer and not shorter, and only 40 times stayed under 250 ms, in two runs, which would need about 25 minutes. 4 was chosen after seeing these numbers: it takes as long as the old code. 10 doubles the time and does not reach the target either.

What is left in a long write, from the traces: the sync of the log in the commit of the client itself (490 of 503 ms), with no `drop` step in it. Drop steps held the lock for at most 52 ms in most runs, and once for 129 ms (rest 20 times). The control without a delete shows that the stalls belong to the removal and not to the machine alone.

`atlassian.py --scale 0.2 --phases load,offboard`, one run each: longest write of other tenants 135 ms before and 74 ms after, p99 106 and 61 ms; removal 29.8 s before and 35.8 s after, so a little slower at this size.

Removal alone in one process: 28,834 words per second before, 82,841 after.

## Bound for "rows gone"

The rest limits it. With other writers a step of 25 ms is followed by a rest of 100 ms, so a removal works for a fifth of the time at most: about 1.8 million entries a minute here, 4 minutes for this namespace. Without other writers, or when a client waits for the name, it does not rest: about 70 s.

## Tests and models

- New `tests/test_namespace_drop_pages.py`. Its first 9 tests failed before the change. No expectation of an existing test was changed.
- Run on the final code: this file, test_namespace_drop, test_group_commit, test_write_turns, test_worker_handover, test_no_comments, test_failed_builds (91 passed); test_durability, test_kill_background, test_storage_edges, test_vacuum_safety, test_background_faults, test_rewrite_deleted_namespace, test_incremental_backup, test_index_maintenance, test_crash, test_delete_route (124 passed). Not the whole suite.
- `tla/NamespaceDrop.tla`: new `disk`, `Copy`, `Stop`, `Crash`, `PowerFailure` and the invariant `OnlyRemovalsAreLost`. TLC: 210,066 and 11,621 distinct states, no error.
- `scripts/refine_namespace_drop.py`: 300 histories pass on the final code, and the graph equals that of TLC. Two planted faults are found: a delete that is answered before it is on the disk, and a window that is removed without a look at the record of the delete.

## Left

1. Longest write at most 250 ms in 3 runs: not reached. The scattered pages of the removal have to become fewer still, or go to the device more evenly. Ideas, not tried: a layout without the second tree for `postings`; one database file for each namespace, so that a delete unlinks a file.
2. Rows gone within a minute: not reached beside traffic, 68 s without.
3. A repeat of the "before" run over a whole removal (there is one), and a disk other than this virtual one.

## Hand-over

- README.md, row `DELETE /v2/namespaces/{name}`: "that took about four minutes, during which single writes of others waited up to 0.9 s" can become "that took about four minutes beside a constantly writing client, during which single writes of others waited up to 0.5 s (1 s in one run), and about 70 s without traffic".
- VERIFICATION.md, rows of `store.py`, `builder.py` and `maintenance.py`: NamespaceDrop now has power failures, for whole transactions. The row of `store.py` lists power loss as not covered; that stays true for everything but the removal.
- docs/PLAN-USE-CASES.md: this item is partly done.
- Operators: while a removal runs, commits of clients do not copy the log; the removal does.
- One of my own test runs was stopped with a search by process name instead of by id. It hit only my own processes.
