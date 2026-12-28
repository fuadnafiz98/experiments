# Blood Sync release decision

**Hold public launch.** Start with a private chat and presence pilot using synthetic data. Keep the durable ordered log and the replaceable movement queue separate. The first release decision is what a successful receipt promises after the writer's machine disappears.

## Current implementation

See the [service runbook and remaining gates](adapters/service/README.md) and [interactive TLS measurements](adapters/service/report.html). The ordered plan below records the acceptance criteria. The gateway now includes an offline client and a synchronous PostgreSQL option. The single-host PostgreSQL drill, short TLS tests on SQLite and simulated object storage do not establish production durability or sustained capacity.

### Release evidence

The current build completed a 61.026-second local comparison after setup. It used the same 10,000 TLS peers, 500 paced recipients and 500 reconnects as the baseline, with 480 injected packet drops. All 6,000 writes committed. Clients verified 600,000 deliveries with zero missed notices. Paced delivery p95 was 335 ms. All-recipient delivery p95 was 269 ms. Queue plus commit p99 was above 10 and at most 20 ms, below the 100 ms target on this run. CPU averaged 0.381 cores. Peak gateway RSS rose to 628 MiB. Short local trials do not establish a safe production capacity.

[LoadKit](../loadkit/README.md) also tested all 10,000 users writing through dedicated TLS sessions on the earlier gateway and verified 6 million actions for 1 million logical identities on an in-memory reference service. The latter used 64 shared sockets with 100 users per batch. A separate 100-worker plan for a million independent TLS sessions has not been run.

### Burst and overload

The first 30-second burst schedule reached the notification admission limit. The benchmark client stalled after 100 rejected writes and received only 1,200 of 3,900 planned receipts. The soak driver now retries transient refusals up to eight times with jitter and retains original request IDs and submission times. A repeat observed all 3,900 receipts and 390,000 recipient events with 1,356 ms p95. It needed zero retries. The failed run was draining on the same host during part of the repeat. This variation makes overload an open release gate. The general-purpose LoadKit driver reports failures directly.

### Earlier TLS baseline

The baseline local run used 10,000 TLS sessions, 100 writers, 100 rooms, 500 paced recipients, 500 planned reconnects and 478 dropped TCP packets. Over 61.033 seconds after connection setup it acknowledged all 6,000 writes and observed all 600,000 expected recipient events. All-recipient delivery p50, p95 and p99 were 19, 269 and 342 ms. Paced delivery was 279, 331 and 514 ms. The nominal queue and commit p99 was above 100 and at most 200 ms. This baseline missed the 100 ms goal. Average gateway plus worker CPU was 0.399 cores. Peak gateway RSS was 584.3 MiB excluding workers, sockets and the generator. The 128 MiB comparison point was exceeded. There is no full-day measurement. See the runbook for methodology.

A separate earlier 120-second burst test delivered 1,380,000 events with 2,188 ms p95. The first unpaced writer trial triggered 1,472 busy errors. The test driver now queues writes behind receipts. Do not equate event receipt with client persistence. The scripted local PostgreSQL test recovered three receipts and resumed TLS after primary termination. Independent failure domains, power cuts, production enrollment, off-site recovery and a tested retention policy remain release gates.

## What a receipt means

| Failure | Current outcome | Required behavior for durable user data |
|---|---|---|
| Lost response, same history | Same key and bytes recover the original receipt | Persist the client outbox and retry the exact request |
| Process crash, intact durable volume | SQLite WAL recovery, demonstrated with a killed writer | Also test abrupt power loss on the target filesystem |
| Host or volume loss | A snapshot can omit acknowledged writes | Synchronously replicate before returning success if no acknowledged loss is allowed |
| Network partition | One local database cannot coordinate independent writers | Only an authoritative quorum may commit. Keep other edits tentative on clients |
| Restored history with a reused sequence | A raw sequence alone can refer to a different edit | Reject old generations on reads and writes, reconcile offline changes, bootstrap again |

**Recommended production contract.** Order events per room. Within one generation, the same principal, device and request ID with identical bytes returns the same committed range. Reuse with different bytes fails. Clients may receive a page repeatedly and must apply it idempotently. Persist materialized state and the applied cursor atomically. An acknowledgment of the client's own write never advances that cursor. There is no global order across rooms.

