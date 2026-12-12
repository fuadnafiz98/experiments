# Plan: eve-python

Written 2026-12-12. Version 4 (a fenced session actor on Postgres).

## Amendment 2: the engine is eve's ported core

The phase-1 slice engine (`engine/core.py`) is gone. The actor now runs eve's
own conversation logic, ported to Python: the kernel (`kernel/`), the session
machine (`harness/session_machine/`), the model step on ai-python
(`execution/model_port/`, `execution/step/`), tools and approvals
(`execution/tool_port/`, `execution/hitl/`) and `run_core_step`
(`execution/core/`). The actor drives it slice by slice as eve's fenced host
does (`actor/slice.py`): each slice takes one inbox row, a cancel or a
control; a checkpoint is committed before any tool starts; input that
arrives mid-slice steers the slice or, for a cancel, aborts it.

Where this changes the text below, eve's behaviour wins:

- **A crashed tool call settles `interrupted`** (reason `step-interrupted`),
  and the model gets eve's note that an infrastructure failure interrupted
  the step. The `outcome-unknown` error code is not used. Running an
  `idempotent=True` tool again on recovery (decision 4) is not ported yet;
  `reconcile()` neither. Both are kept as plan items on top of eve's recovery.
- **A model run a crash left open settles `interrupted`**, not `abandoned`,
  and the step runs again.
- **A cancel is a request, not a delivery.** It writes no delivery facts;
  the turn settles `cancelled`, and the cancelled turn's partial reply does
  not enter history.
- **A free-text answer does not settle an approval.** Only an answer with
  an `optionId` does; the call stays held, so a tool never runs on "no".
- **Steering before output** abandons the call that had not streamed and
  asks again with both messages, in the same turn.
- **Slices run one model step** (eve's `maxStepsPerSlice` default of 1);
  `Actor(max_steps_per_slice=...)` changes it.

## Amendment 1: progress records are stored lines

Found while running eve's own TypeScript client against the first
implementation, and confirmed by the phase-1 review
([docs/review/phase1-review.md](review/phase1-review.md)). eve's client
moves its cursor by one for every commit *or progress* record
(`client/open-stream.ts`), so progress records that are only sent live
make a reconnect, or the next turn's stream, start past the end. eve's own
fenced host has the same gap; its workflow host stores progress.

What changes from the text below:

- Token deltas are buffered by the session's committer, adjacent deltas of
  one part are merged, and the result is stored in `eve_lines` with
  `Store.append_progress` every 30 ms or before the next commit. This is
  fenced by fence and owner but not version, and writes no state, history
  or inbox change.
- A model run's `model.requested` and `model.started` (and what the step
  decided so far) are committed at its first output, so stored deltas
  always belong to an open run. A run a crash left open is settled
  `abandoned` on recovery and the step runs again.
- The "writes per delta: 0" target no longer holds. Measured in the review
  with 200 sessions streaming on Postgres: store writes rise from 210 to
  2,017 per second and commit p95 from 6.5 ms to 34 ms. Before a second node:
  one progress statement per worker per tick, group-commit timing, and a
  separate connection for progress (review, "Can wait for phase 2").
- The delta bus is no longer needed for `/stream`. It may come back for
  channel adapters that edit messages as tokens arrive.

- **Reference:** eve 1.11.0, `upstream-eve/` at `e73aa67`. Paths like
  `hosts/fenced/fenced-actor.ts` are relative to
  `upstream-eve/packages/eve/src/`; paths starting with `docs/` or
  `research/` are relative to `upstream-eve/`.
- **Model layer:** the owner's `ai-python` fork (`src/ai`, 56 commits ahead
  of and 6 behind upstream `main`). "The fork" below. eve-python depends on
  it as a local path dependency.
- **Durability:** our own runtime on Postgres 14 or later, and SQLite for
  one process. No workflow engine in the core.
- **Marks:** **[V]** read in source, or measured while writing this plan.
  **[J]** my judgment. **[C]** a claim that needs a failing test or a
  measurement before we rely on it.
- **Design documents:**
  [storage](design/storage.md),
  [actor runtime](design/actor-runtime.md),
  [delivery guarantees and crash matrix](design/crash-matrix.md),
  [streaming and HTTP API](design/streaming-and-api.md).

## Changes from v3

| Area | v3 (Temporal first) | v4 |
|---|---|---|
| Durability | Temporal workflows, activities, signals, timers, child workflows, continue-as-new | A port of eve's own engine-free host, `hosts/fenced`: one Postgres row per session, a lease with a fencing token, a compare-and-swap commit per step |
| Where a turn runs | a worker polling a task queue | inline, in the process that received the message; the session row is the backstop |
| Extra services | Temporal server and its database, plus Postgres | Postgres only. Redis is optional, for the token bus. |
| Development | Temporal dev server downloaded and started | a SQLite file |
| Kernel constraints | workflow code: deterministic, sandboxed, replay-tested | ordinary Python; state is a checkpoint, not a replayed history |
| Deploys | Worker Versioning, sessions pinned to builds | any build reads the checkpoint; hand over at a step boundary |
| Long sessions | continue-as-new | nothing needed; the row is always a snapshot |
| Steering | cancel an activity through heartbeats, about 600 ms, bus as fast path | a local signal, 1 ms; `NOTIFY` across nodes |
| Subagents, tasks, schedules | child workflows, Temporal Schedules | child session rows, a schedule table and a sweeper |
| Tool start | activity scheduled in history | start record committed before the body runs |
| Channel sends | activity | transactional outbox |
| Engines | Temporal now, DBOS later | none in the core; Temporal, DBOS, Restate or Hatchet can sit behind three small seams later |
| New work we own | event store, delta bus | storage schema, actor, lease and liveness, sweeper, timers, outbox, scheduler, and the tests that prove them |

Kept from v3 without change: the feature inventory, the `agent/` layout,
what "1:1 with eve" means, stream v27, the fork line and fork PRs (two
adjusted, one added), the `SessionRuntime` seam, tests from eve as the
spec, the client gate and the differential gate, and the upstream sync
process.

Brought back from v2, which v3 had dropped: the store, the actor with
fences and leases, the stranded-session sweep, and a simulation test
harness. v2's four-method driver port and the engine drivers stay dropped.

## Decisions needed

None of these reopens a decision already made. Each has a default that the
plan uses unless you say otherwise.

1. **Dedicated Postgres connections.** Fast crash recovery needs three
   direct connections per worker (liveness lock, `LISTEN`, lease keeper)
   that do not pass through a transaction-mode pooler such as PgBouncer.
   Default: require them, and fall back to lease expiry (5 s) when they are
   missing. Is that acceptable for your hosting?
2. **Token bus default.** Postgres `NOTIFY` with coalescing as the default
   across nodes, Redis as an option. Measured p99 is 25 ms at 10,000 deltas
   per second (section 8). Or do you want Redis required from the start?
3. **Durability level.** The at-most-once rule for tool calls holds only if
   Postgres never loses an acknowledged commit: `synchronous_commit = on`,
   and for high availability a synchronous standby. With asynchronous
   replication a failover can re-run a tool or resend a message from the
   lost window. Default: document it, and have `eve-python doctor` report
   the level. Do you need more than that?
4. **Two additions to eve's tool contract.** `idempotent=True` (re-run a
   started call after a crash with the same key) and `reconcile()` (ask the
   tool whether the call happened). Both are opt-in and change nothing for
   tools that do not use them. Default: include them. They are not in eve.
5. **Duplicate or loss on an ambiguous channel send.** When a worker dies
   mid-send on a platform that cannot dedupe (Telegram), the default is to
   send the reply again, so a reply may arrive twice but is never lost.
   Prefer the opposite?
6. **SQLite scope.** One process, for development, tests and small
   single-node installs. Not a multi-node backend. Confirm.
7. **Hook delivery.** Authored hooks stay at most once, as in eve. A hook
   can opt in to at-least-once through the outbox with `durable=True`.
   Default: as stated.
8. **Eager tool execution and `modelCallsPerStep`.** Both are simple here
   because the model call and the tools share a process. Default: opt-in
   settings in phase 3, off by default, as in eve.

## 1. Goal and fixed decisions

eve-python is a persistent, durable agent harness in Python: sessions,
turns, durability, approvals, steering, channels, the `agent/` directory
and eve's wire protocol.

