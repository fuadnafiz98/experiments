# Final latency against the baseline

The [Round 0 baseline](../baseline/README.md) measured again on the tree of `cc8aa0f` (checked out at `8dd62b0`, which adds only `docs/NEXT.md`). Same script (`baseline/run.sh` and the modules it calls), same corpus sizes: 67,764 chat messages with 512 dimensions ("full") and 50,000 documents with 384 ("big"). 2026-12-25, 02:09 to 02:39 UTC. Raw results are in [`raw/`](raw/).

## Read this first

- **The host was not idle for the first half.** Until about 02:21 other work (a pytest run, a TypeScript build, a test with its own Reef server) used up to about two of the four cores. The first run of every shape fell into that time, at a load average of 1.5 to 6.8. It is shown, but not used for the verdict on the chat shapes.
- The chat shapes and the sweep were therefore run a second time on the quiet host. The second run is the column "Now".
- Every shape whose first run was more than 10 percent slower than the recorded baseline was run again in pairs: the baseline commit `51168a4` from a `git archive` copy, on databases that it seeded itself, against the current tree, in the order base, now, now, base, base, now. At most 3 s per shape and turn. Today's paired baseline agrees with the recorded one within about 13 percent.
- One round, as in the baseline at full scale. Differences of a few percent mean nothing.

## Slower than the baseline by more than 10 percent

Confirmed on the quiet host: `sum_range_1`, by 2.6 ms.

All shapes that were more than 10 percent slower in the first, disturbed run. The paired columns are medians of three. Load average 0.9 to 1.9 at the start of each turn. All values are p50 in ms.

| Shape | Corpus | Recorded baseline | First run, busy | Ratio | Second run, quiet | Paired: 51168a4 | Paired: now | Paired ratio | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `sum_range_1` | big | 11.9 | 20.6 | 1.74 |  | 11.8 | 14.4 | 1.22 | **slower** |
| `scan_floor` | chat | 921 | 1,100 | 1.19 | 934 | 872 | 950 | 1.09 | not confirmed |
| `group_array_in34` | chat | 1,030 | 1,704 | 1.65 | 1,073 | 1,058 | 1,147 | 1.08 | not confirmed |
| `order_range` | big | 2.67 | 3.00 | 1.12 |  | 2.60 | 2.78 | 1.07 | not confirmed |
| `order_offset_9000` | big | 111 | 178 | 1.60 |  | 116 | 124 | 1.07 | not confirmed |
| `order_text` | big | 325 | 487 | 1.50 |  | 366 | 389 | 1.06 | not confirmed |
| `order_offset_1000` | big | 16.9 | 25.1 | 1.49 |  | 17.0 | 17.8 | 1.04 | not confirmed |
| `order_limit_1000_vectors` | big | 247 | 390 | 1.58 |  | 256 | 262 | 1.02 | not confirmed |
| `count_or` | big | 10.2 | 14.2 | 1.39 |  | 10.2 | 10.3 | 1.01 | not confirmed |
| `order_rare` | big | 11.1 | 17.8 | 1.60 |  | 12.5 | 12.5 | 1.00 | not confirmed |
| `order_asc` | big | 4.41 | 6.14 | 1.39 |  | 4.29 | 4.30 | 1.00 | not confirmed |
| `count_range` | big | 5.09 | 6.38 | 1.25 |  | 4.90 | 4.91 | 1.00 | not confirmed |
| `bm25_single_eq` | chat | 24.9 | 34.9 | 1.40 | 23.3 | 24.5 | 24.5 | 1.00 | not confirmed |
| `bm25_two_offset_5000_eq` | big | 107 | 184 | 1.71 |  | 113 | 113 | 1.00 | not confirmed |
| `order_desc` | big | 2.67 | 3.17 | 1.19 |  | 2.48 | 2.47 | 1.00 | not confirmed |
| `c_bm25_selective_filter` | big | 6.46 | 7.78 | 1.20 |  | 6.06 | 5.99 | 0.99 | not confirmed |
| `h_id_lookup` | big | 2.66 | 3.11 | 1.17 |  | 2.73 | 2.58 | 0.95 | not confirmed |
| `bm25_selective_word_in34` | chat | 23.6 | 26.2 | 1.11 | 23.5 | 26.3 | 23.3 | 0.88 | not confirmed |
| `group_sum` | big | 203 | 315 | 1.56 |  | 208 | 181 | 0.87 | not confirmed |
| `bm25_two_offset_5000` | big | 114 | 155 | 1.36 |  | 119 | 102 | 0.86 | not confirmed |
| `bm25_one_offset_5000` | big | 97.8 | 130 | 1.33 |  | 100.0 | 85.0 | 0.85 | not confirmed |
| `group_day_in34` | chat | 667 | 850 | 1.28 | 540 | 685 | 545 | 0.80 | not confirmed |
| `sum_not` | big | 158 | 222 | 1.41 |  | 173 | 135 | 0.78 | not confirmed |
| `bm25_two_limit_1000` | big | 94.7 | 105 | 1.11 |  | 97.4 | 71.1 | 0.73 | not confirmed |
| `a_bm25_common` | big | 39.3 | 55.6 | 1.41 |  | 39.3 | 26.8 | 0.68 | not confirmed |

