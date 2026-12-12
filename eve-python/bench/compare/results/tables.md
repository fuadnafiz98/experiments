Times are milliseconds, p50 / p95 / p99, measured by the client.

### Turn latency (zero model delay unless noted)

| | eve-sqlite | eve-python-sqlite | eve-postgres | eve-python-postgres |
|---|---|---|---|---|
| text turn, new session: POST → first record | 29.77 / 38.18 / 47.1 | 6.25 / 9.17 / 10.36 | 46.6 / 59.31 / 74.57 | 6.08 / 8.91 / 9.81 |
| text turn, new session: POST → first delta | 29.85 / 38.26 / 47.21 | 6.35 / 9.44 / 10.74 | 52.9 / 66.5 / 82.18 | 6.89 / 10.16 / 11.61 |
| text turn, new session: POST → turn settled | 33.16 / 41.68 / 48.21 | 6.45 / 9.48 / 11.27 | 70.1 / 86.05 / 95.53 | 7.69 / 11.39 / 13.08 |
| text turn: send → first record | 31.26 / 44.15 / 54 | 5.51 / 6.69 / 7.83 | 41.15 / 59.61 / 72.2 | 6.28 / 8.12 / 9.3 |
| text turn: send → first delta | 31.33 / 44.23 / 54.07 | 7.02 / 8.51 / 9.7 | 47.68 / 66.7 / 86.29 | 7.2 / 9.03 / 9.97 |
| text turn: send → turn settled | 36.12 / 48.33 / 58.6 | 7.11 / 8.57 / 9.76 | 59.39 / 79.52 / 97.7 | 7.96 / 9.86 / 10.94 |
| tool turn: send → first delta | 48.12 / 68.52 / 80.9 | 10.12 / 11.88 / 12.39 | 70.51 / 88.48 / 113.39 | 11.85 / 15.32 / 17.95 |
| tool turn: send → turn settled | 52.6 / 73.69 / 87.34 | 11.38 / 13.18 / 13.95 | 81.85 / 106.17 / 129.12 | 12.59 / 16.79 / 18.78 |
| 32 tokens × 10 ms (320 ms of model time): first delta | 24.28 / 37.26 / 43.91 | 37.61 / 39.3 / 40.02 | 43.45 / 73.65 / 79.95 | 38.75 / 41.33 / 43.87 |
| 32 tokens × 10 ms (320 ms of model time): settled | 353.79 / 369.67 / 378.58 | 348.54 / 351.64 / 352.96 | 373.57 / 402.29 / 403.64 | 348.9 / 353.6 / 354.69 |
| send POST (202) alone | 3.9 / 12.68 / 22.83 | 2.31 / 2.79 / 4.92 | 8.89 / 14.16 / 18.14 | 2.48 / 3.4 / 4.58 |

### Per-step overhead (turn of k tool steps, 1 token answer)

| | eve-sqlite | eve-python-sqlite | eve-postgres | eve-python-postgres |
|---|---|---|---|---|
| k = 1 | 41.55 / 63.99 / 99.21 | 10.25 / 12.01 / 12.21 | 72.9 / 95.19 / 115.12 | 11.04 / 14.34 / 15.64 |
| k = 5 | 94.14 / 109.54 / 116.2 | 27.26 / 31.88 / 35.44 | 172.71 / 194.72 / 199.27 | 27.82 / 33.7 / 35.73 |
| k = 20 | 322.6 / 436.88 / 474.99 | 105.03 / 148.11 / 211.7 | 549.88 / 719.38 / 735.11 | 110.52 / 143.15 / 157.52 |
| ms per extra step (fit of medians) | 14.912 | 5.042 | 25.115 | 5.312 |

### Throughput: concurrent sessions, each running tool turns back to back (20 s)