1. Distribution `eve-python`, import name `eve_python`, console script
   `eve-python` (never `eve`, so eve's TypeScript CLI can sit beside it).
2. No Vercel anywhere: no Workflow SDK, Sandbox, Blob, Queues, AI Gateway,
   Connect or Agent Runs. Third-party services only where a feature needs
   one (Slack, Telegram, iMessage through Photon or Linq).
3. **The core is a fenced actor on Postgres.** Temporal, DBOS, Restate and
   Hatchet are optional integrations for later, behind seams (section 9.4).
4. All model providers, through the fork. eve-python is the harness on top.
5. Code mode: the model writes a **Python** program, run in the sandbox.
6. Channels: Slack and Telegram first.
7. Wire protocol: eve stream v27 until phase 1 is done.
8. Every eve feature is ported. Phases order the work.

## 2. History of this plan

| Version | Decided | Why it changed |
|---|---|---|
| v1 | DBOS as the engine, events on `DBOS.write_stream`, the fork's loop as the harness. | Parked waits hold a thread unless `suspend=True`, an enterprise feature; a database write per token; the fork's loop keeps approvals in memory [V]. |
| v2 | Our own CAS store with DBOS, Temporal and a `local` engine as drivers behind a four-method port. | Too much of our own machinery before any feature worked. |
| v3 | Temporal owns durability; we add an event log, blobs and a delta bus. | The benchmark (`bench/README.md`): 100 ms of engine time per step against 2.2 ms for an eve-style actor; 18 s crash recovery; 600 ms steering; a second service to run. And `bench/vercel-stack.md` showed eve itself has an engine-free host with exactly this shape. |
| v4 (this) | Port eve's fenced actor host to Python on Postgres. | |

Why v4 is not v2 again: v2 put three engines under a port and tested the
port. v4 has one implementation, on one kind of store, and its design is
not ours to invent: eve ships it (`hosts/fenced`, 3,612 lines, with 10 test
files) and the prototype measured it (`bench/engines/pgactor_e.py`).

## 3. Architecture

### 3.1 Shape

```text
HTTP + channels      /eve/v1 routes, NDJSON stream, channel adapters, webhooks
SessionRuntime       send, respond, cancel, clear, compact, end, stream, snapshot   <- the seam
Actor                accept+claim, drive loop, committer, lease keeper, sweeper, outbox dispatcher, scheduler
Engine               run_core_step: context, recovery, model step, tool executor, harness layers, compaction
Session machine      batches, work phases, transitions, facts, projection
Kernel               decide_next, wait, admission, work-phase reducer, principals   (pure)
------------------------------------------------------------------------------
Store port           Postgres (asyncpg) | SQLite            Delta bus   memory | Postgres NOTIFY | Redis
Blob store           Postgres | directory | S3-compatible   Sandbox     host | Docker | gVisor | Firecracker
Model layer          the ai-python fork: providers, one model call, tools, MCP, compaction helper, budgets
```

### 3.2 What maps to what

| eve concept | eve-python | Source followed |
|---|---|---|
| Session | one row in `eve_sessions` | `hosts/fenced/session-record.ts` (`SessionRecord`) |
| Start with a first message; follow-up; answer; control | `Store.accept`: inbox row, plus a claim if nobody drives the session | `fenced-actor.ts` (`deliver`, `acquire`) |
| Single writer per session | lease with `fence`, `owner_id`; every write names its fence | `fenced-actor.ts` (`ownedBy`, `casLease`) |
| Step checkpoint | one fenced commit: state, new history, lines, outbox rows, inbox consumption | `fenced-actor.ts` (`commit`) |
| Model call, tool call | plain async calls in the drive task | `execution/core/core-step.ts` (`runCoreStep`) |
| Parked wait (approval, question, sign-in) | the lease is released; the session is only a row | `kernel/wait.ts`, `kernel/decide.ts` (`park`) |
| Sleep, expiry, idle timeout | `wake_at` on the row, a partial index, the sweeper | `session-record.ts` (`alarmWakeAtOf`, `scanAlarmIndex`) |
| Steering, cancel | a local signal; `NOTIFY` and the heartbeat across nodes | `actor-shared.ts` (`observeMailboxForSlice`), `harness/generation-steering.ts` |
| Subagent, task, durable tool | child session rows and continuation drivers | `embed/core-subagents.ts`, `hosts/fenced/durable-tools.ts` |
| Event stream | `eve_lines`, written in the commit | `hosts/fenced/session-lines.ts` |
| Token deltas | the delta bus; never stored | `session-lines.ts` (`emitProgress`) |
| Schedules | `eve_schedules` and the sweeper | `schedules/` |
| Deploy handoff | release at a step boundary; any build claims | `fenced-actor.ts` (`shouldHandover`) |
| Session list and operations | SQL and the `eve-python sessions` commands | none in eve (Agent Runs is a Vercel product) |

### 3.3 The core boundary

eve separates the turn engine from its host with a small set of ports, so
the engine "stops caring where it runs"
(`research/localization-seams-and-eve-core.md`) [V]. We port the boundary
as it is:

- **Into the engine:** `CoreStepInput` (`execution/core/core-step.ts:108`):
  the agent, the session (state and history), the serialized context, one
  delivery or control or stop, an abort signal, a steering signal, and two
  callbacks, `on_event` and `checkpoint`.
- **Out of the engine:** `CoreStepResult` (`core-step.ts:134`): the new
  session, the outcome (`continue`, `waiting` with an optional `wakeAt`,
  `settled`, `ended`, `idle`), the steps run, and `idleWakeAt`.
- **Host ports** (`CoreHost`, `context/core-host.ts:182-191`): telemetry,
  attachments, web search provider, model credentials, session agent
  resolver, background tasks, authorization, step lifecycle.
- **Continuation drivers** (`execution/core/continuation-driver.ts`): how a
  call that outlives a step (a subagent, a durable tool) starts, resumes
  and cancels.

The engine imports no store, no HTTP and no bus. That is what lets tests
run it with an in-memory store and a fake clock, and what lets an optional
engine drive it later.

### 3.4 Package layout and import rules

```text
eve_python/
  protocol/     events, envelope, lines, projection, selectors, checker, routes
  kernel/       pure decisions
  machine/      session machine
  engine/       run_core_step, model step, tool executor, harness layers, compaction
  actor/        actor, committer, lease keeper, sweeper, outbox dispatcher, scheduler
  store/        port, postgres/, sqlite/, migrations/
  bus/          memory, postgres, redis
  runtime/      SessionRuntime, handles, stream reader
  http/         ASGI app
  agent/        loader and authoring API (define_tool, define_state, ...)
  channels/  sandbox/  connections/  memory/  schedules/  evals/  cli/
  integrations/ temporal/, dbos/ (later, optional)
```

Enforced by import-linter in CI:

- `kernel` imports nothing of ours. `protocol` imports nothing of ours.
- `engine` may import `machine`, `kernel`, `protocol` and the fork. Not
  `store`, `actor`, `bus` or `http`.
- Only `store/postgres` imports `asyncpg`. Only `bus/redis` imports
  `redis`. Only `integrations/*` imports an engine SDK.
- Nothing imports `ai.providers.ai_gateway`: that fork module is Vercel's
  AI Gateway.

### 3.5 What we deliberately do not port from `hosts/fenced`

eve's fenced host runs on any key-value store with CAS. Four of its
mechanisms exist only because such a store has no transactions: staged
lines and their drain, the alarm index, history chunks, and the CAS retry
loop for the mailbox. On SQL each becomes a table or an index. The list and
the reasons are in [storage.md](design/storage.md), section 1.

## 4. Storage model

Full schema, SQL and reasons: [design/storage.md](design/storage.md).

| Table | Holds | Written by |
|---|---|---|
| `eve_sessions` | one row per session: fence, version, owner and lease; `runnable`, `wake_at`; the checkpoint (`state`, `context`); pointers into history and lines | accept, commit, heartbeat |
| `eve_inbox` | the mailbox; primary key `(session_id, delivery_id)` is the idempotency key | accept; consumed by commit |
| `eve_lines` | the durable event log, one NDJSON line per row, numbered without gaps | commit |
| `eve_history` | model messages, one row each, in epochs; compaction writes a new epoch | commit |
| `eve_blobs`, `eve_blob_refs` | content-addressed large values: attachments, long tool output | before the commit that refers to them |
| `eve_outbox` | channel sends and durable hooks, with a dedupe key | commit; settled by the dispatcher |
| `eve_dedupe` | repeated webhooks, before the session is known | channel routes |
| `eve_addresses` | channel address to session; one active session per address | commit |
| `eve_workers` | live workers and their liveness lock key | worker start, heartbeat |
| `eve_schedules`, `eve_jobs`, `eve_migrations` | schedules; non-session jobs; applied migrations | scheduler; jobs; migrate |

Points that shape everything else:

- **Timers are a column.** `wake_at` and a partial index replace eve's
  alarm index. **The backstop is the row.** Accepting a message and
  claiming the session are one statement, so a crash leaves a `runnable`
  row with a dead owner for the sweeper. There is no separate job to
  enqueue and no window between the two.
- **Leases use the database clock.** Worker clock skew cannot cause two
  owners.
- **The row is a snapshot.** Resuming a session is one row read and one
  history read, however long its log is. Nothing is replayed.
- **History is bounded by compaction** (a new epoch), **state by dropping
  closed records and spilling large values**, **the log by retention**.
- **SQLite mode** uses the same port and the same lease logic in one
  process, with an in-process hub instead of `NOTIFY` and a file lock
  instead of the advisory lock.
- **Migrations** are numbered SQL files, forward only, expand then
  contract.

Measured on local Postgres 16 with `fsync` and `synchronous_commit` on [V:
`bench/checks/fenced_commit.py`]: a commit with four lines takes 0.67 ms at
p50 and 1.6 ms at p95; 200 sessions commit 3,900 times per second through
a pool of 20; a commit with a stale fence writes nothing.

## 5. The actor runtime

Full design: [design/actor-runtime.md](design/actor-runtime.md).

**Claim.** A delivery is accepted in one transaction: inbox row, `runnable`,
and a claim when no live owner holds the lease. The route answers `202`
then. If the claim succeeded, this process drives the turn in a task of its
own. If another worker owns the session, it is notified. If this process is
full, it leaves the session for another worker.

**Drive.** One loop per driven session: plan a slice, run one step through
`run_core_step`, commit, react, repeat until the session parks, settles or
ends. A parked session holds no memory in any process.

**Commit.** A step with tools has two awaited commits: the model reply
together with the start records of its tool calls, then the step end. Tool
results are committed as each tool finishes. Writes for one session go
through one committer with group commit and no fixed delay.

**Fence.** Every write names `(fence, owner_id)`; a commit also names
`version`. A worker that lost its lease writes nothing. A tool body starts
only after its start record is committed under the current fence, so a
worker without a lease cannot start a tool.

**Lease and liveness.** Lease 5 s, renewed every 1.67 s by one statement
per worker from a separate thread. Each worker also holds a Postgres
advisory lock on a dedicated connection; when the process dies, Postgres
drops the lock, and the next sweep takes the session over.

| Failure | Detected by | Measured or bound |
|---|---|---|
| process killed | liveness lock gone | p50 154 ms, max 244 ms from `kill -9` to the next owner holding the lease [V: `bench/checks/takeover.py`] |
| host or network lost | lease expiry | 5 s plus one sweep |
| process stuck | watchdog in the lease keeper | 30 s plus the lease |

**Wake-ups.** `NOTIFY` on three channels (`eve_wake`, `eve_lines`,
`eve_delta`). A notification only means "look at the row", so losing one
costs time, not correctness. Fallbacks: readers poll every 1 s, drivers
learn of new input on their heartbeat, the sweeper runs every 250 ms.

**Timers.** `wake_at` on the row. The worker that parked a session also
sets a local timer when the wake is under 60 s away; the sweeper is the
durable path.

**Several nodes.** Any worker can drive any session. The node that receives
a message drives it; a full node leaves it `runnable`; sweepers claim up to
their free capacity. Back-pressure: a per-worker session limit, readiness
that fails on full workers, `503` for new sessions when the oldest waiting
session is over 30 s old, and messages to existing sessions always
accepted.

**Shutdown and deploys.** On `SIGTERM` a worker stops claiming, lets each
step finish (25 s grace), releases the session with `wake_at = now()`, and
another worker continues the same turn at its next step. Streams end with
`stream.lease-ended` and clients reconnect to another node.

**Versioning.** The row stores state, not a history of decisions. New code
reads the checkpoint and goes on; it never re-runs old decisions. So there
is no determinism rule, no replay test, no pinning and no stranded session.
What remains is a data-format rule: a `schema_version` on the checkpoint,
pure upgrade functions, workers that never claim a checkpoint newer than
they can read, and recorded fixtures of every released format in CI.
Temporal's model needs all of the former because it rebuilds state by
running the code against a recorded history.

## 6. Exactly-once and at-least-once

Full rules and the crash matrix, row by row:
[design/crash-matrix.md](design/crash-matrix.md).

| Thing | Guarantee |
|---|---|
| State transition, line in the log | exactly once |
| Inbound delivery with a key | processed once |
| Model call | at least once; a call whose reply was not committed runs again |
| Tool call | at most once after its start is committed; otherwise the model is told the outcome is unknown |
| Tool call marked `idempotent`, or with `reconcile` | re-run with one stable key, or resolved by asking the tool |
| Channel send | at least once with a dedupe key; once where the platform can dedupe or be asked |
| Hook | at most once; at least once when declared `durable` |
| Child result to parent, child spawn | exactly once: one transaction |

**The "outcome unknown" repair** is eve's, ported: on every claim,
`settleInterruptedCalls` (`core-step.ts:147`) settles each started call
that has no result with the text "execution outcome is unknown; verify
external state before repeating side effects"
(`execution/model-port/tool-history-repair.ts:37-40`), ends the lost
attempt's model run, calls and requests `abandoned`, and counts the
interruption. More than three in one turn fail the turn with
`STEP_INTERRUPTED`. Before each model request, tool history is repaired so
every call has one result.

**Idempotency keys.** Inbound: `delivery_id`. Tools:
`ctx.idempotency_key = sha256(session, turn, call)`. Outbound:
`dedupe_key = session:line:index:op`. Schedules: `sched:<id>:<slot>`.

**The outbox** is written in the commit that wrote the fact it delivers, so
a reply can never be recorded and not sent. One sender per row, ordered per
address, with retry, `retry_after` and a dead state that is reported on the
stream.

The matrix has 44 rows in seven groups: receiving, model call, tool calls,
waiting, committing and sending, children and schedules, and
infrastructure. Each row
that a process kill can reach is a failpoint test (section 13.3).

## 7. Approvals, steering, interruption, cancellation, queued messages

The rules are eve's (`docs/concepts/execution-model-and-durability.mdx`,
"Message delivery and steering";
`docs/concepts/_parts/sessions-runs-and-streaming/controls-and-rewind.md`)
[V]. The kernel and the session machine that enforce them are ported with
their tests, so this section says how each rule lands on the actor, not
what the rule is.

