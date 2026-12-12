# What Vercel runs under eve, and how to self-host the same

Research notes for the eve-python plan. Sources: the pinned upstream at
`eve-python/upstream-eve` (paths below are relative to it unless they start with
`pkg:`). `pkg:` paths are files in the npm tarballs unpacked under
`/tmp/claude-0/s/685571608077/scratchpad/vercel-pkgs/` (`@workflow/core` 5.10.1,
`@workflow/world-vercel` 5.10.1, `@workflow/world-postgres` 5.6.3,
`@workflow/world-local` 5.6.6, `@vercel/queue` 0.11.1). These are the versions
`packages/eve/package.json` and `pnpm-workspace.yaml` pin.

Tags: **[V]** verified in code or docs (with a path), **[J]** my judgment, **[W]** from the web (with a URL).

---

## 0. Summary

- eve has **two durable hosts**, not one. [V]
  1. **Workflow host**: each session is one Workflow SDK run on a "world" (local, postgres or vercel). `packages/eve/src/hosts/workflow/default-world.ts:44-62`, `docs/guides/deployment/workflow-worlds.md`.
  2. **Fenced actor host** (newer, `hosts/fenced/*`, `hosts/runtime/node-strategies.ts`). It needs only a key-value store with compare-and-swap (CAS), a pub/sub notifier, and an optional wake endpoint. Backends: SQLite, Postgres, Supabase, Upstash Redis and IndexedDB. `hosts/fenced/storage.ts:6-17`, `hosts/runtime/node-strategies.ts:153-250`.
- **Recommendation for eve-python [J]:** port the **fenced actor model** as the core. It has a small storage contract, and Postgres covers it (CAS on a `version` column plus LISTEN/NOTIFY). Treat the Workflow SDK machinery as a source of latency tricks, not as something to reimplement.
- **What gives Vercel low latency** [V]:
  - Run the turn **inside the request that received the message**. The queue is only a crash backstop (send-and-hold, or a delayed backstop wake).
  - Run steps inline in one orchestrator invocation.
  - Persist events over a WebSocket.
  - Group-commit durable stream writes.
  - Warm restarts from snapshots.
  - Prompt caching plus gateway session affinity.

---

## 1. What backs each world

### 1.1 Vercel world (`@workflow/world-vercel`)