For the first customer release I would require zero acknowledged loss on a single node or volume failure. Use a managed database with verified synchronous replication across failure domains and fenced failover for that service tier. A PostgreSQL implementation can lock a room head row, check receipts, allocate a contiguous range and commit deltas and receipts in the same transaction. Require synchronous standby flush and promote only a sufficiently current replica. If quorum is unavailable, stop acknowledging writes. Run the same ordering and retry tests on both adapters. SQLite remains useful as a single-node store, local cache and test oracle. S3-compatible storage holds immutable snapshots and large attachments. It cannot provide this local database's locking or commit semantics just by mounting a bucket.

## Earlier plaintext baseline

The two baseline runs used the pinned SQLite 3.55.0 build and a shared two-core quota. Each run opened 10,000 real local WebSockets, wrote one two-byte action per socket, disconnected 500 before acknowledgment, delayed 500 readers and verified one 20,000-byte broadcast per client. The clock starts after setup. Server CPU includes setup and shutdown. Memory numbers are independently sampled peaks.

| One run per condition | No injected drops | Receiving-side drops |
|---|---:|---:|
| Injected TCP packets dropped | 0 | 112 |
| All receipts | 0.337 s | 1.272 s |
| All clients verified | 1.199 s | 2.216 s |
| Server CPU time | 1.111 s | 1.189 s |
| Server proportional memory | 2.229 MiB | 2.189 MiB |
| Combined cgroup increase | 120.406 MiB | 128.270 MiB |

The 2 MiB figure excludes kernel sockets and the client process. The cgroup includes both endpoints and background activity. These are engineering measurements, not capacity guarantees. Those baseline runs did not measure sustained throughput, WAN latency, TLS cost or document collaboration. The first eight-writer experiment also had an unexplained storage failure. Retain the single-writer queue and capture extended SQLite codes, lock duration, disk headroom and operation type before diagnosing recurrence.

**Bandwidth changes the architecture.** 20,000 bytes take at least 2.5 seconds over 64 kbit/s before latency and headers. A room with 10,000 users each sending one 256-byte edit per second would require about 25.6 GB/s of server egress for full fan-out, before framing. Each subscriber would need 20.48 Mbit/s. Split interest by room, visible document section or nearby game entities. For example, 24 independent 16-byte positions at 10 Hz cost 3,840 bytes/s per recipient before overhead. Reserve capacity for durable updates, reduce frequency under congestion and interpolate on the client.

## Build order and release gates

The thresholds below are initial engineering targets for review. The previous benchmarks have not passed these gates.

### 1. Private service with synthetic data

* Keep sockets/bench.c local. It assumes fixed input sizes, known slot order, blocking reads and assertions. Use a maintained TLS and WebSocket stack with deadlines, standard frame validation, heartbeat and graceful shutdown. Do not expose Blood's pre-alpha TLS or the benchmark parser. Keep Blood in a supervised storage worker behind bounded local IPC. Budget the gateway, worker, kernel and metrics together.
* Model one tenant and one immutable audience per room. Resolve credentials and membership server-side. Scope room and request IDs using unambiguous length-delimited encodings. Validate all identifiers and sizes before queue admission. Serialize permission changes with admission, invalidate active subscriptions, discard queued output after revocation and check permissions on replay. Reject cross-tenant access and test removal during a backlog.
* Version the wire envelope. Include generation, room and starting cursor on every page, plus request ID on each mutation. Compare against the authenticated session before dispatch. Current v1 bytes only contain version, head and records. Support mixed-version upgrades with capability negotiation. Reject oversized frames before allocating. Use the bounded decoder. Treat changes of generation as a forced resync, even when cursor and head match.
* Bound memory globally and per peer. Start with a 16 MiB shared payload budget, 4 KiB initial page and at most one outstanding page per slow peer. Keep references to shared buffers and positions, never an unbounded copy per client. Under pressure coalesce presence first, then disconnect lagging readers with a resume cursor and shed new writes explicitly before accepting them. Keep database transactions independent of socket waits. Do not let a conflicting grouped write starve other clients. Split rejected groups with bounded work and preserve IDs.
* Implement the durable client outbox, randomized backoff and atomic apply. On reconnect subscribe before pulling, detect lost notifications with periodic head checks and ignore delayed replies from old sessions. Prove convergence after termination at every boundary from local enqueue through acknowledgment and checkpoint.

