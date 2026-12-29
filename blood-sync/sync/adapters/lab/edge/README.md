# The 200 ms burst experiment

One Linux host with a two-core CPU quota, including the load generator. Node 24, OpenSSL, native Blood workers, two SQLite shards. All network traffic used loopback. The target is scheduled-to-receive p95 below 200 ms in each of three trials. One writer in each of 100 rooms publishes 256 bytes ten times at 100 ms intervals. Each room has 100 recipients including the writer. Every scheduled round offers 10,000 deliveries. A delayed publisher pays for that delay. Setup time is excluded.

## WebSocket service

All 10,000 connections use TLS WebSockets. The 30-second profile includes 100 forced initial refusals, pauses and 500 planned reconnects outside the burst. Each run checked 3,900 receipts and 390,000 deliveries. The table uses only the 100,000 burst deliveries. Each row is a single exploratory run. The older whole-run delivery histogram answers a different question.

| Transport | p50 / p95 / p99 ms | Receipt p95 ms | Additional overloads | Gateway peak MiB | Mean gateway + worker cores |
| --- | --- | ---: | ---: | ---: | ---: |
| Standard | 1507 / 2893 / 3173 | 1292 | 503 | 637.7 | 0.52 |
| One frame per room | 1457 / 2413 / 2494 | 852 | 185 | 639.1 | 0.48 |
| Combine waiting frames | 516 / 1148 / 1242 | 582 | 0 | 643.5 | 0.45 |

The gateway options packed and combine are opt-in. The server frames one uncompressed text message and reuses the bytes for every authorized recipient. It can combine consecutive complete frames already waiting for the same topic and generation, up to 2 KiB. It starts no timer and skips merging after a join or when delivery has started. Membership and expiry are checked again at send. This requires final uncompressed WebSocket frames and exclusive ownership of the stream. The ordinary send path stays in place for replies and live traffic. The new integration test verifies order and late join isolation.

## Binary reader experiment

[Slack](https://slack.engineering/real-time-messaging/) separates channel ownership from connection gateways. [Discord](https://discord.com/blog/how-discord-scaled-elixir-to-5-000-000-concurrent-users) groups destinations by node before local delivery. [Ably](https://ably.com/docs/messages/batch) describes the throughput and latency tradeoff of server batching. Here a committed room event crosses the local process boundary once. A C++ relay sends the actual payload to 99 independent TLS 1.3 readers per room. The original 100 WebSocket writers also receive their own events. A separate native process authenticates each stream with a unique random token and validates room, order and all 256 bytes. Both clocks use Linux monotonic time.

The first relay trial sent individual records and measured 561.58 ms p95. Pairing adjacent records with alternating room phases yielded 205.29 ms. ACK pacing and offering rooms ready to flush first yielded 203.86 ms. With AES-128-GCM and packed upstream events the next three measurements were 177.22, 246.71 and 228.95 ms. Service tests ran during part of the second trial. The final variant also retains client TLS buffers, caps server fragments at 512 bytes, preallocates inputs and settles for a second after setup. Client buffer reuse spends extra load-generator memory. These changes were tested together, so no single-factor causal inference is justified.

The relay uses fixed-size payloads, a known ten-round end and a preassigned reader roster. Its blocking writes and paired flush rule are lab-only. A stopped publisher could strand the first half of a pair in a general service. The relay has no dynamic ACL reload, browser framing, reconnect replay, loss injection or slow-reader isolation. Its peak RSS excludes the Node coordinator, SQLite workers, kernel and generator. Neither experiment demonstrates sub-200 ms on mobile networks or with 10,000 simultaneous writers.

## Reproduce

Run from sync/adapters on Linux with at least 16,384 file descriptors per process, g++, OpenSSL development files, Node 24, dependencies and build/worker. Use an otherwise idle machine. No remote hosts are required.

```sh
bash service/check.sh
for flags in 'PACKED=0 COMBINE=0' 'PACKED=1 COMBINE=0' 'PACKED=1 COMBINE=1'; do
  env -u CANARY_CONFIG USERS=10000 ROOMS=100 TEST_REFUSALS=1 BURST=10 SECONDS_TO_RUN=30 NET_LOSS=0 SHAPE=0 MALLOC_ARENA_MAX=2 $flags node --max-old-space-size=160 --max-semi-space-size=4 service/soak.mjs
done
for i in 1 2 3; do
  PAIRS=1 REUSE=1 bash lab/edge/run.sh > "trial-$i.jsonl" || exit 1
done
node lab/edge/gate.mjs trial-{1,2,3}.jsonl
```

The gate exits nonzero on any missed run. Passing only qualifies the measured profile. Raw files in lab/results preserve intermediate trials. The supplied relay source implements the final revision. Unset PAIRS to transmit individually and unset REUSE to release reader buffers. These controls retain the final revision's other tuning.

## Release criteria

1. Replace schedule-aware batching with bounded flush deadlines and nonblocking per-peer queues. Disconnect slow readers to durable replay, with last-value coalescing reserved for ephemeral state.
2. Keep tenant, room, generation and sequence bindings through every relay. Exercise revocation, stale generations, reader stalls and crash recovery before exposing the transport.
3. Repeat with browser-compatible frames, separate load hosts, real network impairment and longer steady-state bursts. Require all delivery checks, the 200 ms gate and a separate whole-service 256 MiB budget. Report local prediction separately from authoritative confirmation.

## Final repeatability check

| Run | Deliveries | Scheduled p50 / p95 / p99 ms | Receipt p95 ms | Relay peak MiB | Node peak MiB |
| --- | ---: | --- | ---: | ---: | ---: |
| 1 | 100,000 | 86.87 / 182.41 / 209.68 | 46.46 | 272.4 | 90.3 |
| 2 | 100,000 | 95.48 / 191.31 / 210.28 | 40.37 | 272.4 | 88.8 |
| 3 | 100,000 | 116.12 / 194.42 / 231.15 | 63.13 | 272.4 | 91.8 |

All three final reader trials passed the burst p95 gate. Individual rounds and the burst p99 still exceeded 200 ms. The Node process includes the writer driver and gateway. The two peaks need not coincide. The relay alone exceeds the 256 MiB budget.
