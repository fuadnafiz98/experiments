# Baseline before Round 1

What Reef does today for the requests the improvement plan wants to change (package P01 of [`IMPROVEMENT-PLAN.md`](../../../IMPROVEMENT-PLAN.md)). The engine is that of commit `08db7a8`: since then only the empty set `index_settings.disabled` was added to it. "Finding" is a number of the application team's list, measured on a machine that also ran other work.

## Host and commands

- 4 vCPU Intel Xeon at 2.30 GHz (virtual machine), 16 GB of memory, Linux 6.18. Versions are in [`raw/versions.txt`](raw/versions.txt).
- `OPENBLAS_NUM_THREADS=1`. Nothing else ran. [`raw/load.txt`](raw/load.txt) has the load average and the idle share of the CPU over five seconds before every step: 96 to 100 % idle. (The load average still contains the step before.)
- 2026-12-23 22:07 to 2026-12-24 01:37 UTC. Client and server share the four cores.

```sh
docs/reports/r10/baseline/run.sh <work directory>             # everything, about 3 hours
docs/reports/r10/baseline/run.sh <work directory> sweep-full  # one step, after "seed"
python docs/reports/r10/baseline/table.py                     # the tables below, from raw/
```

`run.sh` names the exact command of each step. The steps were started in several groups, and `chat-full` is one round (three at small scale), because one round takes half an hour. `bm25_selective_word_in34` was added later and measured by itself. `admission` and `wal_overlap` were run directly after the script.

## Read this before using the numbers

- **The text analyzer of the corpus was chosen after a first attempt.** With Reef's default analyzer the scans of texts were about three times *faster* than the findings (`word_newest_in34` at full scale: 2.9 s against 9.9 s; `bm25_sentence_in34` 3.7 s against 10.5 s), while requests that read no text matched. With stemming and stop words most are 1.3 to 1.9 times slower than the findings, and the sentence without a filter matches (12 against 10 ms at small scale, 47 against 33 ms at full; 184 ms with the default). The analyzer the application uses was not looked up. The first attempt is in `raw/plain-analyzer/`. So a scan costs 43 microseconds per message without stemming and about 240 with it.
- Words, people and texts are synthetic. The findings on arrays, `NotContains` and two sort keys were measured on a namespace of threads with fewer than half as many rows; here they run on the messages.
- A "503" ended at the 30 s time limit. Its true time is unknown, and its ratio is a lower bound.
- With four or more clients at full scale a cell of the sweep holds only 4 to 8 answers. Small differences there mean nothing: the same cell at small scale gave 3.4 and 5.1 answers per second in two runs.

## Result

- **Finding 1 reproduces on an idle host.** With the default limit, four clients get 0.66 answers per second where one gets 24.3 (2.7 %) at full scale, and 3.4 against 134 (2.5 %) at small scale. That is far below the quarter at which the plan would have stopped. 40 answers cost 223 voluntary context switches with one client and 6.9 million with four (small: 179 and 1.39 million; the finding says 211 and 1.36 million).
- **Within a factor of two** are all rows of findings 1, 2, 3, 4, 6, 7, 9, 10, 14 and 15 at full scale except four: `bm25_word_all_matches` is 3.0 times slower than the finding, and `bm25_selective_word_in34` (0.41), `ann_10` (0.49) and the search after five abandoned requests (2.7 against 6.0 s, 0.45) are faster. Outside that list, `bm25_fuzzy_in34` (finding 11) is 2.7 times slower, and `fuzzy_filter` (finding 8) sits at 2.0.
- **The floor of a scan is 0.92 s** at full scale: `scan_floor` reads every message for a filter that costs almost nothing.

## Shapes: one client

p50 as the client sees it; today is the median over rounds. The ratio is today divided by the finding.