| Piece | What it is | Evidence |
|---|---|---|
| Event log, runs, steps, hooks storage | Proprietary Vercel Workflow backend at `https://vercel-workflow.com` (or proxied through `api.vercel.com/v1/workflow`). HTTP plus CBOR. | [V] `pkg:workflow-world-vercel/dist/utils.js:42-97` |
| Event writes on the hot path | **WebSocket** "events transport", on by default. One socket per run per invocation. Only `createWorkflowRunEvent` (POST) goes over it. Reads and lists stay on HTTP. Opt out with `WORKFLOW_EVENTS_TRANSPORT=http`. | [V] `pkg:.../dist/ws-transport-enabled.js:1-80` |
| Live event feed | Subscribe over the same WS (`subscribe afterSlot`). The server pushes `run_event` frames in slot order, plus heartbeats. A gap triggers a log re-read. | [V] `pkg:.../dist/events-live-feed.js:1-50` |
| Optimistic concurrency | "In-band fence": each event write carries `expectedSeqInBand` and `eventCount`, so two orchestrators cannot both commit. eve's WorldActor refuses worlds without `capabilities.inBandFence`. | [V] `packages/eve/src/hosts/world/world-port.ts:80-100`, `hosts/world/world-actor-io.ts:183-190` |
| Queue | **Vercel Queues (VQS)**, accessed through `@vercel/queue`. Push mode: VQS POSTs to the app's callback route (`handleCallback`); polling (`PollingQueueClient`) also exists. At-least-once delivery. Visibility timeout defaults to 300 s, 30 s for holds. Retention defaults to 24 h, max 7 d. Idempotency keys apply to publish only. Batches hold up to 100 messages. | [V] `pkg:vercel-queue/README.md:7,106-185,322-343,502-520`, `pkg:world-vercel/dist/queue.js:15-19` |
| Queue internals | Built on **AWS SQS**. Per-hop redelivery delay is clamped to 5-900 s ("VQS ultimately schedules through SQS"). Regional endpoints at `https://<region>.vercel-queue.com`. | [V] `pkg:world-vercel/dist/queue.js:420-452`, README:520 |
| Per-run serialization | A spec-9 run's orchestrator messages carry `concurrencyKey = runId`. VQS keeps one active delivery per key and **coalesces** other messages into it. | [V] `pkg:world-vercel/dist/queue.js:607-625` |
| Long waits | A handler returning `{timeoutSeconds}` leaves the message unacknowledged, so VQS redelivers it later. `0` means an immediate "handoff" that does not count as an attempt. Timers longer than 23 h are chained. | [V] `pkg:world-vercel/dist/queue.js:168-242` |
| Send-and-hold | `send(..., {experimental_hold})` claims the message for this process. The sender runs it at once via `consume()` and the hold renews every ~10 s. If the process dies, VQS delivers the message about one visibility timeout later. | [V] `pkg:vercel-queue/README.md:404-470` |
| Streams (session event stream, token deltas) | The Workflow "streams" API on the same backend. Writes are HTTP PUT over an HTTP/2 dispatcher, batched with `writeMulti` (up to 1,000 chunks). Live reads are a long-lived GET (v3) that errors on the server's 2-minute limit, and the client reconnects from the next chunk. No Redis. | [V] `pkg:world-vercel/dist/streamer.js:1-60`, `pkg:workflow-core/dist/flushable-stream.js:6-52` |
| Hooks and wakeups | Hooks are rows in the backend resolved by token (`hooks.getByToken`). A hook payload is an event (`hook_received`) plus a queue message to the run. | [V] `hosts/world/world-port.ts:35-41,113-115` |
| Snapshots | VM-heap snapshots (QuickJS). A run resumes from a snapshot instead of replaying the full log. Compression and encryption happen in core. Oversized snapshots are skipped and the run replays fully. | [V] `pkg:world-vercel/dist/snapshots.js:21-44`, `pkg:workflow-core/dist/runtime/constants.js:260-272` |

### 1.2 Postgres world (`@workflow/world-postgres`)

- **Queue: Graphile Worker** (`graphile-worker` 0.16.6) on the same database. [V] `docs/guides/deployment/workflow-worlds.md:34`, `pkg:world-postgres/package.json` deps.
  - Graphile Worker uses LISTEN/NOTIFY on job insert. The project reports under 3 ms from schedule to execution. Delayed and retried jobs depend on polling. [W] https://worker.graphile.org/docs, https://worker.graphile.org/docs/faq
  - Poll interval defaults to 500 ms. Concurrency defaults to 50 per process. Pool size should be at least concurrency + 2. [V] `workflow-worlds.md:69-79`
- **Storage:** Drizzle schema in schema `workflow` (`workflow_runs`, events, steps, hooks, invocations). [V] `pkg:world-postgres/dist/drizzle/schema.js`, `postgres-multi-deployment.md:58-63`
- **Streams:** rows in Postgres plus `pg_notify` on write. Readers `LISTEN` on a dedicated client, reconnect after 1 s, and re-read after a reconnect because notifications sent during the outage are lost. [V] `pkg:world-postgres/dist/streamer.js:62-300,483`
- **Crash recovery:** job-lock heartbeats. Stale locks are released after `jobLockStaleSeconds`, so redelivery takes about 1.5 windows: about 45 s at 30, or about 8 min at the default 300. Startup re-enqueues active runs. [V] `pkg:world-postgres/README.md:440-442`
- **Optional `WORKFLOW_POSTGRES_INVOKE`** delivers hook input synchronously. eve says to leave it unset. [V] README:452-468, `postgres-multi-deployment.md:23`
- **Deployment pinning:** `WORKFLOW_POSTGRES_DEPLOYMENT_ID` with per-deployment job prefixes. [V] `postgres-multi-deployment.md`

