# Delivery guarantees and the crash matrix

Part of [plan v4](../plan.md). Paths such as `kernel/interrupted-batch.ts`
are relative to `upstream-eve/packages/eve/src/`. Commits A to D are defined
in [actor-runtime.md](actor-runtime.md), section 4.1.

Marks: **[V]** read in source or measured here. **[J]** my judgment.
**[C]** a claim to prove with a test before we rely on it.

## 1. What is guaranteed

| Thing | Guarantee | Mechanism |
|---|---|---|
| A state transition of a session | exactly once | the fenced commit: `fence`, `owner_id` and `version` must match |
| A line in the event log | exactly once, in order, no gaps | `seq` is assigned in the commit that changes state |
| An inbound delivery with a key | processed once | primary key `(session_id, delivery_id)` on `eve_inbox` |
| An inbound delivery without a key | at least once if the sender retries | the server makes a key, but the sender cannot repeat it. Clients and channels must send keys. |
| A model call | at least once | a call whose reply was not committed runs again |
| A tool call | **at most once** after its start is committed; the model is told when the outcome is unknown | intent before effect, then no automatic re-run |
| A tool call marked `idempotent` | at least once, with one stable key | re-run on recovery with the same `idempotency_key` |
| A channel send | at least once, with a stable `dedupe_key`; once where the platform can dedupe or be asked | the outbox |
| An authored hook | at most once after its line is written | runs after the commit, in the owner's process; not retried. eve: "Hooks and channel handlers do not run again for the events the interrupted attempt wrote." [V] |
| A hook declared `durable` | at least once | delivered through the outbox instead |
| A message from a child session to its parent | exactly once | the child's commit inserts the parent's inbox row in the same transaction |
| A schedule fire | at most once per slot | `delivery_id = sched:<id>:<slot>` |
| A token delta | none; any may be lost | the bus is lossy by contract (`protocol/session-events/envelope.ts:19`: "Any progress record may be missing") |

No engine gives exactly-once for an external side effect. Temporal, Restate
and DBOS give at-least-once activities and ask for idempotent code. eve says
so about itself: "Recovery doesn't make external effects exactly-once"
(`docs/concepts/execution-model-and-durability.mdx`) [V]. What this design
adds over eve's fenced host is in section 6.

These guarantees assume Postgres does not lose an acknowledged commit. See
row P4 and the durability requirement in section 7.

## 2. Model calls after a crash

- A model call has no side effect outside the provider's bill, so running
  it again is safe.
- The interrupted attempt's run ends `abandoned` on the stream
  (`ModelOutcome`, `protocol/session-events/families/model.ts:38`) [V].
  Clients that showed its deltas discard them by `runId`; eve's client
  already does this.
- The new attempt has a new `runId`. Its events follow the lines the
  interrupted attempt wrote.
- Provider-side tools that ran inside the lost call (web search) may run
  again. eve accepts the same.
- More than three interrupted steps in one turn fail the turn with
  `STEP_INTERRUPTED` (`MAX_TURN_INTERRUPTIONS = 3`,
  `kernel/session-state.ts:40`; `core-step.ts:142-163`) [V]. The session
  stays open.
- Cost control: a recovery that would repeat a model call first checks the
  session's spend cap.

## 3. Tool calls after a crash

A tool call is in one of these states in the checkpoint (`kernel/work-phase.ts`):
`pending`, `awaiting_approval`, `awaiting_sign_in`, `ready`,
`running_driver`, `running_task`, `settled`. The stream adds whether the
call's start (`call.started`) was written.

| State at the crash | After recovery | Why |
|---|---|---|
| `ready`, start not committed | runs, once | intent before effect: without the committed start, no worker ever began the body |
| start committed, no result | **outcome unknown**: not run again; settled with an error result the model reads | the body may have run fully, partly or not at all |
| result committed (commit C) | kept; not run again | "settled is final" (`reduceWorkPhase` returns the settled phase unchanged, `kernel/work-phase.ts:151-153`) [V] |
| `awaiting_approval`, answer not yet in the checkpoint | still waiting; the answer is in the inbox and is applied | the inbox row is durable |
| `awaiting_approval`, approval accepted in the stream but the call never started | marked ready and run | `recoverInterruptedBatch`, action `mark_ready` (`kernel/interrupted-batch.ts:57-64`) [V] |
| `running_driver` (subagent, durable tool) | the driver resumes from its own state | the continuation state is in the checkpoint |