| Shape | Finding | small finding, ms | small today, ms | ratio | full finding, ms | full today, ms | ratio |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `newest_in34` | 1 | 10 | 6.77 | 0.68 | 46 | 38.5 | 0.84 |
| `bm25_word` | 1 |  | 4.45 |  | 17 | 18.4 | 1.08 |
| `bm25_word_in34` | none |  | 16.2 |  |  | 19,069 |  |
| `bm25_selective_word_in34` | 1 | 14 | 5.56 | 0.40 | 58 | 23.6 | 0.41 |
| `bm25_word_all_matches` | 4 | 10 | 18.9 | 1.89 | 72 | 216 | 3.01 |
| `bm25_sentence` | 2 | 10 | 11.9 | 1.19 | 33 | 47.1 | 1.43 |
| `bm25_sentence_in34` | 2 | 1,100 | 1,862 | 1.69 | 10,500 | 19,017 | 1.81 |
| `bm25_two_common_in34` | 2 | 23 | 24.9 | 1.08 | 10,800 | 19,055 | 1.76 |
| `bm25_single_eq` | 3 |  | 6.27 |  | 40 | 24.9 | 0.62 |
| `bm25_and_single_eq` | 3 |  | 6.31 |  | 10,000 | 18,559 | 1.86 |
| `bm25_and_two_eq` | 3 |  | 3.96 |  | 10,000 | 18,560 | 1.86 |
| `word_newest_in34` | 4 | 1,000 | 1,585 | 1.59 | 9,900 | 16,127 | 1.63 |
| `word_rare_newest_in34` | 4 | 1,100 | 1,591 | 1.45 | 10,300 | 16,016 | 1.55 |
| `phrase_newest_in34` | 4 | 1,100 | 1,597 | 1.45 | 11,200 | 16,084 | 1.44 |
| `word_count_in34` | 4 | 1,000 | 1,594 | 1.59 | 16,900 | 16,192 | 0.96 |
| `word_count_per_channel` | 4 | 1,000 | 1,590 | 1.59 | 9,800 | 16,323 | 1.67 |
| `word_count_distinct` | 4 | 1,200 | 1,589 | 1.32 | 10,900 | 16,131 | 1.48 |
| `bm25_prefix` | 8 | 1,050 | 1,851 | 1.76 | 10,400 | 19,030 | 1.83 |
| `fuzzy_filter` | 8 | 170 | 310 | 1.82 | 1,600 | 3,200 | 2.00 |
| `scan_floor` | none |  | 78.5 |  |  | 921 |  |
| `bm25_highlight` | 9 | 1,100 | 1,855 | 1.69 | 10,200 | 18,732 | 1.84 |
| `bm25_per_thread` | 10 | 1,100 | 1,845 | 1.68 | 10,400 | 18,870 | 1.81 |
| `bm25_decay_in34` | 11 | 1,300 | 1,867 | 1.44 | 15,400 | 19,402 | 1.26 |
| `bm25_boost_in34` | 11 | 1,200 | 1,874 | 1.56 | 15,000 | 19,245 | 1.28 |
| `bm25_phrase_boost_in34` | 11 | 2,400 | 3,361 | 1.40 | 26,300 | 30,035 (503) | 1.14 |
| `bm25_fuzzy_in34` | 11 | 1,100 | 2,090 | 1.90 | 7,800 | 21,136 | 2.71 |
| `multi_four_counts` | 12 | 4,200 | 6,186 | 1.47 | 30,000 | 30,033 (503) | 1.00 |
| `group_person_in34` | 14 | 48 | 40 | 0.83 | 406 | 383 | 0.94 |
| `group_person_month_in34` | 14 | 68 | 51.5 | 0.76 | 548 | 478 | 0.87 |
| `group_day_in34` | 14 | 111 | 69.6 | 0.63 | 830 | 667 | 0.80 |
| `count_distinct_in34` | 14 | 54 | 34 | 0.63 | 510 | 324 | 0.64 |
| `group_array_in34` | 14 | 54 | 102 | 1.88 | 722 | 1,030 | 1.43 |
| `newest_notcontains` | 14 | 57 | 96.4 | 1.69 | 614 | 1,048 | 1.71 |
| `order_two_keys` | 14 | 122 | 87.6 | 0.72 | 812 | 944 | 1.16 |
| `ann_10` | 6 | 76 | 41.3 | 0.54 | 773 | 378 | 0.49 |
| `ann_10_in34` | 6 | 79 | 71.9 | 0.91 | 635 | 431 | 0.68 |
| `ann_100_in34` | 6 | 126 | 90.9 | 0.72 |  | 454 |  |
| `ann_100_ties` | 6 | 640 | 518 | 0.81 | 695 | 408 | 0.59 |
| `ann_20_one_channel` | 6 | 38 | 61.3 | 1.61 | 970 | 490 | 0.51 |