| | eve-sqlite | eve-python-sqlite | eve-postgres | eve-python-postgres |
|---|---|---|---|---|
| 1 sessions: turns/s | 7.4 | 33.9 | 6.5 | 30.8 |
| 1 sessions: turn latency | 122.93 / 253.17 / 297.28 | 28.17 / 56 / 64.89 | 145.32 / 251.95 / 272.18 | 28.88 / 61.02 / 76.39 |
| 1 sessions: server CPU % / peak RSS MB | 113 / 596.6 | 93.9 / 66.4 | 103.7 / 550.1 | 83.9 / 75.2 |
| 1 sessions: errors / not completed | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| 10 sessions: turns/s | 16.8 | 64.7 | 13.6 | 77.1 |
| 10 sessions: turn latency | 606.61 / 769.94 / 842.47 | 154.57 / 210.25 / 225.47 | 702.26 / 943.54 / 960.27 | 120.59 / 210.87 / 234.37 |
| 10 sessions: server CPU % / peak RSS MB | 114.7 / 672.3 | 92.2 / 71.8 | 114.4 / 616.5 | 99.4 / 93.4 |
| 10 sessions: errors / not completed | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| 50 sessions: turns/s | 21.8 | 78.5 | 17.3 | 89.4 |
| 50 sessions: turn latency | 2114.78 / 3512.37 / 4882.36 | 635 / 781.25 / 813.2 | 2932.13 / 3323 / 3726.03 | 447.88 / 776.15 / 931.97 |
| 50 sessions: server CPU % / peak RSS MB | 114.6 / 762.8 | 90.2 / 82.2 | 113.7 / 709.9 | 84 / 102.3 |
| 50 sessions: errors / not completed | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| 200 sessions: turns/s | 26.5 | 75.1 | 17.6 | 103.9 |
| 200 sessions: turn latency | 6023.01 / 12641.92 / 16570.3 | 2671.53 / 2866.62 / 2873.21 | 10943.88 / 15626.24 / 15840.44 | 1708.16 / 3563.1 / 5214 |
| 200 sessions: server CPU % / peak RSS MB | 111.8 / 909.5 | 90.7 / 97.8 | 109.4 / 801.5 | 99.6 / 106 |
| 200 sessions: errors / not completed | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |

### Memory and startup

| | eve-sqlite | eve-python-sqlite | eve-postgres | eve-python-postgres |
|---|---|---|---|---|
| server RSS MB at start | 241 | 52 | 283 | 57 |
| server RSS MB after warm-up | 361 | 55 | 400 | 60 |
| server processes | 2 | 1 | 2 | 1 |
| start → healthy (ms) | 727.62 | 444.36 | 979.5 | 492.56 |

### Approval round trip

| | eve-sqlite | eve-python-sqlite | eve-postgres | eve-python-postgres |
|---|---|---|---|---|
| respond → tool started | 23.91 / 29.3 / 34.69 | 5.7 / 6.92 / 7.68 | 43.47 / 49.44 / 58.72 | 7.9 / 9.19 / 10.26 |
| respond → tool settled | 23.92 / 29.31 / 34.7 | 9.8 / 12.89 / 14.19 | 44.17 / 49.92 / 59.41 | 11.84 / 14.5 / 17 |
| respond → turn settled | 29.13 / 34.79 / 40.3 | 11.42 / 15.8 / 18.87 | 50.86 / 57.53 / 67.65 | 14.75 / 18.12 / 26.53 |
| paused turn's delivery ends without delivery.settled (of trials) | 0 of 50 | 50 of 50 | 0 of 50 | 50 of 50 |
| respond delivery's stream reaches turn.settled (of trials) | 50 of 50 | 0 of 50 | 50 of 50 | 0 of 50 |
| respond delivery settles as | {"handled":50} | {"applied":50} | {"handled":50} | {"applied":50} |

### Cancel mid-stream (1000 tokens × 5 ms, cancel after 20 deltas)