### 1.3 Local world (`@workflow/world-local`)

- Storage is SQLite (`node:sqlite`, built into Node) under `.eve/.workflow-data`. [V] `pkg:world-local/dist/db/driver.js:2-10`, `workflow-worlds.md:12,24`
- The queue lives in process. It HTTP-POSTs to the app's own flow route, authenticated with a key file. Retries come every 5 s for the first 32 attempts, then back off to 1 min. [V] `pkg:world-local/dist/queue.js:37-98`
- Streams use an in-process EventEmitter, with a **100 ms poll** for other processes. [V] `pkg:world-local/dist/streamer.js:12-30,298`
- Single process only. [V] `workflow-worlds.md:26-30`

### 1.4 eve's own fenced actor host (no Workflow SDK)

- **Storage contract:** `get`, `cas(key, expectedVersion, value)`, `delete`, `list(prefix)`. [V] `hosts/fenced/storage.ts:6-17`
- **Postgres implementation:** one table `(key text PK, value text, version bigint)`. CAS is `UPDATE ... WHERE version=$3`. [V] `hosts/storage/postgres-storage.ts:44-66`
- **Wakeups:**
  - Postgres LISTEN/NOTIFY on channel `eve_session_events`, or Redis pub/sub for Upstash. [V] `hosts/storage/postgres-pubsub.ts:64-135`, `node-strategies.ts:73-80`
  - An authenticated HTTP wake endpoint (`wakeSecret`) for a cron or queue pinger: `wake(sessionId)` and `wakeDueSessions()`. [V] `node-strategies.ts:110-175`
- **Leases:** 30 s by default, renewed every lease/3. A 5 s handover reserve before `maxDurationMs`. Alarms are scanned from an index. [V] `hosts/fenced/actor-shared.ts:35-37`, `fenced-actor.ts:170-174,404,699`
- **Large values** spill to a blob store. [V] `hosts/storage/blob-spill-storage.ts`
- **Token deltas are not persisted:** progress events go to in-memory live listeners, and only committed lines are stored. [V] `hosts/fenced/session-lines.ts:218-250`, `hosts/runtime/fenced-strategy.ts:144-170`

---

## 2. Latency techniques

### 2.1 Workflow SDK (`@workflow/core` 5.10.1), all default ON unless noted

| Technique | Effect / number | Evidence |
|---|---|---|
| Single-orchestrator runs (spec 9/10) | One orchestrator invocation per run at a time. Steps run **inline** in it, so there is no queue hop per step. | [V] `workflow-worlds.md:108`, `pkg:core/dist/runtime/constants.js:175-200` |
| `MAX_INLINE_STEPS=3` (up to 16) | Parallel steps run inline. `step_created` is folded into `step_started`, which saves N queue round trips on fan-out. | [V] constants.js:174-185 |
| Turbo mode on the first delivery | Writes `run_started` without awaiting it, skips the initial log load, and starts inline step bodies before their start event commits. 99.99% of first deliveries arrive within 6 s on Vercel. | [V] constants.js:340-385 |
| Run-ahead (depth 10) | The orchestrator keeps deciding up to 10 steps ahead of unconfirmed writes. | [V] constants.js:516-527 |
| Retained VM | Within one invocation, new durable events are appended instead of rebuilding the VM and replaying the log. | [V] constants.js:279-291 |
| QuickJS baseline snapshot | VM start drops from ~77 ms to ~3 ms for a 1.3 MB bundle. | [V] constants.js:260-272 |
| Linger 5 s | After a pass, a delivery that waits on hooks stays alive 5 s, so a quick reply is processed without a queue round trip. | [V] `pkg:core/dist/runtime/spec9/live-feed.js:72-74,145-156` |
| Queue delivery latency | "About 1.5 s at p99", which is why linger and rate-wait exist. Log-tail poll: 2 s without a live feed, 10 s with one. | [V] live-feed.js:11,34,75-81 |
| Batching of event writes | 16 events per batch; 64 on the awaited creation path. Durabench at 64 branches: median `step_started` went from ~570 to ~460 ms after `run_started`. | [V] constants.js:589-628 |
| Stream group-commit | Flush window 0 ms: the first chunk goes out at once, and chunks that arrive while a write is in flight form the next batch. A fixed window would add ~20% on a ~50 ms RTT. | [V] `pkg:core/dist/serialization.js:1041-1054` |
| In-band write resend | Unknown-outcome writes are resent with the same fence count: backoff from 250 ms to 4 s, within a 60 s window. | [V] constants.js:158-173 |

