# Blood Sync reliability campaign

**Release recommendation: continue the private pilot.** Every checked history converged after recovery. The 10,000-connection run still had 1.094 s p95 delivery and 735.7 MiB peak gateway RSS. These results do not establish production capacity.

## Bugs fixed

- The Node replica previously removed a pending edit after checking only that a reply was an acknowledgment. A malformed receipt with sequence zero reproduced the problem. The client now checks the request ID, reply kind, and positive canonical signed-64-bit sequence before deleting the row.
- The Node page validator now rejects noncanonical and out-of-range sequence strings and non-array deltas. The browser also rejects sequences above 9,223,372,036,854,775,807. Chromium verified that a corrupted receipt left one edit pending and a fresh replica replayed it exactly once.
- Motion input now rejects coerced values such as null and booleans. The browser module is 3,442 bytes gzipped, 30 bytes larger than 0.1.1.

## Seeded simulation

The 128 schedules ran twice. Independent output files compared byte-for-byte, including all 128 trace and final-log digests. Counts below describe one pass.

| Observation | Count |
|---|---:|
| Virtual events | 67,462 |
| Enqueued and committed writes | 8,300 |
| Prefix and outbox checks | 19,431 |
| Client database reopenings | 3,630 |
| Partitions | 830 |
| Lost receipts / lost pages | 901 / 197 |
| Replayed requests | 2,219 |
| Rejected malformed receipts | 642 |
| Conflict rollbacks | 616 |
| Injected SQLite transaction aborts | 68 |

The scheduler controls the Node replica and native Blood store through virtual RPCs. The real TLS transport, timer behavior and OS disk scheduling remain outside this simulation. The harness is inspired by [TigerBeetle's VOPR](https://github.com/tigerbeetle/tigerbeetle/blob/main/docs/ARCHITECTURE.md). It exercises a single authoritative store with two shards, without distributed consensus.

## Failure and mutation campaigns

- 40 real SIGKILLs during queued SQLite writes, 1,280 groups, 6,208 final entries. All 2,321 acknowledged writes survived. Of 3,887 ambiguous writes, 16 were already durable and 3,871 were inserted during retry. The full log matched after reopening. This covers worker loss on an intact filesystem.
- The first targeted mutation run killed 28 of 32 source changes. The four gaps involved FIFO ordering, unknown compression flags, the minimum coordinate and spatial tie-breaking. Added independent assertions and repeated all 32 changes. All 32 were killed. This score measures only those selected mutants.
- 100,000 generated rounds exercised motion frame bit flips, truncation, trailing data, spatial queries against an independent oracle and binary codec round trips. Of the changed motion frames, 57,213 decoded as valid, 25,334 requested resync, 16,610 were rejected and 843 were stale. Separately, 5,000 malformed pages were rejected before the original valid page was applied. No partial local page survived.
- 128 Yjs schedules exercised 12,288 edits, 5,719 partial exchanges, 18,572 duplicate deliveries and 768 restored documents. All six actors per seed matched the canonical text and state vectors after healing.
- Existing adapter tests passed 8/8 and gateway integration tests passed 14/14. Deployment, remote driver, refusal retry, Chromium recovery, chat, canvas, document and game checks passed.

## Local TLS stress

| One hot room | 3,000 writers | 4,000 writers |
|---|---:|---:|
| Page setting | 4 KiB | Adaptive to 16 KiB |
| Receipts | 3,000 | 4,000 |
| Reconnect and receipt replays | 600 | 800 |
| Payloads verified against receipt order | 9,000,000 | 16,000,000 |
| Write retries | 0 | 0 |
| Replay overload retries | 119 | 117 |
| Write acknowledgment p95 from burst start | 855 ms | 730 ms |
| Time through last verification | 15.30 s | 16.30 s |
| Combined Node process peak RSS | 825.5 MiB | 1,170.2 MiB |

Each writer sent one unique assignment to the same cell. The worker was killed after all acknowledgments. Every fifth client reconnected and repeated its exact operation. All clients read and compared every log entry in memory. Peak RSS includes the generator and gateway in the same process, excluding native workers. The two configurations differ in load and page policy, so this is not a controlled speed comparison.

**10,000 TLS connections across 100 rooms** used a separate gateway process and 100 active writers. The 30.072-second measurement included 500 planned reconnects, paused readers, 100 injected refusals and 12 overload rejections. All 3,900 writes committed after 112 retries. All 390,000 expected event notifications arrived, with zero observed gaps or unexpected closes. Notification delivery p50/p95/p99 was 21/1,094/1,275 ms. Gateway peak RSS sampled every 250 ms was 735.7 MiB. Gateway and workers averaged 0.373 CPU cores during the measured interval. The benchmark shared the host with other test activity. These are notification counts, without client-side persistence checks. No mobile link or real packet loss was imposed.

## Next release gates

Measure p95 and p99 with isolated machines and sustained traffic. Profile TLS memory separately from socket buffers. Repeat crash testing on deployment volumes with power loss and fenced multi-host failover. Expand the deterministic boundary to the browser event loop and gateway timers. Keep independent performance and correctness gates.

The accompanying README includes exact commands. Raw measurements, both mutation runs, and both simulation digests are in the results directory.