## Overlapping requests

A limit is `REEF_MAX_CONCURRENT_QUERIES`; 8 is the default. Brackets hold 429 answers and requests that ended at the time limit.

small: answers per second (429 answers, other errors in brackets)

| Shape | Clients | limit 1 | limit 2 | limit 4 | limit 8 | p50 ms at 8 | voluntary switches per 40 answers at 8 | finding, per second |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `newest_in34` | 1 | 127 | 124 | 123 | 134 | 7.27 | 179 | 101 |
| `newest_in34` | 2 | 112 | 31.1 | 30 | 30.9 | 64.7 | 119,228 | 28 |
| `newest_in34` | 4 | 111 | 27.4 | 3.63 | 3.38 | 1,267 | 1,388,231 | 2.9 |
| `newest_in34` | 8 | 109 | 24.8 (4, 0) | 3.25 (18, 0) | 2.56 | 3,082 | 1,851,305 | 2.9 |
| `bm25_word` | 1 | 185 | 191 | 180 | 182 | 4.87 | 181 |  |
| `bm25_word` | 2 | 158 | 137 | 133 | 134 | 13.8 | 6,328 |  |
| `bm25_word` | 4 | 158 | 103 | 21.2 | 19.3 | 208 | 219,503 |  |
| `bm25_word` | 8 | 148 | 95.8 | 19.6 | 13.7 | 578 | 346,612 |  |
| `bm25_sentence_in34` | 1 | 0.524 | 0.512 | 0.499 | 0.515 | 1,962 | 5,987 |  |
| `bm25_sentence_in34` | 2 | 0.525 (6, 0) | 0.173 | 0.174 | 0.174 | 11,504 | 9,141,240 |  |
| `bm25_sentence_in34` | 4 | 0.507 (18, 0) | 0.176 (12, 0) | 0 (0, 4) | 0 (0, 4) |  |  |  |
| `bm25_sentence_in34` | 8 | 0.493 (42, 0) | 0.172 (36, 0) | 0 (24, 4) | 0 (0, 8) |  |  |  |
| `group_person_in34` | 1 | 21.4 | 22.1 | 23.1 | 22.2 | 43.6 | 237 |  |
| `group_person_in34` | 2 | 21.8 | 6.36 | 6.59 | 6.55 | 308 | 523,799 |  |
| `group_person_in34` | 4 | 22 | 6.16 (2, 0) | 0.915 | 1.18 | 4,465 | 3,896,394 |  |
| `group_person_in34` | 8 | 21.6 (6, 0) | 6.05 (20, 0) | 0.874 (22, 0) | 0.733 | 10,799 | 6,889,305 |  |
| `ann_10` | 1 | 20.3 | 19.4 | 20.9 | 22.8 | 43 | 238 |  |
| `ann_10` | 2 | 19.2 | 15.7 | 16.3 | 15.9 | 117 | 125,048 |  |
| `ann_10` | 4 | 18.5 | 16.5 | 3.08 | 2.8 | 1,386 | 1,639,300 |  |
| `ann_10` | 8 | 18.3 (9, 0) | 15.1 (4, 0) | 3.35 (20, 0) | 2.58 | 3,230 | 2,007,278 |  |