**Round trips per eve step on Vercel [J], from the code above:** with steps inline, a warm eve step (one model call plus inline tools) costs:

- one awaited `step_started` write over the WS (none in turbo),
- one `step_completed` write,
- stream chunk writes that overlap the model stream.

There is no queue hop. Queue hops happen only on cold starts, timers, hook resumes after the linger ends, and handoffs.

### 2.2 eve on top

| Technique | Detail | Evidence |
|---|---|---|
| Drive in the request, queue as backstop | Uses `experimental_hold` when the world supports it. Otherwise it drives inline and enqueues a **delayed backstop wake** (delay = lease seconds, idempotency key per fence). | [V] `hosts/world/world-actor.ts:1247-1280` |
| Checkpoint batching | `experimental.workflow.modelCallsPerStep` (default 1) puts N model+tool cycles in one step. The batch ends before any wait. Trade-off: more work is replayed after a crash. | [V] `docs/_parts/agent-config/workflow-and-retention.md:38-68` |
| Eager tool execution | `experimental.eagerToolExecution` starts auto-approved inline tools as each `tool-call` part arrives in the stream. If the stream fails after an eager call ran, an interrupted-attempt note is added. | [V] same file:128-145, `execution/tool-port/eager-inline-calls.ts` |
| Speculative resource prewarm | On `tool-input-start`, eve opens the sandbox, coalesces token fetches, and prewarms MCP connections before the tool input is complete. | [V] `execution/model-port/call/tool-prewarm.integration.test.ts:104-227` |
| Session prewarm | `POST /eve/v1/session` with no message creates the run and waits. `useEveAgent({prewarm:true})` also starts the sandbox. `sessions.prewarm(id)` moves an idle session to the current deployment. | [V] `docs/concepts/sessions-runs-and-streaming.md:27-33,140`, `hosts/workflow/runtime/session-prewarm.ts` |
| Sandbox templates | `prepare` runs once per template (Vercel snapshot, Docker image, or just-bash FS) at `eve build`. Sessions start from the snapshot, and from eve's default image they run no setup. Idle stop after 5 min. Resume restores files, not processes. | [V] `docs/sandbox/index.mdx:121-141,228-240`, `docs/sandbox/vercel.mdx:66-93` |
| Vercel Sandbox | Each sandbox is a Firecracker microVM. Snapshots are filesystem-only. p50 restore is ~250 ms; snapshot creation is under 0.4 s median. | [W] https://vercel.com/docs/sandbox/concepts, https://vercel.com/blog/optimizing-vercel-sandbox-snapshots |
| Delta coalescing | Stream emission coalesces progress events while a write is in flight (up to 64 events or 64 KB). | [V] `execution/model-port/stream/emission.ts:53-54,220` |
| Deltas in storage? | **Workflow host: yes.** Progress records (text and reasoning deltas, tool-input deltas) are written to the durable run stream, marked as non-state. **Fenced host: no**, they are in-memory fan-out only. | [V] `docs/concepts/sessions-runs-and-streaming.md:51-59`, `hosts/workflow/session/entry.ts:70`, `hosts/fenced/session-lines.ts:245-249` |
| Steering | A new message cancels generation that has not produced output and applies within the same turn. | [V] `execution-model-and-durability.mdx:121-123` |
| Hot-path trimming | Cached lowered tool schemas and envelope measurements, native UTF-8/base64/SHA-256, no redundant projection work. | [V] `.changeset/perf-turn-runtime-hotpaths.md`, `execution/model-port/request-envelope.ts:7-35` |
| Token cache | Model and connection tokens come from an in-process cache, so a warm process makes no token request. | [V] `docs/agent-config.md:239` |
| AI Gateway | Session affinity routes calls back to the provider that holds the prompt cache. `gateway.sessionId` is set to the conversation id. | [V] `docs/agent-config.md:57-75` |
| Startup benchmark | `packages/eve/scripts/benchmark-startup.mjs` (mock model, N tools). No checked-in ms results found. | [V] |