### 7.1 Who may join a running turn

`canAdmitDuringActiveTurn` (`hosts/fenced/session-record.ts:48-74`) and
`isSteeringDelivery` (`kernel/admission.ts:35-56`) decide:

- Answers and runtime action results always join.
- A message joins when its `turnPolicy` is `steer` (the default), it comes
  from the turn's own principal (or carries `principalPolicy: "retain"`
  from a signed-in principal while the turn is not paused), it is not from
  an event channel and is not a reply.
- Everything else waits in the inbox for the turn to end.

### 7.2 Steering

1. The message is accepted: an inbox row. On the owning process the
   steering signal fires in the same call
   (`fenced-actor.ts:924-934`). On another node it arrives by `NOTIFY`, or
   on the next heartbeat.
2. `GenerationSteering` (`harness/generation-steering.ts`), ported as it
   is, decides whether to stop the model call. It stops it only while all
   of these hold: generation is active; no assistant output has started (a
   non-empty text delta, or completed text or result content); no tool
   input has started streaming (`call.input`); no effect has started (a
   tool running, an interaction opened, a failure or turn end being
   recorded). Reasoning and search progress do not count as output.
3. **Stopped before output.** The run ends `interrupted` with the usage the
   provider reported. The message is consumed and the next model request
   has the same `turnId`. Nothing the user saw is lost, because there was
   no reply text yet.
4. **Output already started.** The model call is not stopped. It finishes,
   its text is kept, its tools run and keep their results. The message
   applies at the next step boundary: the batch stops
   (`canContinueModelCallBatch`, `execution/core/model-call-batching.ts`)
   and `decide_next` yields to the queued input. A message that reaches
   the boundary after the turn ended starts the next turn.
5. A tool that is executing always finishes and keeps its result. A
   provider-run tool whose result is still pending delays the message by
   one more model request (`awaitsProviderToolResult`, `kernel/decide.ts`).

This is what "steering keeps the partial answer" means in eve: text that
has started streaming is never discarded by a new message. The prototype's
1 ms figure is step 1 on the owning process. The fork must report "output
started" and "tool input started" per stream and return the partial
message with usage on cancel (fork PR F2; `models.Stream.message` already
exists [V]).

Steering also aborts the abort signal of each durable tool call the turn
waits on (`onSteer: "cancel"` continuations, `kernel/continuation.ts`): its
questions end `withdrawn`, its sleeps stop early.

### 7.3 Queued messages

`turnPolicy: "queue"` leaves the row `pending` until the turn ends. Then
`plan_slice` takes the first row; adjacent ready messages from the same
principal may be folded into one turn in arrival order
(`canCoalesceFollowup`, `kernel/admission.ts:71`). Order is the inbox
`seq`. Messages from one sender keep their order; another sender's messages
are read at a later boundary.

### 7.4 Approvals and questions

1. The model asks for a tool that needs approval. Commit B records the
   call in phase `awaiting_approval` (`kernel/work-phase.ts`) and writes
   `interaction.opened`. The kernel returns `park`. The commit releases the
   lease and sets `wake_at` if the request expires.
2. The session is now a row. No process holds it. This is why 1,000 parked
   sessions cost the prototype 52 MB and no threads.
3. An answer arrives at any node: accept, claim, admit. Each answer stands
   as it arrives (`response.admitted`); a later answer to the same request
   replaces it until the request is decided. A batch of approvals from one
   step is decided together once each has an answer.
4. Approved calls move to `ready`; their start records are committed; they
   run.
5. A stale answer (the request was already answered, cleared or cancelled)
   never authorizes anything. It becomes a user message or is ignored,
   by `classifyRepeatedStaleAnswers` (`kernel/admission.ts:99`).
6. Text sent to a pending prompt answers the first open prompt when it
   matches an option or free text is allowed. Otherwise, from the turn's
   person, it steers the turn and withdraws the approval.
7. Responder identity, remembered approvals and relayed requests from
   subagents come from `kernel/principal.ts`, the session machine and
   `kernel/relay.ts`, ported with their tests.

Measured in the prototype: approval to tool start 4.6 ms.

### 7.5 Cancel

- `POST .../cancel` is accepted as an inbox row and sets `cancel_requested`.
  On the owner, the slice aborts at once (`createActorControls.cancel`,
  `actor-shared.ts:625`). On another node, by `NOTIFY` or the heartbeat.
  With no owner, the accepting node claims and runs a slice with
  `stop = "cancel"`.
- The turn settles `cancelled` with a cause naming the cancel's delivery.
  The user's message stays in history
  (`execution/cancelled-turn-message.ts`).
- A `turnId` guard cancels only that turn (`cancelsRunningTurn`,
  `kernel/admission.ts:84`). A cancel to an idle session settles `ignored`.
  A cancel does not stop a compaction or a clear.
- A cancel without a guard also stops working tasks and subagents: the
  same commit inserts cancel rows into their inboxes.
- A tool that was running when the cancel arrived and was approved by a
  person is reported with eve's text: it "may have partially run; it was
  not retried" (`execution/tool-port/call-executor.ts:82-83`).

### 7.6 Three kinds of interruption

| Cause | Model run ends | Turn | Source |
|---|---|---|---|
| A steering message, before output | `interrupted` | continues, same `turnId` | `ModelOutcome`, `protocol/session-events/families/model.ts:38` |
| A crash or lost lease | `abandoned` | continues; fails after more than 3 | `core-step.ts:142-163` |
| A cancel | per eve's cancel transition | `cancelled` | `harness/session-machine/transitions.ts` (`cancel`) |

### 7.7 Controls

`clear` cancels the running turn and does not wait. `compact` queues until
the turn ends. `end` retires the session and releases its addresses.
They run through `runControl` (`actor-shared.ts:669-690`): queued on the
local session when it is being driven, otherwise claim and drive.

[C] The exact facts written for a cancel in the middle of streamed output
are checked by a differential scenario before item 1.12 is closed.

## 8. Streaming and the HTTP API

Full design: [design/streaming-and-api.md](design/streaming-and-api.md).

**Two paths.** The durable log (`eve_lines`) carries every state change,
once, in order. The token bus carries progress records, which the protocol
allows to be lost. Every delta's text arrives again in a
`content.completed` fact.

**The bus is pluggable.** `memory` in one process and as the first hop on
every node; **Postgres `NOTIFY` as the default across nodes**; Redis as an
option. Publishes are coalesced with the group-commit rule.

| 200 sessions, 10,000 deltas per second [V: `bench/checks/delta_bus.py`] | p50 | p99 |
|---|---|---|
| Postgres `NOTIFY`, one per token | 12.5 ms | 93 ms |
| Postgres `NOTIFY`, coalesced 20 ms | 11.0 ms | 25 ms |
| Redis pub/sub, one per token | 0.8 ms | 94 ms |

The tail comes from the single Python publisher, not from the backend, so
coalescing matters more than the backend.

**Reconnect.** A reader is a cursor over `eve_lines` plus a bus
subscription. `startIndex` is the next line to read; lines never move, so a
resume has no duplicates and no gaps, on any node. Heartbeat after 10 s of
silence, read lease of 60 s, `stream.ended` when the session's stream is
closed: eve's values (`hosts/runtime/fetch-handler.ts:38-39`).

