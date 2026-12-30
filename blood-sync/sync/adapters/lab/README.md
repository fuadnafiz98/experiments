# Blood Sync reliability lab

Use Node 24, Linux and the native Blood worker. Run commands from `sync/adapters`. The release ZIP includes runtime dependencies and a Linux x86-64 worker. For a fresh build see the parent README. All generated rooms, credentials and worker processes are disposable. No remote service or cloud account is required.

## Quick regression

```sh
npm run test:reliability
npm run test:mutate
```

The first command runs small fuzz, document, crash and actor workloads. It compares two independent sets of schedule and log digests. The second runs the unmodified tests first, then applies 32 named single changes to temporary source copies. It exits unsuccessfully if any survive. Read the failure reason before counting a kill. The score covers those selected changes only. A syntax error, process timeout or missing import is a runner failure.

## Seeded actor simulation

```sh
node lab/simulate.mjs 1 128 > /tmp/first.json
node lab/simulate.mjs 1 128 > /tmp/second.json
cmp /tmp/first.json /tmp/second.json
TRACE=/tmp/trace.json node lab/simulate.mjs 37 1
```

Inspired by [TigerBeetle's VOPR](https://github.com/tigerbeetle/tigerbeetle/blob/main/docs/ARCHITECTURE.md), the harness drives production code from a controlled environment. A seeded xorshift generator chooses actions, delays, partitions and failures. Order is by virtual tick and then enqueue order. Client actors use the real Node Replica, file-backed local SQLite outboxes and a deterministic request ID source. Two logical rooms use the real Blood worker through the Rooms adapter. The harness replaces WebSocket transport with a virtual RPC scheduler. The real gateway is exercised separately. Native operations are awaited serially so completion speed never decides the next event. Host thread interleavings, actual disk timing, TLS, token expiry and timer implementations are outside the deterministic boundary.

Each client may have one request in flight. Replies can arrive out of order across clients. Faults include dropped requests, dropped replies after commit, duplicate submissions, conflicting batches, malformed receipts, isolation and local SQL transaction aborts. A client reopens its database after an injected error. The server also performs a clean close and reopen. A separate process-kill campaign exercises abrupt failures.

An independent ledger checks per-writer FIFO, one sequence per request, exact page bytes, monotonic cursor, prefix correctness, outstanding writes and rollback. Once faults stop, two fair sync passes must empty every outbox and converge on every committed byte within a 20,000-event bound per seed. The digest covers the event trace and final room logs. A failed schedule saves failure-SEED.json in the current directory and prints a replay command. TRACE is intended for a single seed. Reproducibility requires the same code and runtime.

## Larger local campaigns

```sh
node lab/fuzz.mjs 79 100000
node lab/documents.mjs 1 128
node lab/crash.mjs 40 175
node service/burst.mjs 3000 --restart
node service/burst.mjs 4000 --restart --adaptive
env -u CANARY_CONFIG USERS=10000 ROOMS=100 TEST_REFUSALS=1 BURST=10 SECONDS_TO_RUN=30 NET_LOSS=0 SHAPE=0 node service/soak.mjs
```

- Fuzzing compares grid queries to a brute-force oracle, checks codec round trips, mutates motion frames and checks transactional rejection of malformed pages. Some changed bytes encode a different valid motion update. The codec has no integrity guarantee. The test allows valid changes and checks state invariants.
- Documents exercises six offline Yjs replicas per seed, Unicode, overlapping insertions and deletes, state-vector updates, random delivery order, duplicates and restored documents. It compares text and state vectors to a canonical replay.
- Crash testing dispatches 32 pending groups per round, kills only the disposable worker after a seeded completion, reopens SQLite and retries all groups with identical keys. Acknowledged transactions must survive. Ambiguous transactions may have committed or rolled back, always as a unit. Exact counts vary with OS scheduling. This does not simulate loss of a host or drive.
- Burst uses one local authenticated TLS socket per writer in a hot room. Restart kills the worker after all receipts, reconnects every fifth client, replays its write and compares every delivered payload to receipt order. Adaptive opts into larger backlog pages. Whole-process peak RSS includes the load driver and excludes separate workers. These runs need at least 2 × clients plus headroom in open file descriptors.
- Soak uses separate Node processes and a 100-room topology. It counts event notifications. Only one writer per room submits writes. It pauses selected readers and schedules reconnects. The link model adds a hypothetical delay to a separate statistic. It does not impose physical 3G conditions.

Review the raw results in results/. In the worker tests, intentional wrong-generation fixtures emit Blood errors. Assertions verify that these histories are refused.

## Repeatable browser and gateway tests

From sync/adapters, use Node 24, Chromium, and dependencies installed in pixelroom and sync/adapters. The workflow at .github/workflows/blood-reliability.yml runs on pushes, pull requests, manual triggers and a daily schedule after the project is committed to a GitHub repository with Actions enabled. This workspace has no configured Git remote. The workflow verifies the supplied Linux worker against the checked-in source and binary digests. After a trusted native rebuild, regenerate lab/native.sha256 with `sha256sum build/worker ../../workspace.blood ../../worker/*.blood ../../worker/writer/*.blood ../*.blood ../sqlite_bridge.c > lab/native.sha256`. This is a consistency check, not a reproducible build proof.

```sh
SEED=482017 RUNS=8 npm run test:ci
node lab/gateway-clock.mjs 1 32
node ../../pixelroom/browser-clock.mjs 32 1
SHRINK=1 node lab/simulate.mjs 37 1
```

With no SEED the CI script chooses one at random and writes it to lab/run/replay.txt. Each gateway scenario uses real loopback TLS sessions, native storage, explicit arrival barriers, a virtual wall clock, manually stepped dispatch and heartbeat expiry. Socket ordering outside those barriers, OS scheduling, authentication token randomness and process timings are excluded from the digest. The browser uses real Chromium and IndexedDB with virtual WebSocket responses, timers, request IDs, backoff and logical time. The two test boundaries are independent.

The reducer deletes chunks and then individual events while checking the same failure signature. A failing actor run with SHRINK=1 writes minimal-SEED.json. Replay it with `REPLAY=minimal-37.json node lab/simulate.mjs 37 1` for seed 37. Event indices refer to initial scheduled workload events. Removing events can change subsequent fault draws. The reducer checks the signature again after minimization. A duplicate-commit negative control in the Chromium suite checks that the eight-step case reduces to one lost receipt. The reducers find locally irreducible examples, without guaranteeing a global minimum.

## Scale and HA

From loadkit, run `node durable-million.mjs results native1` with a fresh run ID. Four generator processes share 64 local sockets. The benchmark reference application groups 100 logical users per operation and uses native receipts before responding for chat, document and game events. Cursors stay ephemeral. The harness stops and reopens four shards and independently checks the original five million values. This fixture uses synthetic operations and skips the individual-user TLS gateway. For the planned separate-session experiment see loadkit/scenarios/blood-million.json and the LoadKit distributed runbook.

From sync/adapters/service, run `node failover.mjs` and `node failover.mjs --split` with PostgreSQL 17 tools on PATH as a non-root user. Both use temporary databases restricted to private Unix sockets. The split variant promotes the replica before retiring the old primary, verifies that neither database has synchronous write authority and stops the former primary before establishing a replacement standby. The service still needs an external fencing mechanism across hosts.

For an independently provisioned drill, `node observe-ha.mjs /path/to/observer.json` samples roles through verified TLS with a read-only PostgreSQL session. Configuration requires generation, samples, and a nodes array. Each node needs distinct host, port, user, database, caFile and passwordFile. Use a monitoring role with visibility into replication and SELECT on sync_authority. No role changes are issued. The observer returns nonzero on multiple primaries, unreachable endpoints, missing synchronous authority, generation disagreement or term regression. Snapshot sampling can miss brief transitions and cannot prove fencing.

The final gateway profile is reproducible from sync/adapters with the command below. Verify that only the disposable local fixture is used.

```sh
env -u CANARY_CONFIG USERS=10000 ROOMS=100 TEST_REFUSALS=1 BURST=10 SECONDS_TO_RUN=30 NET_LOSS=0 SHAPE=0 MALLOC_ARENA_MAX=2 node --max-old-space-size=160 --max-semi-space-size=4 service/soak.mjs
```

## Campaign files

Open results/scorecard.html or regenerate with `node lab/scorecard.mjs`. The control used comparison/gateway-before-scheduler.mjs in place of service/gateway.mjs, without allocator or heap flags. The intermediate tuned variant used a fixed 384-recipient delivery budget. Adaptive, repeat and third use a 384-recipient slice above 8,192 queued recipients and 128 otherwise. Each test included 100 injected refusals. Additional overload retries were 0, 0 and 155 in the three adaptive runs.

The reduction example results/fifo-reduced.json used seed 1 with a temporary copy of service/client.mjs reading the outbox in descending row order. It reproduces a writer FIFO assertion with three scheduled events. The original source is unchanged by mutation tests. Browser simulation used the duplicate-commit negative control and reduced eight edits to one lost acknowledgment.

The 32-seed gateway replay campaign ran before enabling the queue-dependent slice size. Its six actors fit in one slice with either size. The final configuration also passed eight new seeds in the CI command. The first 128 actor scenarios in results/simulation.json are from the preceding campaign. See results/ci for the current run.

## Comparisons

`async` holds the same small server written with lightweight tasks and with an event loop in Blood, Rust and Go. `libraries` runs Blood Sync and six other servers under one load. Each compare script waits for an idle, plugged-in machine and repeats a run when other programs used more than half a core. The core numbers fit an Intel Core Ultra 5 125U. Building needs Go, Rust, Clang, Node and network access.

```sh
lab/async/build.sh
lab/async/compare.sh /tmp/async.jsonl
lab/libraries/build.sh
lab/libraries/compare.sh /tmp/libraries.jsonl
python3 lab/async/hostile.py PORT
```

`hostile.py` checks a running `async` server with split, joined, slow and closed connections.