full: answers per second (429 answers, other errors in brackets)

| Shape | Clients | limit 1 | limit 2 | limit 4 | limit 8 | p50 ms at 8 | voluntary switches per 40 answers at 8 | finding, per second |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `newest_in34` | 1 | 22.7 | 24.1 | 24.3 | 24.3 | 40.6 | 223 | 21 |
| `newest_in34` | 2 | 22.2 | 4.88 | 4.96 | 4.91 | 410 | 801,240 | 3.5 |
| `newest_in34` | 4 | 21.4 | 4.65 (3, 0) | 0.698 | 0.664 | 6,011 | 6,932,840 | 0.4 |
| `newest_in34` | 8 | 22.4 (5, 0) | 4.86 (22, 0) | 0.667 (24, 0) | 0.448 | 17,836 | 11,771,130 | 0.3 |
| `bm25_word` | 1 | 41.5 | 40.2 | 41.6 | 42.1 | 20.7 | 210 |  |
| `bm25_word` | 2 | 38 | 24.8 | 23.9 | 24 | 77.5 | 81,851 |  |
| `bm25_word` | 4 | 38.7 | 20.2 | 4.48 | 3.88 | 1,029 | 1,074,050 |  |
| `bm25_word` | 8 | 36.2 (1, 0) | 21.1 (5, 0) | 4.1 (20, 0) | 2.71 | 3,084 | 1,864,631 |  |
| `bm25_sentence_in34` | 1 | 0.052 | 0.053 | 0.053 | 0.05 | 19,904 | 60,920 |  |
| `bm25_sentence_in34` | 2 | 0.051 (6, 0) | 0 (0, 2) | 0 (0, 2) | 0 (0, 2) |  |  |  |
| `bm25_sentence_in34` | 4 | 0.052 (18, 0) | 0 (12, 2) | 0 (0, 4) | 0 (0, 4) |  |  |  |
| `bm25_sentence_in34` | 8 | 0.052 (42, 0) | 0 (36, 2) | 0 (24, 4) | 0 (0, 8) |  |  |  |
| `group_person_in34` | 1 | 2.4 | 2.37 | 2.4 | 2.33 | 431 | 973 |  |
| `group_person_in34` | 2 | 2.46 | 0.812 | 0.81 | 0.902 | 2,508 | 3,121,664 |  |
| `group_person_in34` | 4 | 2.41 (9, 0) | 0.77 (10, 0) | 0.153 | 0.138 | 28,441 | 31,268,250 |  |
| `group_person_in34` | 8 | 2.37 (34, 0) | 0.767 (34, 0) | 0.149 (24, 0) | 0 (0, 8) |  |  |  |
| `ann_10` | 1 | 2.22 | 2.1 | 2.55 | 2.19 | 446 | 600 |  |
| `ann_10` | 2 | 2.4 | 1.68 | 2.09 | 1.91 | 1,046 | 937,076 |  |
| `ann_10` | 4 | 2.3 (11, 0) | 1.86 (10, 0) | 0.477 | 0.43 | 9,240 | 9,874,650 |  |
| `ann_10` | 8 | 2.29 (35, 0) | 1.88 (31, 0) | 0.453 (24, 0) | 0.278 | 28,687 | 17,980,505 |  |

### Interpreter switch interval

The default limit of 8 and `sys.setswitchinterval`; Python's default is 0.005.

small: answers per second by switch interval in seconds