**Connection reuse:** eve does not tune an HTTP agent for providers itself. It relies on the AI SDK and undici defaults, which keep connections alive. [J] No custom keep-alive code turned up in `execution/model-port`.

---

## 3. Reliability ("accuracy") techniques in the default harness

`defaultEveHarness` = the recovery layers, then length continuation, missing final output, compaction, and HITL answer policies. [V] `execution/core/default-harness.ts:66-75`

| Layer | Behavior | Evidence |
|---|---|---|
| `compact-on-overflow` | On a context-overflow error, compact once and retry. | [V] `execution/model-port/default-policies.ts:26-38` |
| `degrade-images` | If the provider rejects images, strip inline images from history and retry. | [V] same:39-53 |
| `max-output-tokens` | If the provider rejects `maxOutputTokens`, retry with the allowed cap and remember it per model. | [V] same:54-80 |
| `unsupported-provider-tools` | Disable rejected provider tools (for example `web_search`), add a system note, and cache the result per model. | [V] same:81-116 |
| `empty-response` | Up to 3 retries with a nudge that includes the reasoning tail. Uses reasoning "low" when the cutoff was `length`. Tells the model not to repeat side effects. | [V] same:117-137,165-178 |
| `retry` (transport) | 5 attempts. Backoff starts at 500 ms, doubles, adds ~250 ms jitter, caps at 30 s, and honors `retry-after(-ms)`. Gateway stream timeouts get 2 attempts. | [V] `execution/model-port/call/retry.ts:10-71` |
| Length continuation | Up to 3 "continue where you stopped" prompts when output hits the length limit. | [V] `default-harness.ts:21-55` |
| Missing final output | 2 retries when an `outputSchema` reply is missing. | [V] same:57-61 |
| Tool input validation | Invalid JSON, schema issues and unknown tools come back to the model as an error result (max 500 characters) instead of failing the turn. | [V] `execution/tool-port/tool-call-input-errors.ts:16-50` |
| Tool history repair | Dangling tool calls get a synthetic result: "execution outcome is unknown; verify external state". Duplicate and provider-executed IDs are protected. Call IDs are made unique. | [V] `execution/model-port/tool-history-repair.ts:7-50`, `call/unique-call-ids.ts` |
| Crash recovery semantics | Completed steps are replayed from the record. Tool calls already started are not re-run; the model sees their status. Open work ends `abandoned`. The turn fails after 3 interrupted steps. | [V] `execution-model-and-durability.mdx:71-97` |
| Semantic error rules | Provider, gateway, sandbox and workflow errors map to actionable messages and hints. | [V] `execution/model-port/semantic-errors/rules/*.ts` |
| Prompt caching | Anthropic `cacheControl` / Bedrock `cachePoint` markers (5 min or 1 h), Gateway `caching:auto` with anchor index 0, OpenAI `promptCacheKey` = SHA-256 of the session id. Prompt layout puts the **shared base system prompt first**, with per-session dynamic sections after it, so sessions share the cache. | [V] `execution/model-port/prompt-cache.ts:6-60`, `docs/_parts/agent-config/runtime-limits-and-caching.md:23-60`, `docs/agent-config.md:57-75` |
| Compaction | Starts at 0.9 of the context window. Keeps the last ≤20k tokens (or half the threshold) verbatim, with tool results cut to 2,000 characters. An updated summary replaces the previous one. After compaction the session moves to a fresh run to keep the log bounded. | [V] `docs/concepts/default-harness.md:13-40` |
| Tool search | `eve__search` / `eve__tool` / `eve__skill` expose deferred tools, connections and skills, keeping the first prompt small (first step ~1.5k input tokens on GPT, ~3.1k on Claude). | [V] `docs/concepts/_parts/built-in-tools/discovery-tasks-and-opt-in.md`, `apps/docs/lib/evals/eve-benchmark.json` |
| Output caps | `bash` keeps the last 2,000 lines or 50 KB per stream, with the full output saved to a file. `offloadContent` writes results over 20 KB to the sandbox. | [V] `docs/concepts/built-in-tools.md:46-72`, `research/offload-content.md` |