## Chat shapes, one client, full scale

p50. Load average 1.1 to 1.8 during "Now", 1.5 to 4.7 during the first run, 0.7 to 1.0 before the recorded baseline. "503" means that the baseline ended at its 30 s time limit, so the true ratio is smaller.

| Shape | Baseline, ms | Now, ms | Ratio | First run, busy host, ms | Target, ms | Target |
| --- | --- | --- | --- | --- | --- | --- |
| `newest_in34` | 38.5 | 4.40 | 0.11 | 6.26 | 15.0 | met |
| `bm25_word` | 18.4 | 16.4 | 0.89 | 20.2 | 150 | met |
| `bm25_word_in34` | 19,069 | 14.1 | 0.0007 | 15.8 | 150 | met |
| `bm25_word_all_matches` | 216 | 88.8 | 0.41 | 98.7 | 150 | met |
| `bm25_sentence` | 47.1 | 36.7 | 0.78 | 44.9 | 150 | met |
| `bm25_sentence_in34` | 19,017 | 44.8 | 0.0024 | 53.1 | 83.4 (100 and twice the unfiltered + 10) | met |
| `bm25_two_common_in34` | 19,055 | 18.6 | 0.0010 | 19.7 | 150 | met |
| `bm25_single_eq` | 24.9 | 23.3 | 0.94 | 34.9 |  | no target |
| `bm25_and_single_eq` | 18,559 | 25.8 | 0.0014 | 35.5 | 27.9 (1.2 x bare `Eq`) | met |
| `bm25_and_two_eq` | 18,560 | 42.9 | 0.0023 | 62.8 | 150 | met |
| `word_newest_in34` | 16,127 | 21.6 | 0.0013 | 27.2 | 100 | met |
| `word_rare_newest_in34` | 16,016 | 7.00 | 0.0004 | 9.98 | 20.0 | met |
| `phrase_newest_in34` | 16,084 | 36.7 | 0.0023 | 44.0 | 150 | met |
| `word_count_in34` | 16,192 | 15.2 | 0.0009 | 17.4 | 60.0 | met |
| `word_count_per_channel` | 16,323 | 27.3 | 0.0017 | 29.0 | 100 | met |
| `word_count_distinct` | 16,131 | 29.2 | 0.0018 | 35.6 | 100 | met |
| `bm25_prefix` | 19,030 | 3.15 | 0.0002 | 3.64 | 100 | met |
| `fuzzy_filter` | 3,200 | 828 | 0.26 | 1,116 | 700 | **missed** |
| `scan_floor` | 921 | 934 | 1.01 | 1,100 |  | no target |
| `bm25_highlight` | 18,732 | 18.2 | 0.0010 | 21.0 | 40.0 | met |
| `bm25_per_thread` | 18,870 | 17.5 | 0.0009 | 22.1 | 80.0 | met |
| `bm25_decay_in34` | 19,402 | 1,126 | 0.06 | 1,357 | 1,500 | met |
| `bm25_boost_in34` | 19,245 | 963 | 0.05 | 1,364 | 1,500 | met |
| `bm25_phrase_boost_in34` | 30,035 (503) | 997 | 0.03 | 1,475 | 2,000 | met |
| `bm25_fuzzy_in34` | 21,136 | 903 | 0.04 | 1,233 | 3,000 | met |
| `multi_four_counts` | 30,033 (503) | 53.4 | 0.0018 | 65.6 | 35.4 (1.3 x one part) | **missed** |
| `group_person_in34` | 383 | 59.6 | 0.16 | 64.2 | 100 | met |
| `group_person_month_in34` | 478 | 178 | 0.37 | 207 | 100 | **missed** |
| `group_day_in34` | 667 | 540 | 0.81 | 850 | 150 | **missed** |
| `count_distinct_in34` | 324 | 59.3 | 0.18 | 87.6 | 100 | met |
| `group_array_in34` | 1,030 | 1,073 | 1.04 | 1,704 | 100 | **missed** |
| `newest_notcontains` | 1,048 | 4.84 | 0.0046 | 6.87 | 30.0 | met |
| `order_two_keys` | 944 | 31.9 | 0.03 | 40.5 | 150 | met |
| `ann_10` | 378 | 80.2 | 0.21 | 102 | 200 | met |
| `ann_10_in34` | 431 | 86.9 | 0.20 | 110 | 96.2 (1.2 x `ann_10`) | met |
| `ann_100_in34` | 454 | 92.3 | 0.20 | 119 | 200 (general vector target) | met |
| `ann_100_ties` | 408 | 89.9 | 0.22 | 116 | 200 (general vector target) | met |
| `ann_20_one_channel` | 490 | 92.2 | 0.19 | 122 | 110 (`ann_10` + 30) | met |
| `bm25_selective_word_in34` | 23.6 | 23.5 | 1.00 | 26.2 | 150 | met |