This is eve's rule: "A tool call whose start is in the recovered stream
doesn't run again. The model reads each such call's name, input, and known
status ... The model decides what to call again." [V]

### 3.1 The "outcome unknown" repair

On every claim, before anything else in the step, `run_core_step` calls the
port of `settleInterruptedCalls` (`core-step.ts:147-163`), which applies
`interruptStartedCalls` and `recoverInterruptedBatch`
(`kernel/interrupted-batch.ts`):

1. Each started call without an outcome settles as interrupted. The model
   sees a tool result with the text eve uses: "The previous attempt ended
   without a recorded result; execution outcome is unknown; verify external
   state before repeating side effects."
   (`execution/model-port/tool-history-repair.ts:37-40`) [V]
2. The interrupted attempt's open model run, unfinished calls, and the
   approvals or questions it asked end `abandoned`. The model asks again if
   it still needs them.
3. The turn's interruption count goes up by one.
4. Before every model request, `repair_tool_history` makes sure each tool
   call in history has exactly one result, because providers reject a
   request that has a call without one.

### 3.2 Turning "unknown" into "known"

Two optional hooks on a tool definition. Both are additions to eve [J].

- `idempotent=True`: the tool promises that a repeat with the same
  `ctx.idempotency_key` has no further effect. A started call without a
  result is then run again on recovery instead of reported unknown.
- `reconcile(call, ctx)`: asked on recovery whether the call happened. It
  returns the result, "did not happen" (the call runs), or "unknown" (the
  default path).

The built-in `bash` tool uses `reconcile`. A command runs in the sandbox
container, which outlives the worker. Each command writes its output and
exit code to a file named after the call ID inside the sandbox. On recovery
the tool finds the command still running and waits for it, or finds it
finished and returns its real output. So a worker crash during a long build
does not lose the build [C].

### 3.3 Stable keys

`ctx.idempotency_key` is `sha256(session_id, turn_id, call_id)`. Call IDs
are made unique per session (`execution/model-port/call/unique-call-ids.ts`)
[V], so the key is stable across retries and unique across calls. Tools pass
it to APIs that accept one (Stripe, most payment and email APIs).

## 4. Channel sends: the outbox

1. **Write.** A channel handler turns committed facts into send operations.
   They are inserted into `eve_outbox` in the commit that wrote the facts.
   `dedupe_key = <session>:<line>:<index>:<op>`. A fact and its send are
   atomic: there is no state where the reply is recorded and the send is
   forgotten.
2. **Send.** After the commit, the owner's dispatcher claims the rows
   (`status = 'sending'`, `locked_by`, `locked_until = now() + 30 s`) and
   calls the platform with a 10 s timeout. The claim is a conditional
   update, so a row has one sender at a time.
3. **Settle.** Success sets `sent` and `provider_id`. A retryable failure
   sets `pending` with `next_attempt_at` from backoff, or from the
   platform's `retry_after`. A permanent failure sets `dead` and writes a
   fact to the session, which eve reports as an undelivered reply
   (`channel/undelivered-reply.ts`) [V].
4. **Sweep.** The sweeper claims rows that are due, including `sending`
   rows whose lock expired because their sender died.
5. **Order.** Rows for one `(channel, address)` are sent in `id` order. A
   row waits while an earlier row for the same address is not yet `sent` or
   `dead`.
6. **Edits.** Streaming a reply into one Slack or Telegram message by
   editing it uses "latest wins": edit rows for one message share a key and
   the newest payload replaces the older one before it is sent.

**A `sending` row whose sender died** is the one point where a duplicate
can happen: the platform may have accepted the message. Per channel:

| Channel ability | Recovery | Result |
|---|---|---|
| Accepts an idempotency key | resend with the same key | once |
| Can be asked (Slack: message `metadata` carries the `dedupe_key`; read recent history for it) | look first, resend if absent | once, with a small race [C] |
| Neither (Telegram) | policy per operation: `resend` for replies and prompts, `skip` for typing marks, reactions and intermediate edits | a reply may arrive twice; it is never lost |

## 5. The crash matrix

Each row is a point where the process can die (`kill -9`). "Next owner" is
the worker that claims the session afterwards, which may be the same process
restarted. Each row is a failpoint in the test suite (plan, section 12).

### Receiving