**Measured outcome** (DeepSWE-lean, 12 tasks × 3 attempts). [V] `apps/docs/lib/evals/eve-benchmark.json`

| Model | eve | opencode | pi | fx |
|---|---|---|---|---|
| gpt-6.2-sol, resolve rate | **0.94** | 0.81 | 0.75 | 0.83 |
| claude-sonnet-5.5, resolve rate | 0.75 | 0.72 | 0.67 | **0.78** |

Every harness reached a cached-token share of 0.93-0.97. eve's p50 trial latency was 435 s on GPT and 253 s on Claude.

**What matters most [J]:**

1. A small first prompt plus deferred tool search.
2. A stable, cache-friendly prompt layout, with the shared prefix first and caching on by default.
3. Turning tool and input errors into model-visible results instead of turn failures.
4. Empty-response and length recovery.
5. Honest "unknown outcome" repair after a crash.
6. Bounded tool output.

The provider-quirk layers (images, max tokens, provider tools) prevent hard failures but rarely change the score.

---

## 4. Open-source self-hosted equivalents

| Vercel piece | Self-hosted pick | Why (one line) |
|---|---|---|
| Vercel Workflow backend (events, runs, steps, hooks) | **Postgres**: the eve fenced KV+CAS table, or an append-only `events` table with `(run_id, seq)` PK as the fence | The `version`/`seq` check gives the same in-band fence; one DB to operate. [J] |
| Vercel Queues (SQS-backed, push, at-least-once, concurrency key) | **Postgres job queue with LISTEN/NOTIFY + `FOR UPDATE SKIP LOCKED`** (Procrastinate for Python, or pgmq). Use NATS JetStream at very high scale. | Graphile-style pickup in under 3 ms with no extra service. Procrastinate is the asyncio Python analogue of Graphile Worker. [J], [W] https://worker.graphile.org/docs |
| Send-and-hold / drive-in-request | **Run the turn in the API process that received the message, after a durable delayed backstop job** (run_at = now + lease) | This is eve's own fallback path (`world-actor.ts:1272-1279`) and needs no broker feature. [V]/[J] |
| Concurrency key per run | Session lease row (`lease_expires_at`, `fence`) updated by CAS, or `pg_try_advisory_lock(hash(session_id))` | One driver per session; the fence rejects a stale driver. [J] |
| Timers / alarms (`delaySeconds`) | Job `run_at` column plus an alarm-index scan (eve's `scanAlarmIndex`) | Delayed jobs need polling anyway; a 0.5-1 s poll is fine for timers. [V] `hosts/runtime/fenced-strategy.ts`, [J] |
| Durable session event stream | **Postgres `session_lines` table + NOTIFY** (Redis Streams `XADD`/`XREAD BLOCK` if you outgrow it) | Lines are already the durable record; NOTIFY gives push and re-reading by position handles gaps. [J] |
| Token deltas (progress records) | **In-memory fan-out plus Redis pub/sub or NATS core** for cross-process readers; do not persist | Copies eve's fenced host design; deltas carry no state, and committed lines are the recovery path. [V] `session-lines.ts:245`, [J] |
| Stream live-read with reconnect | SSE/NDJSON with a `startIndex` cursor and heartbeats | Already eve's public protocol (`$eve` heartbeat, `lease-ended`). [V] `sessions-runs-and-streaming.md:51-65` |
| Large payload storage (blob) | S3-compatible (MinIO, SeaweedFS) behind eve's blob-spill threshold | eve spills large values to a blob store already. [V] `hosts/storage/blob-spill-storage.ts` |
| Vercel Sandbox (Firecracker, FS snapshots, ~250 ms restore) | **Firecracker via Kata Containers or Firecracker-containerd**; for simpler setups **gVisor (runsc) + Docker with prebuilt images**; sprites/E2B-style self-host if acceptable | Firecracker matches the isolation model; image or overlay snapshots match eve's "template per build, files persist, processes don't". [W] https://vercel.com/docs/sandbox/concepts, https://github.com/firecracker-microvm/firecracker/blob/main/docs/snapshotting/snapshot-support.md |
| Sandbox persistence between turns | Per-session volume (overlayfs upper dir or ZFS/btrfs snapshot) and stop after 5 min idle | Resume restores files, not processes, which is the same contract as eve. [V] `docs/sandbox/vercel.mdx:68`, [J] |
| Fluid compute / long functions | Long-lived async workers (uvicorn plus a worker pool) | No function deadline, so the handover and linger logic shrinks to lease renewal. [J] |
| QuickJS snapshot / retained VM | Not needed: keep the session's state in a Python process, and checkpoint the session record (not a VM heap) | The fenced host stores a JSON session record, not a replay log. [V] `hosts/fenced/session-record.ts`, [J] |
| AI Gateway (routing, affinity, caching, spend tags) | **LiteLLM proxy** (or direct provider SDKs) with sticky routing per session, plus explicit cache markers | Affinity matters for cache hits; LiteLLM supports routing and fallbacks. eve already places explicit markers for direct models. [J] |
| Vercel OIDC / Connect token cache | In-process TTL cache per credential | Same as eve's warm-process behavior. [J] |
| OTel (`@vercel/otel`) | OpenTelemetry Python SDK plus an OTLP collector | Standard. [J] |

### Minimum viable stack for eve-python [J]

- **Postgres only:**
  - KV+CAS table for session records.
  - `session_lines` table plus NOTIFY.
  - A job table with `SKIP LOCKED` and LISTEN wakeups for backstop wakes and alarms.
- **Optional Redis** for delta fan-out across replicas.
- **Docker/gVisor sandbox** with build-time template images; Firecracker later.
- **Hot path per step:** one CAS commit plus line inserts in the same transaction, then NOTIFY. Deltas never touch the DB.

---

## 5. Gaps and caveats

- The Vercel Workflow backend and VQS server are closed source. Their storage engine is not visible beyond the client code (SQS is named in comments). [V]/[J]
- No end-to-end per-step latency numbers for eve were found in the repo. The only figures are SDK comments (durabench, queue p99 ~1.5 s, VM start 77 ms → 3 ms) and the trial-level benchmark JSON. [V]
- The WorldActor (eve's actor over a world) and the fenced host are recent code (checkpoint v20, `research/pure-kernel-workphase-v20.md`, status in-progress). Expect churn. [V]
