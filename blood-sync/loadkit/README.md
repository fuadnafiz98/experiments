# LoadKit

Use Node 24 to test an HTTP or WebSocket application you control. The driver schedules actions by user, checks replies through a small JavaScript adapter and merges worker histograms. It measures protocol behavior. A browser's rendering, input latency and mobile radio need separate tests.

## Start in a disposable sandbox

From this directory run these commands. Change the run ID for each new test. The demos create memory-only services bound to 127.0.0.1 and close them afterwards.

```bash
npm ci --ignore-scripts
npm test
node distributed.test.mjs
node cli.mjs plan scenarios/million.json
node demo.mjs scenarios/http.json runs first-http
node demo.mjs scenarios/sockets.json runs first-game
node demo.mjs scenarios/million.json runs first-million
```

Open report.html locally. Select a bundled run or load your own *-summary.json. The raw worker files contain the integer-millisecond histograms. Keep the plan and the adapter revision with them. Use a fresh output directory and private credentials for every campaign.

| Mode | Connection model | Meaning of one successful action |
|---|---|---|
| http | Per-worker keep-alive pool, up to parallel requests | Application predicate verified on a response |
| socket | One authenticated WebSocket per identity when the adapter supplies credentials | A matching response verified on the user's socket |
| shared | Several identities per channel, with optional batching | The adapter has checked every result in the batch |

The included million.json uses four generators with 16 channels each. It registers 1,000,000 identities, then sends one chat, two line replacements, two movements and one cursor position per user. Each 100-user request carries 100 explicit input values. All six changes are processed in sequence per user. The app checks socket ownership, applies a bounded chat log per room, updates independent versioned lines, validates one-step moves and records cursor positions. It checks the final minimum and maximum version across the entire population. This fixture has no disk, fan-out, rich text conflicts or real physics. To test those, target your actual application. A round spreads user actions over the configured interval. 200,000 actions/s here means 2,000 batches/s, with all users present throughout.

## Connect your application

Copy a scenario JSON and its .mjs adapter together. Adjust the phases, response assertions and authentication for your own synthetic environment. Start with a low rate. Set LOAD_ORIGIN to an HTTP(S) origin with no path or credentials. The WS transport selects WS or WSS from that origin. Set LOAD_CA to a private PEM trust anchor when needed. Use trusted adapter code only. It runs with the worker's privileges. Keep secrets in restricted per-worker files.

```bash
LOAD_ORIGIN=http://127.0.0.1:8080 node cli.mjs local scenarios/http.json runs trial1
```

* An adapter exports create({p, shard, run}). Its encode(ctx, channel) returns {body, path, headers, method} for HTTP or {body} for WebSockets. The context contains first (zero-based global user ID), count, name, phase, round, step and id. Rounds reset each phase, steps advance globally. Scope request IDs to the run for persistent stores. Return true from verify(ctx, reply) only after confirming the expected effect. A status code alone rarely proves a write. HTTP replies contain status and a Buffer body.
* For WebSockets supply open(channel) returning {path,headers,initial}. The optional initial is sent on open. The optional handshake(channel, bytes, binary) validates the first message. parse(channel, bytes, binary) returns an object with the matching id, or null for a recognized unsolicited event. For broadcast protocols track recipients or application state separately. The included Blood adapter measures durable receipts. The service soak.mjs test tracks event receipt per subscriber.
* A channel has index and first. For shared mode the batch starting at shard.first + k × batch uses channel k modulo channels. Handle the shorter last batch. The app must support shared connections explicitly. Each worker gets a disjoint range [first,end). Set batch to 1 to disable batching.
* Each phase specifies name, rounds and roundMs. All users act once per round. Use multiple phases for rising rates, bursts and recovery. Each worker opens up to 32 handshakes at once. connectPerSecond sets its target ramp. parallel limits outstanding requests per worker, with only one outstanding request per user. timeoutMs bounds responses, maxLagMs bounds late dispatch, maxScheduledP99Ms optionally enforces a latency limit on every phase. Messages are limited to 1 MiB. Saturated or late slots count as skipped. Failures are not silently retried.
* latencyMs contains p50, p95 and p99 from dispatch to verified response. scheduledMs includes generator delay. lagMs measures scheduling delay across all offers. A whole batch shares a latency sample, weighted by its user count. Failed responses and timeouts are counted separately. Histograms merge by count. The CLI fails on skipped, failed or mismatched actions, missing identities, unexpected replies, disconnects or a missed latency gate. A missing worker invalidates the run. Application payload bytes exclude TLS and HTTP overhead. CPU measures workers during the phase schedule, peak RSS includes setup and the sum of peaks can overstate simultaneous RAM.
* Stop a local campaign with Ctrl+C. Across hosts, stop the worker jobs in your scheduler. Revoke test credentials after testing. Do not mix test and production data.

## Distributed campaigns

Run plan before loading any system. The socket example assigns 10,000 users each to 100 workers. With a ten-minute round it offers about 1,667 writes/s globally. It requires a separately sized service and routing fleet. One default Blood gateway accepts at most 12,000 connections. A million authenticated sessions were **not** opened in the local trials. Measure a small shard first, then budget client and server memory, network egress, storage, available source ports, file descriptors, load balancer quotas and failure headroom. Multiple workers behind a shared NAT can exhaust ports to one origin.

For a non-loopback origin, use HTTPS and expose a temporary opt-in file on the dedicated test ingress at /.well-known/loadkit. The expected JSON object contains plan (the hash printed by plan), run (your run ID) and until (expiry in Unix milliseconds beyond the scheduled end plus the response timeout). The workers read it before opening connections. This check is an operational guard, not access control. Only use infrastructure you have permission to load. Revoke the file afterwards. Keep one origin in a run and use tenant-aware routing at that ingress.

```bash
node cli.mjs plan scenarios/blood-million.json
# Supply the same RUN and START_MS to all workers. INDEX is unique from 0 to 99.
# LOAD_USERS points to the local shard's ordered enrollment JSON.
node cli.mjs worker scenarios/blood-million.json runs "$RUN" "$INDEX" "$START_MS"
# Collect worker JSON files into one directory and run once.
node cli.mjs merge scenarios/blood-million.json runs "$RUN"
```

Use synchronized clocks and a common Unix millisecond start within the next hour, leaving enough time for every TLS connection to open. The local coordinator uses a ready barrier instead. Distributed workers start independently. A failed worker does not stop its peers, so monitor all jobs and abort the campaign if any exit early. The merger requires one result for every shard, with matching run, plan, target and epoch. Results are unsigned. Transfer them over a trusted channel. The plan fingerprint covers normalized settings and the direct adapter source. Deploy identical engine and dependency versions everywhere.

For the Blood example provision u0 through u999999, grant each user r followed by floor(index / 100) and distribute just that worker's ordered [{user,token}] array via LOAD_USERS. The disposable 10,000-connection example creates its own enrollment. It needs the complete source bundle with the adjacent sync package, its npm dependencies, the compiled Blood worker and a file descriptor limit above 10,000 per process.

```bash
node blood-demo.mjs scenarios/blood.json runs blood-trial
```