| # | Crash point | State left behind | What happens | Visible effect |
|---|---|---|---|---|
| R1 | before the accept transaction commits | nothing | the sender gets no `202` and retries | none |
| R2 | after accept, before the `202` reaches the sender | inbox row; session `runnable` | the sender retries with the same key: `duplicate`, no second turn. Meanwhile the turn already runs. | none |
| R3 | after accept and claim, before the drive task starts | session leased to a dead owner | the liveness lock is gone; the next sweep claims it | start delayed by under 1 s |
| R4 | a channel webhook is delivered twice | `eve_dedupe` row, inbox row | the second is answered `200` and dropped | none |

> **Amended after the phase-1 review (docs/review/phase1-review.md):** progress
> records are now stored lines. eve's client counts every NDJSON record as a
> stream position (`client/open-stream.ts`), so a record that is not stored
> shifts its cursor and a reconnect skips committed lines. The owner buffers
> deltas, merges adjacent ones and stores them with `Store.append_progress`
> (fenced by fence and owner, not version; state is untouched) every 30 ms or
> before the next commit. A run's `model.requested` and `model.started` are
> committed at its first output, so stored deltas always refer to an open
> run; a run a crash left open is settled `abandoned` on recovery. See
> [plan amendment 1](../plan.md#amendment-1-progress-records-are-stored-lines).

### Model call

| # | Crash point | State left behind | What happens | Visible effect |
|---|---|---|---|---|
| M1 | after commit A, before the provider answers | delivery admitted, `turn.started`, `model.requested` | the next owner settles the run `abandoned` and makes the call again | none but delay |
| M2 | while tokens stream | as M1; deltas were on the bus | as M1. The partial text was never stored. | clients drop the abandoned run's text and show the new run |
| M3 | reply complete, before commit B | as M1 | as M1: the model call repeats | one model call paid twice |
| M4 | during commit B | all of B or none of it | none of it: as M3. All of it: as T1. | none |
| M5 | model call aborted by steering, before the next commit | the steering message is in the inbox | the next owner starts the step with that message | none |

### Tool calls

| # | Crash point | State left behind | What happens | Visible effect |
|---|---|---|---|---|
| T1 | after commit B, before any tool body starts | calls started, no results | outcome unknown for each (or re-run if `idempotent`, or `reconcile`) | the model is told and decides; a tool that had not really begun is reported unknown, which is the safe side |
| T2 | while a tool runs | as T1 | as T1. The side effect may be complete, partial or absent. | as T1 |
| T3 | tool finished, before its commit C | as T1 | as T1: the result is lost, the effect happened | the model may repeat the action; tools need `idempotency_key` or `reconcile` |
| T4 | after commit C for one tool, others still running | one result recorded | the recorded result is kept; the others as T2 | none for the finished tool |
| T5 | after all results, before commit D | all results recorded | the next owner writes D and goes on; nothing runs again | none |
| T6 | a zombie worker (paused longer than its lease, then resumed) finishes a tool | the next owner already settled the call as unknown | the zombie's commit matches zero rows; its result is discarded; it aborts | at most one execution of the body |
| T7 | a zombie tries to start a tool | none | its intent commit matches zero rows, so the body never starts | none |

### Waiting

| # | Crash point | State left behind | What happens | Visible effect |
|---|---|---|---|---|
| W1 | parked on an approval; any worker dies | a row with no owner | nothing; nobody was running it. The answer goes to any node. | none |
| W2 | the answer is accepted, crash before it is applied | inbox row `pending`; session `runnable` | the next owner applies it and runs the approved calls | none but delay |
| W3 | approved, commit written, crash before the tool starts | call `ready` with the approval; start committed or not | start not committed: runs once. Start committed: T1. | as T1 at worst |
| W4 | a timer is due while no worker runs | `wake_at` in the past | the first sweep after any worker starts claims it | the timer fires late, never early and never twice |
| W5 | cancel accepted, crash before it is applied | `cancel_requested`; session `runnable` | the next owner settles the turn `cancelled` | none |

### Committing and sending

| # | Crash point | State left behind | What happens | Visible effect |
|---|---|---|---|---|
| C1 | the connection drops during a commit, the worker lives | unknown to the worker | it reads `commit_id` and resends or goes on ([actor-runtime.md](actor-runtime.md), 4.4) | none |
| C2 | after commit D, before the outbox is dispatched | outbox rows `pending` | the sweeper sends them | reply delayed by up to 1 s |
| C3 | during the platform call | row `sending` with a lock | after the lock expires: section 4, "a `sending` row whose sender died" | a possible duplicate on platforms that cannot dedupe |
| C4 | the platform accepted, before the row is marked `sent` | as C3 | as C3 | as C3 |
| C5 | after a commit, before its hooks ran | the facts are written | hooks for those facts do not run; durable hooks are in the outbox and do | a non-durable hook is skipped |
| C6 | during compaction or clear | a context change started | eve's rule: an unfinished clear or compaction ends `interrupted` and its request ends `failed`; it does not run again. A finished clear stays. | the caller retries the control |
| C7 | a turn ended in the last commit, crash before waiters are told | turn settled | a turn that ended stays ended; callers read the result from the stream | none |

### Children, schedules, sandbox

| # | Crash point | State left behind | What happens | Visible effect |
|---|---|---|---|---|
| S1 | parent crashes while a subagent runs | parent parked on the child; the child is its own session | the child continues on its own lease; its result lands in the parent's inbox | none |
| S2 | child crashes | child leased to a dead owner | recovered like any session | delay |
| S3 | between spawning a child and recording it | impossible: the child row, its first inbox row and the parent's state are one transaction | | none |
| S4 | child finished, before the parent is told | impossible: the child's last commit inserts the parent's inbox row | | none |
| S5 | the scheduler crashes after firing, before advancing `next_fire_at` | the delivery exists | the next scheduler fires the same slot again; the key `sched:<id>:<slot>` makes it a duplicate | none |
| S6 | the sandbox container dies | files on the volume; processes gone | the tool call returns an error result; the next call starts a container on the same volume. eve: resume restores files, not processes. | the model sees the error |
| S7 | a worker dies while a sandbox command runs | the command keeps running in the container | `bash` reconciles by call ID (3.2) | none |

### Infrastructure

| # | Failure | What happens | Visible effect |
|---|---|---|---|
| P1 | Network cut between a worker and Postgres | heartbeats fail; at the local deadline (lease − 1 s) the worker aborts its steps. After the lease, another worker claims. Tools that were running: T2. | up to 5 s delay per affected session |
| P2 | Postgres restarts | commits fail and are retried with backoff; leases expire during the outage; after it, sessions are claimed again. Committed state is intact. | a pause the length of the outage plus a few seconds |
| P3 | Failover to a synchronous standby | as P2. No acknowledged commit is lost. | as P2 |
| P4 | Failover to an **asynchronous** standby | the last commits may be lost while their side effects happened: a tool whose start was recorded only on the old primary can run again; a sent message can be sent again | **the at-most-once rule for tools does not hold for the lost window.** See section 7. |
| P5 | The delta bus is down (Redis, or the listener connection) | no token deltas across nodes; completed content still arrives from the log | the reply appears in pieces instead of token by token |
| P6 | A `NOTIFY` is lost | poll fallbacks: 1 s for readers, one heartbeat for drivers, 250 ms for the sweeper | a short delay |
| P7 | A worker's clock is wrong | nothing: leases, timers and schedules use the database clock; the local deadline uses the monotonic clock | none |
| P8 | Two workers believe they own a session | only one has the current `fence`; the other's next write matches zero rows and it aborts | none |
| P9 | The disk fills or the pool is exhausted | commits fail; steps are retried, then the turn fails with `TURN_FAILED`; the session stays open | the turn fails visibly |

## 6. Where this is stricter than eve's fenced host

| Point | eve | eve-python |
|---|---|---|
| Tool start record | scheduled "soon"; may not be saved when the body begins | saved before the body begins |
| State and lines | record first, lines drained afterwards; a reader may wait for a later drain | one transaction |
| A finished tool's result while siblings run | held in memory until the step's next checkpoint | committed when the tool finishes |
| Model reply before tools | saved with the tool-start checkpoint | always saved before tools start |
| Channel sends | sent by the handler after the write; no retry record | outbox row in the same transaction |
| Dead owner detection | lease expiry (30 s), unless the host supplies `isOwnerAlive` | liveness lock, under 1 s |
| Parent and child handoff | separate writes to two records | one transaction |

Each of these is possible only because the store is one SQL database. None
changes what a client sees on the stream.

## 7. What the guarantees need from Postgres

- `synchronous_commit = on` (the default). With `off`, a crash of Postgres
  can lose the last commits, which is row P4 on a single node.
- For high availability, at least one synchronous standby
  (`synchronous_standby_names`), so a failover loses nothing. With only
  asynchronous standbys, row P4 applies for the replication lag at the
  moment of failover, usually well under a second of commits.
- `eve-python doctor` reads these settings and prints which guarantee level
  the installation has.