Missed: `fuzzy_filter` 828 ms against 700; `multi_four_counts` 53.4 ms against 35.4; `group_person_month_in34` 178 ms against 100; `group_day_in34` 540 ms against 150; `group_array_in34` 1,073 ms against 100.

Where the targets come from: the acceptance lines of P12, P22, P31, P32 and P44 in section 3 of the [plan](../../../IMPROVEMENT-PLAN.md), else the end state in its section 1 (150 ms, 200 ms for vector search). Section 4 refers to these. Two are approximations: one part of `multi_four_counts` is taken to be `word_count_per_channel`, because the other three parts were not timed alone. The 100 ms target of `ann_100_ties` is for 6,750 rows, so the general vector target is used here.

## Four clients against one

`sweep.py`, full scale, limit 8 (the default), 5 s per cell. Load average 1.0 to 1.7, which is mostly the sweep itself. The target is that four clients together get at least the answers per second of one.

| Shape | Baseline, 1 client /s | 4 clients /s | 4 to 1 | Now, 1 client /s | 4 clients /s | 4 to 1 | Four at least one | p50 at 4 / p50 at 1 | Switches per 40 answers at 4 | Errors at 4 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `newest_in34` | 24.3 | 0.66 | 0.03 | 218 | 131 | 0.60 | **missed** | 6.80 | 23072 | 0 |
| `bm25_word` | 42.1 | 3.88 | 0.09 | 58.7 | 42.2 | 0.72 | **missed** | 5.85 | 37018 | 0 |
| `bm25_sentence_in34` | 0.05 | 0.00 | 0.0000 | 23.4 | 16.5 | 0.71 | **missed** | 5.63 | 138572 | 0 |
| `group_person_in34` | 2.33 | 0.14 | 0.06 | 16.1 | 41.9 | 2.61 | met | 1.56 | 7924 | 0 |
| `ann_10` | 2.19 | 0.43 | 0.20 | 11.8 | 17.3 | 1.47 | met | 2.74 | 63623 | 0 |

- The collapse of the baseline is gone. No request failed or was refused.
- The target is still missed by three of five shapes on the quiet host. `newest_in34` also misses P22's limit of 5,000 voluntary switches per 40 requests. It keeps P16's weaker target, half the rate of one client.
- The application's wish that each of four people waits at most twice as long as one is met only by `group_person_in34`.
- **The two sweeps disagree.** In the first one, on the busy host, four clients got more than one for `newest_in34` and `bm25_word`. Each cell is a single 5 s sample, so the ratio of these shapes is uncertain.

First sweep, busy host (load average 4.4 to 6.4):

| Shape | Clients | Answers /s | p50, ms |
| --- | --- | --- | --- |
| `newest_in34` | 1 | 179 | 5.05 |
| `newest_in34` | 2 | 179 | 10.7 |
| `newest_in34` | 4 | 200 | 18.5 |
| `newest_in34` | 8 | 151 | 49.1 |
| `bm25_word` | 1 | 39.9 | 26.6 |
| `bm25_word` | 2 | 44.5 | 42.5 |
| `bm25_word` | 4 | 42.7 | 91.3 |
| `bm25_word` | 8 | 42.0 | 190 |
| `bm25_sentence_in34` | 1 | 20.1 | 48.6 |
| `bm25_sentence_in34` | 2 | 17.1 | 114 |
| `bm25_sentence_in34` | 4 | 16.6 | 242 |
| `bm25_sentence_in34` | 8 | 13.6 | 589 |
| `group_person_in34` | 1 | 13.7 | 67.7 |
| `group_person_in34` | 2 | 23.3 | 90.1 |
| `group_person_in34` | 4 | 33.5 | 112 |
| `group_person_in34` | 8 | 38.0 | 203 |
| `ann_10` | 1 | 9.96 | 103 |
| `ann_10` | 2 | 14.4 | 136 |
| `ann_10` | 4 | 13.2 | 308 |
| `ann_10` | 8 | 7.89 | 1,043 |