**The API** is a port of `hosts/runtime/fetch-handler.ts` on Starlette:
the `/eve/v1` routes of `protocol/routes.ts`, the headers of
`protocol/session-http.ts`, `202` on accept, `409 session_not_active`,
agent-info version 5. eve's TypeScript client, web chat hooks and TUI
(`eve remote connect --url`) are used unchanged. Two CI gates prove it: the
client gate (eve's client drives our server) and the differential gate (one
scripted scenario on eve's own `sqlite()` runtime and on eve-python, equal
streams).

## 9. Subagents, background tasks, schedules, and optional engines

### 9.1 Subagents are child actors

eve's engine-free runtime already does this (`embed/core-subagents.ts`) [V].

- A child is a row in `eve_sessions` with `parent_id`, `parent_call_id` and
  the ID `<parent>::sub::<callId>` (`SUBAGENT_SESSION_MARKER`). It has its
  own lease, history, lines, sandbox and state. Any worker can drive it.
- **Spawn.** The parent's commit inserts the child row and the child's
  first inbox row, and notifies. One transaction: no orphan and no double
  spawn.
- **Wait.** The parent's call is in phase `running_driver` with a
  continuation of kind `core-subagent`. The parent parks or goes on with
  other calls.
- **Finish.** The child's last commit inserts a `child_result` row into the
  parent's inbox, with the result and the child's usage
  (`delegatedUsage`). One transaction.
- **Relayed requests.** A child's approval or question is mirrored into the
  parent's stream with its origin (`kernel/relay.ts`); the answer is
  delivered to the child's inbox.
- **Cancel and end** cascade through inbox rows written in the parent's
  commit (`stopTasks`).
- **Streams.** `/session/:id/descendants/stream` and the per-subagent route
  read the child's lines.
- External harnesses from the fork (`ai.external`: Claude Code, Codex, fx,
  Pi) are subagent kinds whose driver runs the external process.
- Limits: depth 4 and 16 children per session by default [J].

### 9.2 Background tasks and durable tools

- A **durable tool** body uses `ctx.step(id, fn)`, `ctx.sleep(ms)`,
  `ctx.ask(question)` and `ctx.now()`. Its state (`completedSteps`,
  `sleepWakeAtByIndex`, `answers`) lives in the continuation inside the
  checkpoint. On resume the body runs from the top and finished steps
  return their recorded results. This is a port of
  `hosts/fenced/durable-tools.ts` (448 lines) [V]. It is the only place
  with replay-like rules: step IDs must be stable.
- A **task** (`task(input, ctx)`, `serve(receive, ctx)`) returns a receipt
  and keeps working; the call is in phase `running_task`. The kernel's
  `hold` effect keeps the turn open when the model tries to end it while
  tasks work, and `eve__task_wait` parks on them (`kernel/decide.ts`,
  `kernel/wait.ts`). A task that is an agent is a child actor; a task that
  is code is a durable tool body driven by its own row of kind `task`.
- A long external job (a video render, a CI run) is a durable tool that
  starts the job in a step and waits for a callback. The callback route
  inserts an inbox row.

### 9.3 Schedules

- `eve_schedules` holds authored schedules (from `agent/schedules/`,
  upserted at start) and dynamic ones (created by the agent).
- The scheduler is part of the sweeper: claim due rows with `for update
  skip locked`, deliver to the target with `delivery_id =
  sched:<id>:<slot>`, set `next_fire_at`. A crash between the two repeats
  the delivery, which the key makes a duplicate.
- Missed fires while no worker ran: fire once, then continue from now.
  Overlap: a schedule that targets a session still running its last fire
  is queued behind it, by the normal queue rule.
- Cron parsing with `croniter`; time zones with `zoneinfo`.
- `POST /eve/v1/dev/schedules/:id` fires one by hand in development, as in
  eve.

### 9.4 Where an optional engine plugs in

Not designed here. The core only has to leave these seams open, and it
does:

| Seam | In the core | What an engine could replace |
|---|---|---|
| `Scheduler` | the schedule table and sweeper | Temporal Schedules, DBOS scheduled workflows |
| `Waker` | the sweeper, and `POST /eve/v1/wake` | any queue or cron that calls wake |
| `ContinuationDriver` | subagents, the built-in durable tool driver | a driver whose `start` launches a Temporal or DBOS workflow and whose result returns as an inbox delivery; this covers long background jobs and queues with rate limits |
| `SessionRuntime` | the actor | kept from v3, so a whole other backend remains possible |

An engine never sits in the turn path. It can start work, and deliver the
result as a message.

## 10. The line between the fork and eve-python

Naming trap: the fork calls one model call plus its tools a **turn**. eve
calls that a **step**. eve-python uses eve's words.

### 10.1 What eve-python reuses

| Fork piece [V: read in `src/ai`] | Used for |
|---|---|
| `ai.models.stream` and `generate`, `models.Stream` (with `.message`), middleware, retries | one model call per step |
| Providers `anthropic`, `openai`, OpenAI-compatible endpoints with a base URL (Ollama, vLLM, LiteLLM), `typesafe` | all model access. `ai_gateway` is never imported. |
| `types.messages`, `types.events`, builders, `history_utils` | history and stream events |
| `@ai.tool`, `ToolResolver.resolve(part)`, schema and validation | defining a tool and running one call |
| `ai.agents.compact(..., generate=...)` | the summarising step of compaction; our `generate` is a model step |
| `ai.Budget`, `models.cost`, `_modelsdev` | spend caps, usage facts, context windows |
| `ai.agents.mcp` | MCP connections |
| `ai.sandbox.Sandbox`, `LocalSandbox` | the sandbox protocol and the host provider |
| `ai.external` | external harnesses as subagent kinds |
| `ai.telemetry` | spans |
| `ai.testing` | the scripted model |
| `ai.ui.ai_sdk` | the UI message stream route |

### 10.2 What eve-python does not use, and why

| Fork piece | Why not |
|---|---|
| `Agent.loop`, `Agent.run` | approvals and steering live in memory inside one generator; eve needs them in a checkpoint |
| `ai.durable.DurableAgent` | built for replay engines: the streamer is a durable step and the loop is replayed. We take two ideas from it: `eager_tools`, and its rule for when a failed stream may be retried. |
| `ai.checkpoint` | saves the whole message list per save, with no fence, no CAS and no event log |
| `ai.Steering` | in memory |

### 10.3 Fork PRs

Sizes as in section 15.

| ID | Fork PR | Needed by | Size | Change from v3 |
|---|---|---|---|---|
| F0 | Merge upstream `main` (6 behind); decide what to take from `up/implement-harness` | all | M | none |
| F1 | A step primitive: one model call with the loop's policy (retries, mid-stream retry, repair, strict schemas, middleware). Returns the message and resolved tool calls. Runs no tools. | 1.7 | M | none |
| F2 | On a stream: `output_started` and `tool_input_started`; on cancel, the partial message and reported usage | 1.12 | S | smaller: `Stream.message` exists |
| F3 | Injected ID factory for messages, parts and hooks | 1.7 | S | IDs now come from counters in session state |
| F4 | Surface a provider tool call whose result is still pending | 3.1 | M | none |
| F5 | Public per-call execution context: call ID, cancel signal, preliminary output, `idempotency_key` | 1.8 | S | adds the key |
| F6 | Docker sandbox for `ai.sandbox.Sandbox`, with `spawn`, and commands that can be found again by an ID after the client died | 3.2 | L | adds reattach, for `reconcile` |
| F7 | OpenAPI document to tools | 3.5 | M | none |
| F8 | MCP elicitation through hooks | 3.5 | S | none |
| F9 | Recovery middlewares: image rejected, output cap, unsupported provider tool, empty response, continue on length | 3.9 | M | none |
| F10 | Public context-window and price lookup (`_modelsdev.py` is private) | 1.14 | S | none |
| F11 | Scripted model with eve's `createScriptedModel` behaviour | 1.7 | S | none |
| F12 | One cache setting that maps per provider: explicit breakpoints for Anthropic, `prompt_cache_key` for OpenAI. Today the Anthropic provider raises on a cache key (`providers/anthropic/protocol.py:606-607`) [V]. | 3.9 | S | new |

## 11. Every other harness feature on this design

### 11.1 Latency and accuracy techniques from `bench/vercel-stack.md`

These are requirements. Each has a home and a test.

| Technique (eve source in `bench/vercel-stack.md`) | In eve-python | Item |
|---|---|---|
| Run the turn in the request; queue only as backstop | accept and claim in one statement; drive in-process | 1.10 |
| Steps inline, no hop between steps | the drive loop | 1.10 |
| Group commit of stream writes, no fixed window | the committer | 1.6 |
| Do not wait for writes nothing depends on | output facts never block; effects wait for their commit | 1.6 |
| Retained state within an invocation; snapshots instead of replay | the driver keeps history in memory while it holds the lease; the row is the snapshot | 1.10 |
| Linger for a quick reply | a worker keeps a released session's loaded history in a small cache for 30 s, checked against `version` | 2.5 |
| Checkpoint batching (`modelCallsPerStep`) | `max_steps_per_slice`, opt-in | 3.20 |
| Eager tool execution | opt-in; the start record is still committed before the body | 3.20 |
| Prewarm on `tool-input-start`: sandbox, tokens, MCP | the same hook in the model step | 3.2, 3.5 |
| Session prewarm | `POST /eve/v1/session` without a message; `sessions.prewarm` | 1.17 |
| Sandbox templates and snapshots; stop after 5 idle minutes | prebuilt images, a warm pool, per-session volumes | 3.2 |
| Delta coalescing | the bus publisher | 2.3 |
| Cached tool schemas and request envelopes | cached per agent build | 1.7 |
| In-process token cache | a TTL cache per credential | 3.6 |
| Prompt caching and affinity | shared system prefix first, cache markers, OpenAI cache key from the session ID; no gateway | 3.9, F12 |
| Connection reuse | one HTTP client per provider with keep-alive | 1.7 |