| | eve-sqlite | eve-python-sqlite | eve-postgres | eve-python-postgres |
|---|---|---|---|---|
| cancel → model call stopped | 1894.9 / 1899.75 / 1906.21 | 5.31 / 6.46 / 7.43 | 2048.47 / 2054.16 / 2055.59 | 7.61 / 9.78 / 10 |
| cancel → turn settled | 1894.91 / 1899.76 / 1906.31 | 5.33 / 6.48 / 7.44 | 2048.48 / 2054.18 / 2055.67 | 7.62 / 9.79 / 10.01 |
| deltas streamed after cancel | 365 / 368 / 368 | 1 / 1 / 1 | 390 / 393 / 393 | 1 / 1 / 1 |
| outcomes | {"cancelled":30} | {"cancelled":30} | {"cancelled":30} | {"cancelled":30} |
| partial text kept / marked interrupted | 30 / 30 of 30 | 30 / 30 of 30 | 30 / 30 of 30 | 30 / 30 of 30 |
| next turn works | 30 | 30 | 30 | 30 |

### Steering while the answer streams (300 tokens × 5 ms)

| | eve-sqlite | eve-python-sqlite | eve-postgres | eve-python-postgres |
|---|---|---|---|---|
| steer → old model call settled | 1452.42 / 1470.28 / 1473.84 | 963.68 / 966.82 / 968.59 | 1462.79 / 1474.62 / 1477.62 | 963.62 / 971.3 / 971.43 |
| steer → message consumed | 1466.39 / 1487.06 / 1490.24 | 967.27 / 970.51 / 972.36 | 1503.52 / 1514.54 / 1527.49 | 969.09 / 978.64 / 981.18 |
| steer → first delta of the new answer | 1466.41 / 1487.08 / 1490.26 | 969.65 / 973.41 / 974.78 | 1505.4 / 1517.07 / 1529.9 | 970.17 / 979.75 / 982.43 |
| steer → turn settled | 1472.41 / 1492.56 / 1495.67 | 969.68 / 973.47 / 974.83 | 1509.31 / 1522.75 / 1534.44 | 971.28 / 981.55 / 983.66 |
| applied in the same turn (of trials) | 0 of 20 | 0 of 20 | 0 of 20 | 0 of 20 |
| first answer tokens (p50) / interrupted | 300 / 0 | 300 / 0 | 300 / 0 | 300 / 0 |
| tool calls run (p50) | 0 | 0 | 0 | 0 |

### Steering while a 2 s tool runs (turn of 2 tool steps)

| | eve-sqlite | eve-python-sqlite | eve-postgres | eve-python-postgres |
|---|---|---|---|---|
| steer → old model call settled | 1704.98 / 1706.95 / 1707.69 | 1707.94 / 1710.87 / 1711.81 | 1696.58 / 1699.09 / 1699.8 | 1708.69 / 1712.26 / 1713.97 |
| steer → message consumed | 1718.46 / 1725.59 / 1726.78 | 1705.55 / 1709.16 / 1709.8 | 1739.14 / 1751.42 / 1753.18 | 1706.13 / 1708.72 / 1709.45 |
| steer → first delta of the new answer | 1718.48 / 1725.61 / 1726.8 | 1707.53 / 1709.23 / 1709.86 | 1741.32 / 1756.27 / 1758.84 | 1707.63 / 1710.94 / 1712.06 |
| steer → turn settled | 1725.84 / 1736 / 1736.42 | 1707.94 / 1710.87 / 1711.82 | 1745.31 / 1762.04 / 1764.14 | 1708.7 / 1712.26 / 1713.97 |
| applied in the same turn (of trials) | 20 of 20 | 20 of 20 | 20 of 20 | 20 of 20 |
| first answer tokens (p50) / interrupted | 4 / 0 | 4 / 0 | 4 / 0 | 4 / 0 |
| tool calls run (p50) | 1 | 1 | 1 | 1 |

### Reconnect (drop the stream after 10 deltas, resume at the next line)