## Ingest and database size

20,000 documents of 384 dimensions in batches of 1,000 over HTTP, one run each. Load average 1.0 to 1.3.

| Run | Rows per second |
| --- | --- |
| Recorded baseline | 1,524 |
| 51168a4, today | 1,524 |
| Now, today | 1,620 |

| Database | Baseline, bytes | Now, bytes | Ratio |
| --- | --- | --- | --- |
| `small.db` | 205,398,016 | 205,877,248 | 1.0023 |
| `full.db` | 2,060,111,872 | 2,064,887,808 | 1.0023 |
| `big.db` | 716,861,440 | 718,069,760 | 1.0017 |

The size did not change because vectors in binary (P51) are off by default. The plan's target for the smaller database therefore does not show here.

## Big corpus, one client

p50, at most 20 s per shape. **"Now" is the busy host** (load average 4.7 to 6.8), so its ratio is too high. Where there is a paired ratio (load average 0.9 to 1.9), use that one. The plan has no targets for these shapes.

| Shape | Baseline, ms | Now, busy host, ms | Ratio | Paired 51168a4, ms | Paired now, ms | Paired ratio |
| --- | --- | --- | --- | --- | --- | --- |
| `a_bm25_common` | 39.3 | 55.6 | 1.41 | 39.3 | 26.8 | 0.68 |
| `a_bm25_common_offset` | 45.1 | 32.6 | 0.72 |  |  |  |
| `a_bm25_common_limit_1000` | 74.5 | 59.7 | 0.80 |  |  |  |
| `bm25_mid_term` | 12.7 | 13.3 | 1.04 |  |  |  |
| `b_bm25_common_and_rare` | 45.3 | 39.2 | 0.87 |  |  |  |
| `c_bm25_selective_filter` | 6.46 | 7.78 | 1.20 | 6.06 | 5.99 | 0.99 |
| `c_bm25_broad_filter` | 26.7 | 27.3 | 1.02 |  |  |  |
| `g_ann` | 215 | 59.1 | 0.27 |  |  |  |
| `h_id_lookup` | 2.66 | 3.11 | 1.17 | 2.73 | 2.58 | 0.95 |
| `count_eq` | 8.37 | 4.45 | 0.53 |  |  |  |
| `count_range` | 5.09 | 6.38 | 1.25 | 4.90 | 4.91 | 1.00 |
| `count_and` | 25.7 | 21.2 | 0.83 |  |  |  |
| `group_all` | 5.78 | 6.10 | 1.06 |  |  |  |
| `group_eq` | 122 | 22.9 | 0.19 |  |  |  |
| `order_asc` | 4.41 | 6.14 | 1.39 | 4.29 | 4.30 | 1.00 |
| `order_desc` | 2.67 | 3.17 | 1.19 | 2.48 | 2.47 | 1.00 |
| `order_asc_eq` | 10.7 | 6.87 | 0.64 |  |  |  |
| `order_desc_eq` | 9.16 | 3.92 | 0.43 |  |  |  |
| `bm25_two_common` | 78.2 | 76.5 | 0.98 |  |  |  |
| `bm25_five_terms` | 145 | 144 | 0.99 |  |  |  |
| `hybrid_rrf` | 255 | 113 | 0.44 |  |  |  |
| `page_1000_vectors` | 452 | 391 | 0.86 |  |  |  |
| `page_1000_plain` | 306 | 118 | 0.38 |  |  |  |
| `invalid_limit` | 2.31 | 1.91 | 0.83 |  |  |  |
| `count_range_1` | 4.11 | 3.76 | 0.91 |  |  |  |
| `count_range_99` | 4.07 | 3.77 | 0.93 |  |  |  |
| `count_or` | 10.2 | 14.2 | 1.39 | 10.2 | 10.3 | 1.01 |
| `sum_range_1` | 11.9 | 20.6 | 1.74 | 11.8 | 14.4 | 1.22 |
| `sum_all` | 98.6 | 74.6 | 0.76 |  |  |  |
| `group_tag` | 7.13 | 7.27 | 1.02 |  |  |  |
| `group_range` | 151 | 138 | 0.92 |  |  |  |
| `group_sum` | 203 | 315 | 1.56 | 208 | 181 | 0.87 |
| `group_two` | 203 | 61.1 | 0.30 |  |  |  |
| `order_offset_1000` | 16.9 | 25.1 | 1.49 | 17.0 | 17.8 | 1.04 |
| `order_offset_9000` | 111 | 178 | 1.60 | 116 | 124 | 1.07 |
| `order_range` | 2.67 | 3.00 | 1.12 | 2.60 | 2.78 | 1.07 |
| `order_id_desc` | 2.67 | 2.74 | 1.03 |  |  |  |
| `order_limit_1000_vectors` | 247 | 390 | 1.58 | 256 | 262 | 1.02 |
| `bm25_two_offset_5000` | 114 | 155 | 1.36 | 119 | 102 | 0.86 |
| `bm25_one_offset_5000` | 97.8 | 130 | 1.33 | 100.0 | 85.0 | 0.85 |
| `bm25_two_limit_1000` | 94.7 | 105 | 1.11 | 97.4 | 71.1 | 0.73 |
| `bm25_two_offset_5000_eq` | 107 | 184 | 1.71 | 113 | 113 | 1.00 |
| `count_not` | 104 | 42.7 | 0.41 |  |  |  |
| `sum_not` | 158 | 222 | 1.41 | 173 | 135 | 0.78 |
| `order_not` | 354 | 4.50 | 0.01 |  |  |  |
| `order_rare` | 11.1 | 17.8 | 1.60 | 12.5 | 12.5 | 1.00 |
| `order_per` | 337 | 6.66 | 0.02 |  |  |  |
| `order_text` | 325 | 487 | 1.50 | 366 | 389 | 1.06 |
| `page_1000_vectors_gzip` | 510 | 486 | 0.95 |  |  |  |
| `page_1000_plain_gzip` | 320 | 118 | 0.37 |  |  |  |