| Accuracy technique (`execution/core/default-harness.ts`, `execution/model-port/default-policies.ts`) | In eve-python | Item |
|---|---|---|
| Compact on context overflow, once, then retry | harness layer | 3.9 |
| Strip images when the provider rejects them | harness layer on F9 | 3.9 |
| Retry with the provider's output-token cap and remember it | harness layer on F9 | 3.9 |
| Disable rejected provider tools and note it | harness layer on F9 | 3.9 |
| Empty response: up to 3 retries with a nudge | harness layer on F9 | 3.9 |
| Transport retry: 5 attempts, 500 ms doubling, jitter, 30 s cap, `retry-after` | the fork's retry, set to eve's numbers | 1.7 |
| Continue on length, up to 3 times; missing structured output, 2 retries | harness layers | 3.9, 3.16 |
| Invalid tool input, unknown tool: an error result of at most 500 characters, not a turn failure | tool executor | 1.8 |
| Tool history repair; unique call IDs | model step | 1.7 |
| Crash recovery rules | sections 5 and 6 | 1.13 |
| Semantic error messages for provider, sandbox and store errors | error rules table | 3.9 |
| Compaction at 0.9 of the window; keep up to 20,000 recent tokens; tool results cut to 2,000 characters | compaction | 1.14, 3.10 |
| Deferred tools and skills behind `eve__search`, `eve__tool`, `eve__skill` | built-in tools | 3.3, 3.4 |
| Output caps: `bash` keeps the last 2,000 lines or 50 KB; results over 20 KB go to a sandbox file | built-in tools | 3.3 |
| Request layout that providers cache well | golden request layouts from `harness/__golden__/request-layout` | 1.7 |

### 11.2 Feature map

| Feature | On this design | Phase |
|---|---|---|
| **Sandbox** | A `SandboxProvider` port over the fork's `Sandbox` protocol. Host provider for development. **Docker first**: one container per session started on first use, a named volume for `/workspace`, stopped after 5 idle minutes, resumed with files and without processes (eve's contract). Templates are images built by `eve-python build` from `agent/sandbox/`. A warm pool of started containers per template makes acquire a rename, not a start. `--runtime=runsc` gives gVisor with no code change. Firecracker (through Kata) and volume snapshots later, behind the same port. `eve_sandboxes` records what exists so a job removes orphans. Commands write output and exit code under the call ID, for `reconcile`. | 3 |
| **Built-in tools** | `bash`, `read_file`, `write_file`, `edit_file`, `glob`, `grep`, `web_fetch`, `web_search`, `sleep`, `agent`, `eve__skill`, `eve__search`, `eve__tool`, `eve__task_wait`, with eve's model-facing names and schemas. They run in the app process and reach the sandbox through `ctx.get_sandbox()`. | 3 |
| **Skills** | `SKILL.md` and modules copied to `$HOME/.agents/skills` in the sandbox; deferred skills loaded by `eve__skill`; the load is a fact in the step. | 3 |
| **MCP and OpenAPI connections** | The fork's MCP client and F7. Connections are resolved per step; tokens never reach the model or the sandbox. | 3 |
| **Our own OAuth** | Authorization code with PKCE using `authlib`. A call that needs sign-in enters phase `awaiting_sign_in` and the turn parks. The redirect lands on `/eve/v1/connections/:name/callback/:attemptId/:token`, which stores the encrypted token and inserts an inbox row. No Vercel Connect. | 3 |
| **Memory** | Slots and scopes; providers: `eve_memory` table, file, custom. Recalled memory stays outside history, as in eve. | 3 |
| **Auth** | The auth walk of the eve channel; verifiers for JWT and OIDC, API key, HMAC; `local_dev`; principals in `context.auth`. | 1, 3 |
| **Tracing** | OpenTelemetry spans for session, turn, step, model call, tool call and commit, with eve's attribute names and the GenAI conventions. The trace context is saved in the checkpoint, so a turn that moves to another node stays one trace. OTLP export to Jaeger or Langfuse. Content policy and redaction as in eve. | 3 |
| **Evals** | A pytest plugin and `eve-python eval`: cases, assertions, a judge model, targets, tool stubs, reporters. Runs against the in-memory store and the scripted model, or a live URL. | 5 |
| **CLI** | `init`, `dev`, `start`, `worker`, `migrate`, `build`, `info`, `eval`, `doctor`, and `sessions ls`, `show`, `tail`, `wake`, `end`. The `sessions` commands are our replacement for an engine UI. | 1, 2, 5 |
| **Extensions** | Python packages found through entry points; they add tools, channels, skills and harness layers. A portable bundle is a wheel or an image. | 5 |
| **Python code mode** | The model writes a Python program. It runs in the sandbox with a small stub through which each tool call returns to the app process, so approvals, start records and results follow the normal path. A program that parks is resumed by running it again with recorded results returned in order; a call sequence that differs fails the call with an error the model reads. Our own prompt and evals. Source: `execution/code-mode/`, `research/native-code-mode.md`. | 5 |
| **Self-modification** | The agent proposes changes to its own `agent/` directory as a patch or a branch; applying it bumps the agent build. Sessions use the new definition from their next model call, by the rule in section 5. | 5 |
| **Dynamic capabilities, state, hooks, structured output, attachments, limits, remote agents** | as in v3, without the Temporal wrapping: resolved or run inside the step; attachments in blobs; remote agents with signed service tokens | 1, 3 |

## 12. Channels

### 12.1 Adapter interface

```python
class ChannelAdapter(Protocol):
    name: str
    capabilities: Capabilities      # edit, threads, buttons, files, typing, idempotent_send, lookup
    async def verify(self, request) -> bool: ...                 # signature check on the raw body
    async def parse(self, request) -> list[Inbound]: ...         # address, event_id, message or answers, principal
    def acknowledge(self, request) -> Response: ...              # what the platform wants back, fast
    def render(self, facts, ctx) -> list[SendOp]: ...            # committed facts to operations, with dedupe keys
    async def send(self, op: SendOp) -> SendResult: ...          # sent(id) | retry(after) | permanent(error)
    async def find(self, dedupe_key: str, address) -> str | None: ...   # optional: was it sent?
```

It carries eve's channel contract (`channel/adapter.ts`, `channel/types.ts`,
`docs/channels/custom`): addresses, continuation tokens, audience,
interaction prompts, `wait_until`, `ctx.to()`.

### 12.2 Inbound

1. Verify the signature. Parse.
2. Insert `(scope, event_id)` into `eve_dedupe`. A repeat is acknowledged
   and dropped.
3. Resolve the address in `eve_addresses`, or create a session and claim
   the address in the same transaction. The primary key decides races, so
   "when first messages race for the same address, one session wins and
   receives every message" [V].
4. `Store.accept` with `delivery_id = <channel>:<event_id>`.
5. Acknowledge. The accept takes a few milliseconds, well inside Slack's 3
   seconds. The turn runs in the process afterwards.

### 12.3 Outbound

`render` runs in the commit path on committed facts, and its operations go
into `eve_outbox` in that commit. The dispatcher sends them
([crash-matrix.md](design/crash-matrix.md), section 4). Per-address order,
a token bucket per platform limit, `retry_after` honoured. Live token
streaming into a message by editing it uses the delta bus and is lossy; the
final text goes through the outbox.

### 12.4 Order of work

| Order | Channel | Notes |
|---|---|---|
| 1 | Slack | Events API and interactivity webhooks; `chat.postMessage` with `metadata` carrying the dedupe key, so an ambiguous send can be looked up; `chat.update` for streaming; Block Kit buttons for approvals |
| 2 | Telegram | webhook or long polling (`update_id` as the event ID); `sendMessage`, `editMessageText`, inline keyboards; 1 message per second per chat; no dedupe on send |
| 3 | Discord | needs a gateway WebSocket: one holder at a time, chosen by an advisory lock |
| 4 | Teams | Bot Framework |
| 5 | iMessage | Photon or Linq, third-party services |
| 6 | WhatsApp | Meta Cloud API or Twilio; the 24-hour window needs template messages |
| later | Twilio SMS, GitHub, Linear, A2A, MCP server channel, Recall meetings, UI message stream | one item each |

Every adapter passes one conformance kit: duplicate webhook, out-of-order
webhook, send failure and retry, ambiguous send, approval round trip,
steering from the platform, and a recorded-webhook replay.

## 13. Performance budgets and tests

### 13.1 Budgets

Each is an assertion in CI (single node) or in the nightly run (several
nodes). Prototype numbers are from `bench/README.md`.

| Budget | Prototype | Target | Test |
|---|---|---|---|
| Engine time per step (one model call, one tool; two awaited commits) | 2.2 ms | p50 ≤ 2.2 ms, p95 ≤ 5 ms | b1 with the scripted model |
| Start request to first model call | 2 ms | p50 ≤ 2 ms | b1 |
| Approval to tool start | 4.6 ms | p50 ≤ 5 ms same node, ≤ 10 ms across nodes | b2 |
| Steering: message to model call stopped | 1 ms | p50 ≤ 1 ms same process; p50 ≤ 10 ms, p99 ≤ 50 ms across nodes; ≤ 2 s with `NOTIFY` down | b4, and b4 with the listener killed |
| Steering keeps streamed text | yes | yes, by eve's rule (7.2) | differential scenario |
| Throughput, 200 sessions on one worker | 905 steps/s | ≥ 900 steps/s | b5 |
| 1,000 parked sessions resumed | 0.9 s | ≤ 1 s; 10,000 parked sessions add no worker memory | b6 |
| **Crash: `kill -9` to the interrupted step running again** | 2.7 s of the 6.8 s (the rest was the remaining four steps) | **p50 ≤ 0.5 s, p99 ≤ 1 s** | b3 with two workers |
| Crash: one node, restart | not measured | restart time + 0.3 s | b3 with one worker |
| Host or network loss to takeover | not measured | ≤ lease + sweep = 5.3 s; 2.3 s with a 2 s lease | partition test |
| Delta latency added | 0.5 ms (Redis) | p50 ≤ 1 ms in process; p50 ≤ 15 ms, p99 ≤ 30 ms across nodes at 10,000 deltas/s | b7 on each bus |
| Writes per delta | 0 | 0 rows, 0 commits | counting store on a 2,000-delta step |
| Fact to visible line | not measured | p50 ≤ 5 ms | timed reader |
| Resume a stream from a cursor | not measured | first byte ≤ 20 ms; no duplicate, no gap | reconnect test under load |
| Commit to send started | not measured | p50 ≤ 5 ms; ≤ 1 s through the sweeper | outbox test |
| State size over 200 steps | not measured | flat; p95 ≤ 32 KB | size assert |
| Connections per worker | pool of 60 | ≤ 20 pooled + 3 dedicated | pool gauge |
| Cold start | not measured | `import eve_python` ≤ 300 ms; `dev` healthy ≤ 2 s | import gate |

