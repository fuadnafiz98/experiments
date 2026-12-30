# Blood Sync agent handoff

Development happens on `master` in `fuadnafiz98/experiments`. Everything is in `blood-sync/`. See [README](README.md) for setup.

## Small instance update

The [new fan-out edge](sync/adapters/lab/edge/INSTANCE.md) meets the 100 ms p95 target for 10,000 connections on one core, with the load generator on other cores. In a clean network namespace it also passes on half a performance core with 128 MB. With this host's firewall and Docker hooks an efficiency core misses. It uses browser-compatible WebSocket frames and completes the relay assignment below. When readers and writers share the same single core, one of six bursts reached 103 ms, so that profile remains open. With a simulated internet and everyone 20 ms away, one thread reaches 85 to 103 ms and passes 9 of 12 bursts, and two threads of one core pass 12 of 12 bursts in one session and 12 of 30 in a later one. With a 4 ms `linger` before each save, one thread passes 6 of 6 and 58 of 60 in a one-minute soak. Inside gVisor the same load needs four threads. nginx or HAProxy in front makes it slower. Readers 45 ms or more away do not meet the target from a single region. With 10,000 people who can all edit, including 60 KB edits and 3,000 people dropping at once, one core stays about half busy and small edits arrive in 88 to 110 ms p95. The relay compresses each larger edit once per room, which cuts its traffic by about 40% on realistic text but does not save CPU. Storage and connection setup now run beside delivery, see [Async](ASYNC.md). Measurements from a separate host and a real cloud instance are still missing. The [live wall](live-wall/README.md) shows hundreds of interactive screens on this edge.

The rest of this page describes the original relay.

## Acceptance and evidence

**The original relay does not meet the 100 ms p95 target.** Each run must pass independently, including the first burst. The fixture shares a two-core CPU quota between writers, the gateway, two SQLite workers, the C++ relay and a separate reader process. This tests single-host Linux loopback with TLS 1.3. It does not measure internet or browser latency.

Each burst offers 100 rooms × 10 rounds × 100 recipients. A round starts every 100 ms. The 100 writers use WebSockets and receive their own events. The 9,900 read-only clients each have their own binary TLS stream. Measure scheduled publish time through client receipt including scheduling delays. Each run below contains two bursts with 1,000 durable acknowledgments and 100,000 verified deliveries apiece. All 600,000 deliveries passed payload, room and ordering checks.

| Raw run | First p95 | Warm p95 | Warm p99 | Warm writer acknowledgment p95 |
| --- | ---: | ---: | ---: | ---: |
| [1](sync/adapters/lab/results/replica-1.jsonl) | 146.01 ms | 145.25 ms | 154.64 ms | 39.79 ms |
| [2](sync/adapters/lab/results/replica-2.jsonl) | 281.04 ms | 118.39 ms | 132.62 ms | 47.48 ms |
| [3](sync/adapters/lab/results/replica-3.jsonl) | 188.47 ms | 114.73 ms | 127.77 ms | 28.01 ms |

Peak relay RSS alone was about 272 MiB, over the 256 MiB budget. Node peaked around 113 MiB including the writer driver. Kernel, reader process and workers are separate. Avoid adding independent peaks as a measured simultaneous total.

## Reproduce

After installing dependencies, run the following from `blood-sync/sync/adapters`. Use g++, Linux OpenSSL development headers, at least 16,384 file descriptors per process and an idle machine. Leave optional environment flags unset unless listed below. The final gate deliberately exits nonzero when any burst misses.

```sh
bash service/check.sh
node --test lab/edge/gate.test.mjs
TARGET_MS=100 node lab/edge/gate.mjs lab/results/replica-{1,2,3}.jsonl
```

For fresh evidence run separately

```sh
out=$(mktemp -d)
for i in 1 2 3; do
  env -u PAIRS REUSE=1 DIRECT=1 GROUP_POLL=1 DEFAULT_ACK=1 WARM=1 bash lab/edge/run.sh > "$out/$i.jsonl" || exit 1
done
TARGET_MS=100 node lab/edge/gate.mjs "$out"/{1,2,3}.jsonl
```

The [older 200 ms profile](sync/adapters/lab/edge/README.md) paired consecutive updates, which alone costs the first update 100 ms. The new profile sends each commit immediately. DIRECT observes successful Blood append receipts in the lab before the writer processes its WebSocket response. GROUP_POLL watches the final socket in each contiguous room and still reads, decrypts, timestamps and validates each peer. It is a load-generator optimization. WARM records a second full burst. The gate checks both. The gateway's production defaults were left unchanged.

Exploratory results in `lab/results` include immediate delivery, grouped polling, post-commit delivery, CPU affinity, two send lanes, buffer reuse and a Unix socket diagnostic. They were single trials under variable host load. Parallel delivery measured 233.43 ms and retaining all send-side buffers grew relay RSS to 437 MiB. The Unix socket diagnostic is excluded from the TCP target. The original WebSocket-only 30-second test reached 1,148 ms burst p95 with packed, combined frames. Run it independently before claiming a browser improvement.

## Parallel work assignments

1. **Relay owner** — Work in `lab/edge/relay.cpp`. Replace blocking writes with bounded nonblocking queues and per-peer deadlines. Measure per-room queue wait, TLS write time and CPU. Keep payload checks and generation-safe catch-up. Test one stalled reader per room.
2. **Durability owner** — Work in `rooms.mjs`, `service/gateway.mjs` and the Blood worker. Replace the lab append wrapper with an explicit post-commit event carrying tenant, room, generation and sequence. Inject process death between commit and send, then verify idempotent replay. Never acknowledge before durability.
3. **Benchmark owner** — Work in `lab/edge/burst.mjs`, `gate.mjs` and `service/soak.mjs`. Move the generator to another host and account for clock uncertainty before comparing end-to-end times. Split fan-out across independently provisioned hosts and run all rooms concurrently. Report first and warm p95, p99, CPU, RSS and gaps.
4. **Browser owner** — Work in `browser/` and `pixelroom/`. Compare incremental updates with resync after offline edits. Exercise weak links and reconnect storms. Measure local rendering and durable acknowledgment separately. Preserve the browser protocol and follow root UI instructions for any future UI changes.

Use separate branches. Agree on the post-commit event schema before integrating the relay. The reader roster and payload-derived routing in this fixture are synthetic. Enforce authenticated room routing, policy changes and expiry at the real edge. Keep existing fault tests and [production roadmap](sync/PRODUCTION.md) as release constraints.