**Exit test.** Two real clients edit offline, reconnect in reverse order, lose a reply, restart mid-page and converge. Repeat with revoked access and a restored generation. No duplicate committed requests, silent skips, cross-tenant disclosures or automatic replay into a new history.

### 2. Measured capacity and operations

* On a separate load generator, sustain 10,000 TLS sessions for at least 24 hours on a two-core server. Start with 100 rooms of 100 users, one 256-byte durable message per room per second and 5% intermittently slow peers. Report offered, admitted, committed and delivered rates separately. Include room skew, 10× bursts, mass reconnect and 1% packet loss. Use production-like disk and a subset shaped to 64 kbit/s with 400 ms round trips. Test game traffic separately. Sweep load until overload is visible.
* At nominal load, target a server p99 queue plus commit time below 100 ms and p95 delivery below 1.5 s for healthy recipients on the shaped profile for a new small message. Keep the two-core quota and target average CPU below 1.4 cores. Measure memory after warmup and require no unbounded growth. Use 128 MiB as a comparison point, not a deployment limit. Measure server-only cgroup peak including TLS and kernel buffers and budget headroom above the observed peak before advertising capacity.
* Monitor queue bytes and age, transaction latency, WAL growth and checkpoint progress, oldest cursor lag, retries, rejected writes, slow-client disconnects, per-room fan-out, client-reported apply latency, backup age and restore duration. Do not log message contents, credentials or per-user metric labels. Trace one request ID through admission and commit. Alert immediately on corruption, loss of write authority or failed restore verification.
* Keep all history until snapshots and retry semantics are designed. Current replay compares original delta bytes. Deleting the log invalidates receipts and can reset the head. Before compaction, persist a monotonic room head, snapshot watermark, retained floor and independent receipt evidence. Define a retry horizon and reject expired operations explicitly. Test catch-up from before the floor and abandonment of partial snapshots.

**Exit test.** A checked-in run report shows the complete latency distribution, memory plateau, peak network demand, bounded queues and recovery after overload. No known unclassified storage failures remain. Establish a minimum supported hardware profile from these measurements.

### 3. Customer data and failover

* Deploy the replicated storage path, fence obsolete owners, verify leadership before accepting writes and exercise database/region failures. Treat asynchronous notifications as hints. Keep the durable log authoritative.
* Upload encrypted immutable backups to a separate account with retention controls. Use protected manifests, independent credentials and recovery keys. Rehearse restore on a fresh machine, record the missing acknowledged tail and the time until a client can resume. Define the permitted regional recovery point and outage duration before launch.
* Test disk exhaustion, process kills, simulated power failure, lost standby, permission revocation, schema upgrade and rollback. Canary by tenant. Fence either side of a cutover before switching routes. Halt rollout on a single lost acknowledgment-backed write or isolation failure. Preserve evidence and recover the authoritative history before reopening traffic.

**Exit test.** Lose the active volume immediately after a receipt. A replacement must return that same receipt and payload with the original ID. The former owner must refuse further writes. Perform a separate disaster restore and demonstrate rejection of stale clients.

## Keep application guarantees separate

Ship chat and presence first. Documents need an actual merge engine, concurrent edits to the same ranges, undo and snapshot compatibility tests. Games need server-authoritative validation, tick deadlines, prediction and reconciliation. Position and cursor updates expire and can be superseded. Do not let retransmission of an old durable message stall motion indefinitely. Measure a separate unreliable transport where latency requires it.

For implementation details see [SQLite WAL](https://sqlite.org/wal.html), [online backup](https://sqlite.org/backup.html), [PostgreSQL synchronous replication](https://www.postgresql.org/docs/current/warm-standby.html#SYNCHRONOUS-REPLICATION), [Linear's delta read path](https://linear.app/now/rebuilding-delta-sync-read-path), [Yjs update semantics](https://docs.yjs.dev/api/document-updates).