The crash target is well under the prototype's 6.8 s because detection no
longer waits for the lease: the liveness lock goes in 3 ms and a 250 ms
sweep finds it. The takeover experiment measured 154 ms at p50 [V].

### 13.2 Tests from eve as the spec

| eve asset | Size [V] | Becomes |
|---|---|---|
| Kernel tests, incl. `kernel-proofs.test.ts`, `trajectory.test.ts` | 11 files | pytest, ported one to one; Hypothesis for the reducers |
| Stream contract checker (`protocol/session-events/checker.ts`) | 449 lines | Python port, run on every stream a test produces |
| Golden request layouts (`harness/__golden__/request-layout`) | 9 files | same JSON, compared after a provider-neutral normalisation |
| Fenced host tests: `fenced-actor.test.ts`, `.integration.test.ts`, `session-record.test.ts`, `session-lines.test.ts`, `storage.integration.test.ts` | 10 files | ported; they now describe our actor directly |
| Strategy conformance battery (`hosts/runtime/strategy-conformance.integration.test.ts`): dead-owner takeover, live-owner respect, cross-instance sync, HITL parity | 1 file, 1,500 lines | ported; runs on SQLite and Postgres |
| Failpoint tests (`sqlite-failpoints`, `sqlite-lifecycle-failpoints`) | 2 files | the failpoint harness of 13.3 |
| Simulation tests (`fenced-actor.dst.test.ts`, `core-subagents.dst.test.ts`) | 2 files | deterministic simulation: fake clock, in-memory store with injected faults, seeded interleavings |
| Integration tests, `e2e/fixtures` agents, channel conformance kit | 1,398 files, about 30 agents | ported per feature, listed in each PR |

v3 did not port the fenced host tests, the conformance battery or the
simulation tests, because they test eve's actor. In v4 they are the most
valuable tests we have.

### 13.3 Chaos and multi-node tests

| Test | How | Passes when |
|---|---|---|
| **Failpoints** | An environment variable names a point from the crash matrix; the process calls `os._exit` there. One test per row that a kill can reach. Runs on SQLite and Postgres. | the row's stated outcome holds and the stream passes the checker |
| **Kill soak** | 3 workers, 200 sessions of 6 steps with a counting tool; `kill -9` a random worker every 2 s for 200 kills | every session finishes; no tool body ran after another run of the same call was recorded as started; every line number appears once; every delivery consumed once |
| **Zombie** | `SIGSTOP` a worker mid-tool for twice the lease, then `SIGCONT` | its commits match zero rows; the tool body ran at most once; the model saw "outcome unknown" |
| **Partition** | toxiproxy between one worker and Postgres: cut, delay, drop half the packets | the cut-off worker stops by its local deadline; takeover within the budget; no double execution |
| **Postgres restart** | restart the server under load | sessions resume; no committed line lost |
| **Postgres failover** | primary with a synchronous standby; kill the primary and promote | no committed line lost; the kill-soak invariants hold. The same test with an asynchronous standby records what is lost, for the documentation. |
| **`NOTIFY` loss** | kill listener connections at random | budgets for the poll fallback hold |
| **Bus loss** | stop Redis, or block `eve_delta` | streams still complete from the log |
| **Clock skew** | run workers with clocks 60 s apart | no double owner; timers fire by the database clock |
| **Rolling deploy** | replace 3 workers one by one under load, new build has a newer checkpoint version | no turn restarts from its start; old workers never claim new checkpoints |
| **Pool exhaustion** | pool of 2 with 200 sessions | slower, no errors |
| **Load** | 3 workers, 10,000 parked sessions, 500 streaming | budgets of 13.1 across nodes; flat memory |
| **Soak** | 24 hours of mixed traffic | table bloat bounded; no leak |

### 13.4 Following upstream

Unchanged from v3: `upstream.toml` maps each Python module to the upstream
paths it ports and the commit it matches; `scripts/upstream_diff.py` lists
changed files per module and flags the stream version, the record schema,
routes and the event catalog. We follow eve releases, not commits. Until
phase 1 is done the stream stays at v27. One sync PR per release. The
fenced host is recent code and still moving (`bench/vercel-stack.md`,
section 5), so `hosts/fenced` and `hosts/runtime` are watched closely.

## 14. Feature coverage

Owner: **E** = eve-python, **F** = fork, **TS** = eve's TypeScript package
used unchanged.

| eve feature (docs) | Phase | Owner | Vercel piece → replacement, notes |
|---|---|---|---|
| `agent/` layout, discovery, `info` | 1 | E | Rolldown, Nitro → `importlib`, ASGI |
| Agent config: model, reasoning, limits, caching, retention | 1, 3 | E + F | AI Gateway → fork providers; `workflow.*` keys become actor settings |
| Instructions: md, module, directory, roles, dynamic | 1, 3 | E | none |
| Sessions, turns, steps, recovery | 1 | E | Workflow SDK → the fenced actor |
| Session API, NDJSON stream, positions, reconnect | 1 | E | Workflow streams → `eve_lines` |
| Session views and selectors | 1 | E | none |
| Human in the loop: approvals, questions, responders | 1 | E | hooks → inbox rows and parked rows |
| Steering, queue, delivery keys | 1 | E | none |
| State: `define_state` | 1 | E | in `context.userState`; large values in blobs |
| Hooks, custom data events | 1 | E | run after the commit; `durable` hooks through the outbox |
| Session context: `ctx.session`, `ctx.get_sandbox()` | 1, 3 | E | none |
| Default harness, compaction, clear | 1, 3 | E + F | compaction handoff → a new history epoch |
| `define_harness` layers | 3 | E + F | none |
| Tools: define, approval, model output | 1 | E + F | none |
| Workflow tools, durable waits | 2 | E | `"use workflow"` → journaled durable tool bodies |
| Tasks: background calls, `eve__task_wait` | 2 | E | child actors and durable tools |
| Built-in tools | 3 | E on F | `just-bash` → host sandbox in a temp directory |
| Sandbox: host, Docker, custom | 3 | F + E | Vercel Sandbox → Docker; gVisor runtime; Firecracker later |
| Skills, deferred and dynamic skills | 3 | E | none |
| Connections: MCP, OpenAPI, auth modes | 3 | E + F | Vercel Connect → our OAuth with `authlib`, encrypted tokens in Postgres |
| Dynamic capabilities: `define_dynamic` | 3 | E | resolved in the step before the model call |
| Subagents, `agent` tool, messaging | 3 | E | child actors |
| Remote agents | 3 | E | OIDC → signed service tokens |
| Memory: slots, file and custom providers | 3 | E | Vercel Blob → Postgres, local disk or S3-compatible |
| Schedules, dynamic schedules | 3 | E | Vercel Schedules → `eve_schedules` and the sweeper |
| Decide: model routing, typed questions | 3 | E + F | Gateway model list → configured providers |
| Auth walk, verifiers, network policy | 3 | E | `vercelOidc()` → JWT, API key, HMAC verifiers |
| Security model, credential brokering | 3 | E | none |
| Attachments, uploads, media in tool results | 3 | E | Blob → `eve_blobs` or S3-compatible |
| Observability: instrumentation, OTel | 3 | E + F | Agent Runs → OpenTelemetry and `eve-python sessions` |
| Retention, encryption, residency | 2, 3 | E | retention job; column encryption |
| Deployment and operations | 2 | E | Vercel deploy → Docker Compose: app, Postgres, optional Redis |
| Multi-deployment handoff | 2 | E | Workflow routing → release at a step boundary; checkpoint versions |
| Channel contract, eve HTTP channel, custom channels | 1, 4 | E | none |
| Slack, Telegram (first); Discord, Teams | 4 | E | chat SDK → Python platform clients |
| WhatsApp (Meta or Twilio); Twilio SMS | 4 | E | their APIs |
| iMessage: Photon, Linq | 4 | E | third-party services |
| GitHub, Linear; A2A, MCP server channel; Recall meetings | 4 | E | their APIs |
| Patterns (`patterns/*`) | 4 | E | each becomes an example with a test |
| Client SDK, frontends, dev TUI | 1 | TS | used unchanged against our `baseUrl` |
| CLI | 1, 2, 5 | E | `eve link`, `eve deploy` have no equivalent |
| Evals | 5 | E | none |
| Code mode | 5 | E | JavaScript program → Python program in the sandbox |
| Extensions, portable bundles | 5 | E | npm packages → Python packages; a wheel or OCI image |
| Self-modification, custom skills, self-improvement | 5 | E | "on Vercel" evidence store → Postgres |
| `eve-code`, git, computer use, browser, desktop, video, Slack canvas | 5 | E | Connect-brokered `gh` → our broker; Gateway video → fork providers |
| ACP, UCP | 5 | E | none |
| Engine-free embedding on SQLite | 1 | E | now the development mode |
| Optional engines: Temporal, DBOS | 6 | E | later; behind the seams of 9.4 |
| Browser and Durable Object embedding, upgrade guides, pre-v27 back-compat | n/a | n/a | not ported |
| Vercel Board channel, `eve/vercel`, Agent Runs view | n/a | n/a | Vercel products |

## 15. Roadmap

One row is one PR with its tests. **Size:** S is up to about 400 lines
including tests (1 to 2 days). M is 400 to 1,200 (3 to 5 days). L is 1,200
to 3,000 (1 to 2 weeks). Anything larger is split before it starts. Sizes
are estimates from the size of the eve source being ported [J].