| Shape | Clients | 0.005 | 0.001 | 0.0001 | 0.00001 |
| --- | --- | --- | --- | --- | --- |
| `newest_in34` | 1 | 131 | 124 | 125 | 132 |
| `newest_in34` | 4 | 5.05 | 5.26 | 5.59 | 6.09 |
| `bm25_word` | 1 | 194 | 182 | 186 | 201 |
| `bm25_word` | 4 | 28.5 | 27.9 | 30.5 | 30 |
| `group_person_in34` | 1 | 22.7 | 22.3 | 22.5 | 22.8 |
| `group_person_in34` | 4 | 1.3 | 1.4 | 1.85 | 1.72 |
| `ann_10` | 1 | 22.2 | 23.1 | 21.8 | 20.5 |
| `ann_10` | 4 | 4.38 | 3.97 | 5.08 | 5.4 |

full: answers per second by switch interval in seconds

| Shape | Clients | 0.005 | 0.001 | 0.0001 | 0.00001 |
| --- | --- | --- | --- | --- | --- |
| `newest_in34` | 1 | 23.9 | 23.7 | 23.1 | 23.6 |
| `newest_in34` | 4 | 0.662 | 0.664 | 0.742 | 0.776 |
| `bm25_word` | 1 | 43 | 45.5 | 42.8 | 43.7 |
| `bm25_word` | 4 | 4 | 3.82 | 4.4 | 4.1 |
| `group_person_in34` | 1 | 2.35 | 2.39 | 2.42 | 2.41 |
| `group_person_in34` | 4 | 0.137 | 0.146 | 0.162 | 0.165 |
| `ann_10` | 1 | 2.28 | 2.29 | 2.29 | 2.55 |
| `ann_10` | 4 | 0.431 | 0.436 | 0.535 | 0.565 |

### Requests whose client left

One-word BM25, alone and 50 ms after n clients sent `word_count_in34`, when they have just closed their connections. Median of 5.

| Scale | Abandoned | Alone, ms | After, ms | Server busy afterwards, s |
| --- | --- | --- | --- | --- |
| small | 1 | 5.6 | 28.19 | 1.8 |
| small | 5 | 5.28 | 310.22 | 30.3 |
| full | 1 | 21.97 | 213.5 | 16.8 |
| full | 5 | 19.92 | 2717.65 | 27.9 |

## Writes

The first four edits run while another client posts one row every 100 ms to a second namespace. "Searching" is a client that repeats `bm25_sentence`. "Scan" reads and decodes every row inside the lock. The last column counts posts that failed with 503 after 15 s. The findings mixed searching and not searching; finding 15 says about 1,000 rows per second without and 169 with a search at full scale, 348 with one at small scale.

small: seconds, median of 3

| Edit | Rows | Searching | Finding | Request | Lock held | Scan | Index | of it text | Commit | Slowest post | Failed posts, all repeats |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `delete_channel` | 436 | no | 1.5 | 1.04 | 1.02 | 0.824 | 0.047 | 0.023 | 0.064 | 0.951 | 0 |
| `delete_channel` | 436 | yes | 1.5 | 1.76 | 1.75 | 1.24 | 0.337 | 0.203 | 0.026 | 1.89 | 0 |
| `patch_channel` | 436 | no | 2.8 | 1.32 | 1.31 | 0.819 | 0.235 | 0.181 | 0.054 | 1.35 | 0 |
| `patch_channel` | 436 | yes | 2.8 | 2.89 | 2.88 | 1.28 | 1.22 | 0.865 | 0.025 | 2.95 | 0 |
| `delete_older` | 3375 | no | 3.5 | 1.42 | 1.37 | 0.814 | 0.256 | 0.136 | 0.117 | 1.35 | 0 |
| `delete_older` | 3375 | yes | 3.5 | 3.96 | 3.86 | 1.26 | 1.89 | 0.95 | 0.062 | 3.95 | 0 |
| `ascii_folding` | 6750 | no | 5.6 | 3.23 | 3.22 | 0 | 3.2 | 3.2 | 0.016 | 3.25 | 0 |
| `ascii_folding` | 6750 | yes | 5.6 | 12.2 | 12.2 | 0 | 12.2 | 12.2 | 0.009 | 12.3 | 0 |