## Are the answers the same?

- All 50 big shapes return the same digest as the recorded baseline.
- Of the 39 chat shapes, 33 do. `multi_four_counts` and `bm25_phrase_boost_in34` ended with an error in the baseline, so there is nothing to compare.
- The other four are `bm25_word_in34`, `bm25_sentence_in34`, `bm25_two_common_in34` and `bm25_and_single_eq`. For `bm25_word_in34` and `bm25_and_single_eq` the bodies were compared: the rows and scores are equal and only `billing` differs (fewer bytes read). The other two were not compared.

## Not measured

- Small scale (6,750 messages), all steps.
- The large edits of `write_perf.py` (lock time, slowest post, `ascii_folding`), and batch writes with and without a searching client. The targets of P15, P23 and P42 are therefore neither confirmed nor refuted here.
- Abandoned requests (P11), limits 1, 2 and 4 of the sweep, and the switch interval.
- The k6 runs, `probes.py` (memory, connections, vector sizes) and the older benchmarks.
- A database with vectors in binary.
- The big shapes without a paired ratio on a quiet host.

## Load average

Before each step (`idle` is the share of the CPU over the five seconds before it):

    2026-12-25T02:09:25Z versions: load 2.41 3.11 2.68, idle 99.3%
    2026-12-25T02:09:30Z seed: load 2.22 3.06 2.67, idle 99.8%
    2026-12-25T02:12:26Z end: load 1.62 2.32 2.44, idle 61.1%
    2026-12-25T02:12:32Z chat-full: load 1.45 2.26 2.42, idle 75.0%
    2026-12-25T02:15:35Z big: load 4.67 3.28 2.77, idle 32.9%
    2026-12-25T02:18:43Z end: load 4.96 4.35 3.30, idle 29.2%
    2026-12-25T02:18:44Z sweep-full-limit8: load 4.96 4.35 3.30
    2026-12-25T02:20:33Z sweep-end: load 4.46 4.48 3.48
    2026-12-25T02:22:58Z paired 1 base: load 1.92 3.45 3.23
    2026-12-25T02:25:45Z paired 2 now: load 1.04 2.44 2.88
    2026-12-25T02:26:49Z paired 3 now: load 1.10 2.18 2.76
    2026-12-25T02:27:53Z paired 4 base: load 1.10 1.98 2.65
    2026-12-25T02:30:38Z paired 5 base: load 0.92 1.54 2.37
    2026-12-25T02:33:23Z paired 6 now: load 0.96 1.31 2.14
    2026-12-25T02:34:25Z paired end: load 0.99 1.25 2.06
    2026-12-25T02:34:27Z ingest-now: load 0.99 1.25 2.06
    2026-12-25T02:34:45Z sweep-quiet: load 0.99 1.23 2.04
    2026-12-25T02:35:39Z chat-full-quiet: load 1.76 1.40 2.05
    2026-12-25T02:38:21Z ingest-base: load 1.13 1.25 1.89
    2026-12-25T02:38:39Z last-end: load 1.09 1.24 1.87