<!-- progress -->
| # | Item | Depends on | Size | Done when |
|---|---|---|---|---|
| **0** | **Foundations** | | | |
| 0.1 | Package skeleton, CI (ruff, mypy, pytest, import-linter); remove `vercel-workflow`, `vercel-ai-sdk`, `dbos`; fork as a path dependency | none | S | CI green; `uv tree` shows no Vercel package; the import rules of 3.4 are enforced |
| 0.2 | `upstream.toml` and `scripts/upstream_diff.py` | none | S | the script lists changes between two upstream commits per module |
| 0.3 | Event models generated from eve's catalog; envelope, positions, transport records | none | M | eve's recorded streams parse and serialise back equal |
| 0.4 | Stream contract checker and its autouse fixture | 0.3 | M | eve's checker tests pass; a hand-broken stream is rejected |
| 0.5 | Harden the prototype into a spike: fenced commit, start record before the tool, liveness lock, outbox row, failpoint harness, on Postgres and SQLite | none | M | crash-matrix rows R3, M3, T2, T6 and C2 pass on both stores; b1 to b6 are at or better than the prototype; **or this plan is changed** |
| 0.6 | Differential harness: run a scripted scenario on upstream eve's `sqlite()` runtime under Node and write normalised NDJSON | 0.4 | M | three scenarios produced and accepted by our checker |
| 0.7 | Fork PRs F0 to F3, F5, F11 | none | see 10.3 | merged in the fork |
| **1** | **Core session on one node** | | | |
| 1.1 | Kernel: `decide`, `continuation`, `wait`, `admission`, `after_model`, `relay`, `projection`, `principal`, `work_phase`, `interrupted_batch` (1,044 lines upstream) | 0.1 | L | eve's 11 kernel test files pass in Python; no import outside the package |
| 1.2 | Session machine, part 1: batches, work phases, calls, transitions, commit, `drop_closed_records` | 1.1 | L | eve's session-machine tests for these files pass |
| 1.3 | Session machine, part 2: deliveries, interactions, history, context changes, receipts | 1.2 | L | the rest of eve's 8 session-machine test files pass |
| 1.4 | Session projection: fold, tables, views, selectors (2,908 lines upstream) | 0.3 | L | eve's 5 projection test files pass; folding eve's recorded streams gives eve's views |
| 1.5 | Store port, migration runner, SQLite backend | 0.5 | L | the store conformance suite passes on SQLite |
| 1.6 | Postgres backend; committer with group commit; line builder | 1.5 | M | the conformance suite passes on Postgres; commit p50 ≤ 1 ms; a stale fence writes nothing |
| 1.7 | Model step: one model call through the fork; request layout; facts; deltas to the memory bus; steering flags; transport retry; history repair | 1.4, F1, F3, F11 | L | golden request layouts match; scripted streams pass the checker |
| 1.8 | Tool executor: inline tools, start record before the body, input errors as results, `to_model_output`, `idempotency_key` | 1.3, F5 | M | a counting tool never runs twice across the T rows |
| 1.9 | `run_core_step`: context, principals, admit, recovery of interrupted calls, controls, stops | 1.7, 1.8 | L | eve's `core-step.test.ts` scenarios pass |
| 1.10 | Actor: accept and claim, drive loop, slice plan, commit transition, waiters, controls, error release, lease keeper, sweeper, local timers | 1.6, 1.9 | L | eve's `fenced-actor` tests pass; b1, b2, b5 and b6 budgets met |
| 1.11 | Interactions: approvals, questions, responders, remembered approvals, stale answers | 1.10 | M | eve's HITL fixtures pass; a parked session holds no task |
| 1.12 | Steering, queue and cancel | 1.10, F2 | M | eve's steering and cancel tests pass; b4 budget met; the cancel differential scenario is equal |
| 1.13 | Recovery: failpoints for every one-node row of the crash matrix; turn failure codes | 1.10 | M | all those rows pass on SQLite and Postgres |
| 1.14 | Compaction and clear (basic path) with history epochs | 1.10, F10 | M | a failed compaction keeps the old epoch; a 300-step session stays under the window |
| 1.15 | Agent loader: `instructions.md`, `agent.py`, `tools/`, naming rules, `define_state`, hooks | 1.8 | L | eve's `weather` fixture, translated, loads and runs |
| 1.16 | `SessionRuntime`, session handles, stream reader with cursor, heartbeat and read lease | 1.10, 1.4 | M | reconnect at every line of a recorded session gives the same events |
| 1.17 | HTTP: `/eve/v1` routes, NDJSON stream, health, info v5, `local_dev` auth, uploads | 1.16 | L | eve's `fetch-handler` integration scenarios pass |
| 1.18 | CLI: `dev`, `start`, `migrate`, `info`, `sessions`; `examples/weather` | 1.17, 1.15 | M | `eve-python dev` serves the example from a SQLite file in under 2 s |
| 1.19 | Client gate and differential gate in CI | 1.17, 0.6 | M | eve's TypeScript client runs its scenarios against our server; streams equal |
| 1.20 | Benchmarks b1 to b7 on the real runtime, as CI assertions | 1.17 | S | the one-node budgets of 13.1 hold |
| 1.21 | Checkpoint fixtures and the upgrade test | 1.10 | S | a recorded checkpoint loads, runs a step, and passes the checker |
| **2** | **Several nodes and operations** | | | |
| 2.1 | Listener, `NOTIFY` wake-ups, poll fallbacks | 1.10 | M | cross-node steering and approval budgets met; they still pass with the listener killed |
| 2.2 | Liveness lock, dead-owner claim, watchdog | 2.1 | M | `kill -9` to takeover p99 ≤ 1 s with two workers |
| 2.3 | Delta bus: Postgres with coalescing; Redis | 2.1 | M | b7 budgets across nodes on both |
| 2.4 | Outbox: dispatcher, order per address, retry, dead rows, durable hooks | 1.10 | M | rows C2 to C5 pass; a fake channel sees each key once |
| 2.5 | Capacity, back-pressure, readiness, `worker`, `--no-drive`, warm cache after release | 2.1 | M | a full worker leaves sessions for others; `503` at the stated age |
| 2.6 | Graceful shutdown, handover, rolling deploy and mixed-version tests | 2.2 | M | no turn restarts from its start in a rolling deploy |
| 2.7 | Timers end to end: expiry, idle timeout, `POST /eve/v1/wake` | 2.1 | S | timers fire once, never early, after a full stop of all workers |
| 2.8 | Durable tools: `ctx.step`, `ctx.sleep`, `ctx.ask` (port of `hosts/fenced/durable-tools.ts`) | 1.11 | M | eve's `durable-tools.test.ts` passes |
| 2.9 | Tasks: background calls, `eve__task_wait`, hold and cancel rules | 2.8 | L | eve's task fixtures pass |
| 2.10 | Chaos suite: kill soak, zombie, partition, Postgres restart and failover, `NOTIFY` and bus loss, clock skew, pool exhaustion | 2.2, 2.4 | L | every row of 13.3 passes in the nightly run |
| 2.11 | Deterministic simulation tests; multi-node load and soak | 2.2 | L | 10,000 seeded interleavings with injected faults keep the invariants; load budgets met |
| 2.12 | Retention job, session listing, encryption at rest, `doctor` | 1.10 | M | an ended zero-retention session leaves no row; `doctor` reports the durability level |
| 2.13 | Docker Compose (two app nodes, Postgres, optional Redis); operations guide | 2.6 | S | the compose file passes the kill soak |
| **3** | **Harness completeness** | | | |
| 3.1 | Provider-run tools, web search and fetch tools | 1.8, F4 | M | eve's provider-tool history tests pass |
| 3.2 | Sandbox lifecycle, workspace seeding, host and Docker providers, warm pool, custom providers | 1.15, F6 | L | acquire from the warm pool ≤ 100 ms; files survive a stop |
| 3.3 | Built-in tools: `bash` with reconcile, `read_file`, `write_file`, `edit_file`, `glob`, `grep`, `sleep`, deferred-tool search | 3.2 | L | eve's built-in tool tests pass; row S7 passes |
| 3.4 | Skills: markdown, modules, supporting files, deferred, `eve__skill` | 3.2 | M | eve's skill fixtures pass |
| 3.5 | Connections: MCP and OpenAPI, static and per-caller auth, approval, prewarm | 1.11, F7, F8 | L | eve's connection tests pass |
| 3.6 | OAuth sign-in: `awaiting_sign_in`, callback route, encrypted token store | 3.5 | M | a sign-in survives a worker kill between redirect and callback |
| 3.7 | Dynamic capabilities: `define_dynamic` | 1.15 | M | eve's dynamic fixtures pass |
| 3.8 | Subagents as child actors: declared, `agent` tool, relayed interactions, usage roll-up, descendant streams, external harnesses | 2.9 | L | eve's subagent tests pass; rows S1 to S4 pass |
| 3.9 | `define_harness` layers and the default layers; prompt caching | 1.7, F9, F12 | L | every accuracy row of 11.1 has a passing test; cached-token share ≥ 0.9 on a 10-turn session |
| 3.10 | Compaction in full: kept tail, fallbacks, failure codes, custom strategies | 1.14 | M | eve's 18 compaction test files pass |
| 3.11 | Memory: slots, scope, table and file providers, custom providers | 1.15 | M | eve's memory tests pass |
| 3.12 | Schedules and dynamic schedules | 2.7 | M | row S5 passes; a missed fire runs once |
| 3.13 | Auth walk, verifiers, principals, multiplayer identity, network policy | 1.17 | L | eve's auth and principal tests pass |
| 3.14 | Credential brokering for sandbox processes | 3.2, 3.6 | M | a sandbox process calls an API with no secret in its environment |
| 3.15 | Attachments and uploads; media in tool results | 1.6 | M | eve's attachment tests pass |
| 3.16 | Structured output per turn; `decide` | 1.7 | M | eve's output-schema tests pass |
| 3.17 | Observability: instrumentation files, OTel spans, content policy, redaction | 1.10 | M | one trace per turn across a node change, seen in Jaeger and Langfuse |
| 3.18 | Limits: spend cap, step and turn limits, run-data retention | 2.12 | M | eve's limit tests pass |
| 3.19 | Remote agents | 3.8, 3.13 | M | two eve-python servers delegate to each other |
| 3.20 | Eager tool execution and `max_steps_per_slice`, opt-in | 1.10 | M | recovery rules still hold with both on |
| **4** | **Channels** | | | |
| 4.1 | Channel contract: adapter, address table, dedupe, continuation tokens, audience, interaction prompts | 2.4 | L | the conformance kit passes on a fake channel |
| 4.2 | `ctx.to()`, cross-channel hand-off, seeded history | 4.1 | M | eve's cross-channel tests pass |
| 4.3 | Channel conformance kit; custom channels | 4.1 | M | kit documented and used by 4.4 |
| 4.4 | Slack | 4.3 | L | kit and recorded-webhook replay pass; checked by hand against Slack |
| 4.5 | Telegram | 4.3 | M | the same, against Telegram |
| 4.6, 4.7 | Discord; Teams | 4.3 | L each | kit passes |
| 4.8, 4.9 | iMessage on Photon; on Linq | 4.3 | M each | kit passes |
| 4.10, 4.11 | WhatsApp on Meta's Cloud API; on Twilio (with SMS) | 4.3 | M each | kit passes |
| 4.12 to 4.17 | GitHub; Linear; A2A; MCP server channel; Recall meetings; UI message stream route | 4.3 | M each | kit passes |
| **5** | **Tooling and extras** | | | |
| 5.1 | Evals: cases, assertions, judge, targets, reporters, tool stubs, CI | 1.17 | L | eve's translated eval fixtures run |
| 5.2 | CLI: `init`, `add`, `eval`, `build` | 5.1 | M | a new project runs from `init` to a passing eval |
| 5.3 | Extensions as Python packages; portable bundles | 3.7 | M | an example extension mounts |
| 5.4 | Code mode in Python | 3.3, 2.8 | L | its own eval set passes; a paused program resumes after a worker kill |
| 5.5 | Self-modification; custom skills; self-improvement | 3.4, 5.1 | L | a proposed change applies and the next turn uses it |
| 5.6 | Coding, git, computer-use, browser, desktop, video extensions | 5.3, 3.14 | L each | each has a mounted example |
| 5.7 | ACP; UCP | 4.1 | M each | protocol conformance tests pass |
| **6** | **Optional engines (later)** | | | |
| 6.1 | Document the `Scheduler`, `Waker` and `ContinuationDriver` seams; one example driver that runs a long job on Temporal or DBOS | phase 3 | M | the example job survives a worker kill; the core has no engine import |
<!-- /progress -->