batches, without a search: 601 rows per second
batches, with a search: 241 rows per second

full: seconds, median of 3

| Edit | Rows | Searching | Finding | Request | Lock held | Scan | Index | of it text | Commit | Slowest post | Failed posts, all repeats |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `delete_channel` | 4250 | no | 12.3 | 10.9 | 10.6 | 8.88 | 0.595 | 0.309 | 0.329 | 10.5 | 0 |
| `delete_channel` | 4250 | yes | 12.3 | 16.6 | 16.1 | 12.6 | 2.14 | 1.02 | 0.19 | 15 | 3 |
| `patch_channel` | 4250 | no | 17 | 13.9 | 13.7 | 8.9 | 2.4 | 1.82 | 0.275 | 13.6 | 0 |
| `patch_channel` | 4250 | yes | 17 | 26.7 | 26.3 | 12.7 | 10.4 | 7.44 | 0.166 | 15 | 3 |
| `delete_older` | 33882 | no | 25 | 15.5 | 15.2 | 8.69 | 3.69 | 2.13 | 0.828 | 14.9 | 1 |
| `delete_older` | 33882 | yes | 25 | 33.4 | 32.5 | 12.2 | 15.7 | 8.11 | 0.549 | 15 | 6 |
| `ascii_folding` | 67764 | no | 44.6 | 36.4 | 36.4 | 0 | 36.3 | 36.3 | 0.134 | 15 | 6 |
| `ascii_folding` | 67764 | yes | 44.6 | 113 | 113 | 0 | 112 | 112 | 0.097 | 15 | 21 |

batches, without a search: 583 rows per second
batches, with a search: 282 rows per second

batches, interval 0.00001, searching False 562.1 rows per second
batches, interval 0.00001, searching True 311.8 rows per second
batches, interval 0.00001, searching False 577.5 rows per second
batches, interval 0.00001, searching True 317.7 rows per second
batches, interval 0.00001, searching False 576.3 rows per second
batches, interval 0.00001, searching True 321.5 rows per second

## Open questions of section 5

1. **Does the collapse reproduce on idle cores?** Yes, see above. All shapes collapse, `ann_10` too (2.2 to 0.43 per second at full scale).
2. **Is the row transfer the cause?** On this Python (3.12.3) and SQLite (3.45.1), without Reef, four threads that fetch 68,000 keys row by row do 0.6 reads per second together, one thread 54. The same keys as one JSON value: 256 with four threads, 190 with one.
3. **The limit on concurrent queries.** 1 removes the collapse for every shape: 21 to 23 answers per second of `newest_in34` at full scale with 1 to 8 clients, and at worst a fifth less in total (`bm25_word` at small scale, 185 to 148). The price is that others wait behind a long query, and after 0.8 s get a 429: beside a scan of 19 s nearly all of them do. A limit of 2 already loses four fifths (4.6 to 4.9).
4. **The switch interval.** 0.01 ms makes four clients 1.0 to 1.3 times as fast, not three times as in finding 1. For batch writes beside a search it gives 318 instead of 282 rows per second.
5. **The scan inside a filter write.** Alone, the scan is 8.9 of the 10.6 s under the lock when one channel is deleted, 8.9 of 13.7 s for the patch and 8.7 of 15.2 s for the older half. Moving it out of the lock leaves about 1.7, 4.8 and 6.5 s alone, and 3.5, 13.6 and 20 s beside a searching client, because index maintenance is 3.6 to 4.3 times slower there. (Differences of medians, not a measurement of a changed Reef.)
6. **Exact vector search by size.** Linear, 4.3 microseconds per vector of 384 dimensions and 5.4 per vector of 512. 200 ms is reached at about 46,000 and 37,000 vectors. At 67,764 vectors of 512 dimensions reading takes 124 ms, converting 79 ms and scoring 98 ms; from vectors already in memory, conversion and scoring take 120 ms.
7. **A new connection per request.** A pool of reused connections saves 0.4 to 0.8 ms per request: a third of a count, nothing measurable on requests above 35 ms. `PRAGMA mmap_size` of 1 GB alone helps only `ann_10` (8 %).
8. **Memory of a reader process.** 38 MiB of its own after importing Reef, 97 MiB after four queries including a vector search at full scale.
9. **Pinned namespaces in the locked responses.** None: neither `run.py` nor `shapes.py` pins one.