| | eve-sqlite | eve-python-sqlite | eve-postgres | eve-python-postgres |
|---|---|---|---|---|
| resumed to turn.settled (of trials) | 20 of 20 | 20 of 20 | 20 of 20 | 20 of 20 |
| client lines identical to stored stream | 20 | 20 | 20 | 20 |
| trials with lost / duplicated facts | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| delta text equals final text | 20 | 20 | 20 | 20 |
| progress lines stored for 200 tokens (p50) | 201 | 34 | 201 | 34 |
| reopen → first line | 5.06 / 5.56 / 5.58 | 31.26 / 32.42 / 32.67 | 4.72 / 5.3 / 5.31 | 31.24 / 32.82 / 33.35 |

### Crash: kill -9 500 ms into a 2 s tool, restart

| | eve-sqlite | eve-python-sqlite | eve-postgres | eve-python-postgres |
|---|---|---|---|---|
| restart → healthy (ms) | 3331.96, 2941.12 | 544.46, 516.84 | 1134.88, 1080.43 | 599.13, 593.34 |
| kill → turn settled (ms) | 8007.98, 7374.31 | 801.12, 772.64 | 318305.1, 308322.95 | 865.84, 854.45 |
| turn outcome | completed, completed | completed, completed | completed, completed | completed, completed |
| tool body runs (started / finished) | 2/1, 2/1 | 1/0, 1/0 | 2/1, 2/1 | 1/0, 1/0 |
| call.settled outcomes | abandoned+completed, abandoned+completed | failed, failed | abandoned+completed, abandoned+completed | failed, failed |
| model calls started | 3, 3 | 2, 2 | 3, 3 | 2, 2 |
| replies recorded | 8 tokens, 8 tokens | 8 tokens, 8 tokens | 8 tokens, 8 tokens | 8 tokens, 8 tokens |
| lines read before the kill still stored at the same positions | true, true | true, true | true, true | true, true |
| client's delta text equals the final text | true, true | true, true | true, true | true, true |
| next turn works | true, true | true, true | true, true | true, true |

### Crash: kill -9 after 50 of 400 streamed tokens (10 ms each), restart

| | eve-sqlite | eve-python-sqlite | eve-postgres | eve-python-postgres |
|---|---|---|---|---|
| restart → healthy (ms) | 2952.24, 2931.89 | 542.17, 571.38 | 1082.1, 1087.73 | 572.27, 571.25 |
| kill → turn settled (ms) | 8610.09, 8243.11 | 5057.74, 5060.91 | 388453.41, never | 5086.58, 5087.39 |
| turn outcome | completed, completed | completed, completed | completed, – | completed, completed |
| tool body runs (started / finished) | 0/0, 0/0 | 0/0, 0/0 | 0/0, 0/0 | 0/0, 0/0 |
| call.settled outcomes | none, none | none, none | none, none | none, none |
| model calls started | 2, 2 | 2, 2 | 2, 1 | 2, 2 |
| replies recorded | 400 tokens, 400 tokens | 400 tokens, 400 tokens | 400 tokens,  | 400 tokens, 400 tokens |
| lines read before the kill still stored at the same positions | true, true | true, true | true, true | true, true |
| client's delta text equals the final text | false, false | false, false | false, false | false, false |
| next turn works | true, true | true, true | true, false | true, true |

### Stream contract checker (eve's TypeScript checker, every recorded stream)

| | eve-sqlite | eve-python-sqlite | eve-postgres | eve-python-postgres |
|---|---|---|---|---|
| sessions / lines checked | 638 / 86848 | 638 / 41967 | 638 / 80834 | 638 / 49857 |
| sessions with violations | 0 | 638 | 0 | 638 |
| first violation per session | none | 638× schema: turn.started turn.started: ✖ Invalid input: expected string, received undefined   → at data.follows | none | 638× schema: turn.started turn.started: ✖ Invalid input: expected string, received undefined   → at data.follows |