### Definition of done

| Phase | Done when |
|---|---|
| 0 | CI is green with the import rules. The checker rejects a broken stream. The spike passes its five crash rows on both stores and meets the prototype's numbers, or this plan is changed. F0 to F3, F5 and F11 are merged in the fork. |
| 1 | `examples/weather` runs with `eve-python dev` on a SQLite file and with `eve-python start` on Postgres. **eve's TypeScript client and web chat work unchanged**: streaming, tool calls, approvals, questions, steering, cancel, reconnect. The differential gate is green. Every one-node row of the crash matrix passes. The one-node budgets of 13.1 hold. |
| 2 | Two app nodes on one Postgres: `kill -9` of either loses nothing and recovery meets the budget. The chaos suite passes nightly. A rolling deploy restarts no turn. 10,000 parked and 500 streaming sessions meet the budgets. |
| 3 | Every phase 3 row of section 14 has an example agent and tests. eve's translated `e2e/fixtures` for tools, HITL, sandbox, skills, subagents, memory, schedules, compaction and tasks pass. A session runs with Anthropic, OpenAI and Ollama. Every row of 11.1 has a test. |
| 4 | Each channel passes the conformance kit and a recorded-webhook replay. Slack and Telegram are checked by hand against the live services. |
| 5 | `eve-python eval` runs eve's translated eval fixtures. Code mode passes its own eval set. Each extension has a mounted example. |
| 6 | The example driver works and the core still imports no engine. |

### Size of phases 1 and 2 against v3

| | v3 | v4 |
|---|---|---|
| Items in phases 0 to 2 | 29 | 41 |
| Infrastructure we write | event store (2 tables), delta bus, session workflow, 3 activities | store port with 2 backends (12 tables), actor, lease keeper, liveness, sweeper, committer, outbox, delta bus, failpoint and simulation harnesses |
| Removed | | Temporal server, dev-server download, workflow sandbox rules, `Replayer` in CI, Worker Versioning, continue-as-new, heartbeat tuning, zombie-activity fencing |

v4 is more of our own code in phases 1 and 2, by my estimate 30% more [J].
What it buys is in the benchmark and in section 16.1.

## 16. Risks and open questions

### 16.1 What we give up by not using Temporal, and how each gap is covered

| Temporal gives | Without it | Cover | What stays open |
|---|---|---|---|
| A durability core proven at scale for years | We own the lease, the fence and the commit | The design is eve's and ships in eve; eve's fenced-host tests and conformance battery are ported; failpoints for each crash row; simulation tests; a nightly chaos suite | Ours is new code. Expect bugs found by the chaos suite in phase 2, and budget time for them. |
| A web UI for every workflow: history, pending work, stack | None | `eve-python sessions` commands, SQL views, OTel traces in Jaeger or Langfuse, the event log itself | No point-and-click operations UI. Building one is not in this plan. |
| Schedules with backfill, pause, overlap policies, jitter | A table and a sweeper with one policy each | enough for eve's schedule features | Rich schedule policies; an engine can take this seam. |
| Durable timers at very large scale | A partial index on `wake_at` | fine to millions of rows on one Postgres [C] | Beyond one primary, timers follow the session shard. |
| Activity retries with policies, heartbeats and timeouts for any code | Tool calls are not retried by default; durable tools journal their steps | this is eve's rule, not a loss, for tools | General long-running job orchestration is thinner. The `ContinuationDriver` seam is where an engine helps. |
| Durable code as plain functions (replay) | Only durable tool bodies and code-mode programs, with recorded step results | matches eve's built-in durable driver | Authors of durable tools must keep step IDs stable. |
| Worker versioning and safe deploys of changed workflow code | Not needed: state, not history | checkpoint versions, fixtures, mixed-version test | A wrong upgrade function corrupts sessions. Fixtures from every release guard it. |
| Task queues with rate limits, priorities, fairness | Per-worker limits and semaphores | enough for one team's agents | Cluster-wide rate limits and tenant fairness are not built. |
| Multi-cluster replication, namespaces | One Postgres | HA with a synchronous standby (Patroni, CloudNativePG) | Postgres is the scaling ceiling and the single point of failure. A shard router keyed by `root_id` is the next step, not built. |
| Visibility search over workflows | SQL | indexes on the session table | none |
| Someone else's on-call knowledge and documentation | Ours | an operations guide in 2.13 | A smaller community to ask. |

What we gain, from the benchmark: 2.2 ms against 100 ms of engine time per
step; steering in 1 ms against 600 ms; crash recovery under 1 s against
18 s; one service to run instead of three; a kernel free of determinism
rules.

### 16.2 Other risks

| Risk | Why it is real | Answer |
|---|---|---|
| A fencing bug causes a double side effect | the hardest class of bug to see | every write goes through one `Store` method that takes the fence; the zombie test; the kill-soak invariant on tool run counts; simulation tests |
| Asynchronous replication loses commits on failover | Postgres acknowledges before the standby has the data | decision 3; `doctor` reports it; the failover test documents what is lost |
| `NOTIFY` does not scale with commit rate or node count | a database-wide lock at commit; every listener gets every message | measured fine at 3,900 commits per second; the load test watches it; the line wake-up can move to the bus; Redis option |
| Dedicated connections are not available (managed pooler only) | advisory locks and `LISTEN` need a session | fall back to lease expiry and polling; recovery becomes 5 s; decision 1 |
| The event loop is blocked by a synchronous tool | Python | lease keeper in its own thread; loop-lag metric; tools that block are run in a thread |
| Session row bloat from frequent updates | MVCC | `fillfactor`, heap-only heartbeats, small state, autovacuum settings, the soak test |
| State grows without bound in some feature | a new feature stores a list in state | the flat-size assertion over 200 steps runs on every example agent |
| Stricter than eve in ways that change the stream | awaited start records and more commits could reorder or split lines | the differential gate compares streams with eve's own runtime; a difference is a bug to fix on our side |
| eve's fenced host is new and changing | `research/localization-seams-and-eve-core.md` is "in-progress"; checkpoint v20 is recent | follow releases; `upstream_diff.py` flags `hosts/fenced` and the record schema |
| Upstream moves fast | 475 to 668 commits a month [V] | stream v27 until phase 1 is done; one sync PR per release |
| Size | `packages/eve/src` is about 330k lines | channels and extensions are one PR each and can run in parallel |
| Fork drift | 56 ahead of upstream [V] | F0 first; small PRs |
| Python throughput per process | one event loop; JSON encoding of state on each commit | 905 steps per second measured; more processes per node; `orjson`; state stays small |
| Ambiguous channel sends duplicate | no platform-side dedupe on Telegram | decision 5; Slack lookup by metadata [C] |
| Sandbox isolation with plain Docker is weak for untrusted code | shared kernel | gVisor runtime flag from the first Docker item; Firecracker later |
| Ollama and small models handle tools poorly | not all models follow tool schemas | the accuracy layers of 11.1; phase 3 runs a session on Ollama as part of done |

### 16.3 Open questions that are not decisions for you

1. **[C]** Does one awaited commit for "model reply plus start records"
   keep the per-step budget at 2.2 ms once state is real-sized? Spike 0.5
   answers it. If not, the start record of tools declared read-only rides
   in the group commit without being awaited, which is eve's behaviour.
2. **[C]** Does the stricter commit order change any line grouping against
   eve's runtime? The differential harness (0.6) answers it early.
3. **[C]** Can Slack's message metadata be read back fast and reliably
   enough to dedupe an ambiguous send? Item 4.4.
4. **[C]** How much does `reconcile` for `bash` need from the Docker
   sandbox (F6)? A detached exec with output files is the plan.
5. **[J]** `asyncpg` or `psycopg` 3. The plan uses `asyncpg`, as the
   prototype did. The `Store` port hides the choice.