| Operation, p50 ms | today | mmap_1gb | pool | pool_and_mmap_1gb |
| --- | --- | --- | --- | --- |
| `count` | 2.21 | 2.3 | 1.4 | 1.44 |
| `ann` | 4.33 | 4.38 | 3.52 | 3.59 |
| `bm25` | 5.24 | 5.34 | 4.47 | 4.51 |
| `metadata` | 1.47 | 1.5 | 1.04 | 1.07 |
| `newest_in34` | 37.87 | 40.1 | 38.72 | 37.18 |
| `bm25_word` | 18.02 | 18.18 | 17.01 | 17.33 |
| `bm25_selective_word_in34` | 23.21 | 27.19 | 22.71 | 21.18 |
| `bm25_sentence` | 44.97 | 46.08 | 44.3 | 46.31 |
| `bm25_single_eq` | 24.07 | 24.95 | 22.39 | 22.62 |
| `group_person_in34` | 387.41 | 388.19 | 394.14 | 387.35 |
| `ann_10` | 357.67 | 330.64 | 363.62 | 324.89 |

| Vectors | Dimensions | First, ms | p50, ms | Microseconds per vector |
| --- | --- | --- | --- | --- |
| 10000 | 384 | 53.9 | 46.9 | 4.69 |
| 25000 | 384 | 130.8 | 107.1 | 4.28 |
| 50000 | 384 | 233.5 | 217.3 | 4.35 |
| 67764 | 384 | 305.5 | 302.9 | 4.47 |
| 100000 | 384 | 464.5 | 414.1 | 4.14 |
| 200000 | 384 | 894.7 | 848.4 | 4.24 |
| 400000 | 384 | 1653.3 | 1735.6 | 4.34 |
| 10000 | 512 | 60.5 | 58.5 | 5.85 |
| 25000 | 512 | 149.9 | 138.0 | 5.52 |
| 50000 | 512 | 283.8 | 274.4 | 5.49 |
| 67764 | 512 | 396.9 | 379.1 | 5.59 |
| 100000 | 512 | 569.8 | 543.6 | 5.44 |
| 200000 | 512 | 1067.1 | 1057.5 | 5.29 |
| 400000 | 512 | 2087.0 | 2130.5 | 5.33 |

| read | threads | reads_per_second | voluntary_switches_per_read |
| --- | --- | --- | --- |
| rows | 1 | 54.2 | 0.2 |
| rows | 2 | 9.5 | 14627.7 |
| rows | 4 | 0.6 | 210493.6 |
| one_value | 1 | 189.9 | 0.2 |
| one_value | 2 | 237.3 | 2.2 |
| one_value | 4 | 255.6 | 10.9 |

| Step | VmRSS, MiB | RssAnon, MiB |
| --- | --- | --- |
| python | 11.4 | 5.0 |
| reef imported | 65.4 | 37.7 |
| database opened | 65.9 | 37.7 |
| after newest_in34 | 70.2 | 42.1 |
| after bm25_word | 73.3 | 45.0 |
| after ann_10 | 123.1 | 94.2 |
| after word_count_in34 | 125.8 | 96.9 |

Parts of an exact search, in ms ([`raw/exact.json`](raw/exact.json)): read 123.7, convert 78.7, score 98.0; convert and score from memory 120.1.

## The existing benchmarks

- `raw/k6/`: five valid runs of `benchmarks.read_perf.run`, no dropped arrivals, 207 contract cases passed. Median p50, p95 and p99 in ms: count 4.3, 5.8, 6.8; ann 8.1, 11.3, 22.0; bm25 8.4, 11.3, 35.6; metadata 3.3, 4.1, 6.3; mixed 6.7, 9.9, 14.1.
- `raw/big-ingest.json`: 1,524 rows per second. `raw/harness-10k-384.json`, `raw/admission.json`, `raw/wal-overlap.json`: `benchmarks.run`, `admission` and `wal_overlap`.
- `benchmarks.contention` does not run: it looks for `reef.index._kmeans`, which is now in `reef/ivf.py`.
- `raw/big-shapes.json`, 50,000 documents of 384 dimensions:

| Shape | p50, ms | p95, ms |
| --- | --- | --- |
| `a_bm25_common` | 39.34 | 41.37 |
| `a_bm25_common_offset` | 45.14 | 47.65 |
| `a_bm25_common_limit_1000` | 74.5 | 81.0 |
| `bm25_mid_term` | 12.74 | 25.51 |
| `b_bm25_common_and_rare` | 45.32 | 49.24 |
| `c_bm25_selective_filter` | 6.46 | 7.53 |
| `c_bm25_broad_filter` | 26.68 | 28.48 |
| `g_ann` | 215.14 | 241.95 |
| `h_id_lookup` | 2.66 | 3.53 |
| `count_eq` | 8.37 | 11.3 |
| `count_range` | 5.09 | 5.73 |
| `count_and` | 25.66 | 29.05 |
| `group_all` | 5.78 | 6.78 |
| `group_eq` | 121.84 | 137.98 |
| `order_asc` | 4.41 | 5.49 |
| `order_desc` | 2.67 | 3.43 |
| `order_asc_eq` | 10.73 | 12.24 |
| `order_desc_eq` | 9.16 | 10.39 |
| `bm25_two_common` | 78.2 | 82.33 |
| `bm25_five_terms` | 144.76 | 155.0 |
| `hybrid_rrf` | 255.26 | 274.24 |
| `page_1000_vectors` | 452.11 | 482.99 |
| `page_1000_plain` | 305.51 | 349.54 |
| `invalid_limit` | 2.31 | 2.6 |
| `count_range_1` | 4.11 | 4.65 |
| `count_range_99` | 4.07 | 4.49 |
| `count_or` | 10.21 | 12.49 |
| `sum_range_1` | 11.88 | 12.73 |
| `sum_all` | 98.62 | 104.28 |
| `group_tag` | 7.13 | 8.41 |
| `group_range` | 150.84 | 158.99 |
| `group_sum` | 202.53 | 224.57 |
| `group_two` | 202.94 | 227.34 |
| `order_offset_1000` | 16.87 | 19.01 |
| `order_offset_9000` | 111.47 | 132.82 |
| `order_range` | 2.67 | 3.31 |
| `order_id_desc` | 2.67 | 2.9 |
| `order_limit_1000_vectors` | 247.25 | 259.98 |
| `bm25_two_offset_5000` | 114.2 | 142.14 |
| `bm25_one_offset_5000` | 97.76 | 128.36 |
| `bm25_two_limit_1000` | 94.7 | 101.51 |
| `bm25_two_offset_5000_eq` | 107.38 | 134.44 |
| `count_not` | 103.69 | 107.86 |
| `sum_not` | 158.12 | 170.59 |
| `order_not` | 353.77 | 382.29 |
| `order_rare` | 11.14 | 12.15 |
| `order_per` | 336.82 | 357.63 |
| `order_text` | 324.68 | 349.38 |
| `page_1000_vectors_gzip` | 509.81 | 541.11 |
| `page_1000_plain_gzip` | 320.0 | 359.09 |

## Not verified

The `docker-smoke` job and the manual trigger of `read-performance` in `.github/workflows/reef.yml` were written without a Docker engine. The YAML parses and the shell scripts pass `bash -n`; the job itself has never run.
