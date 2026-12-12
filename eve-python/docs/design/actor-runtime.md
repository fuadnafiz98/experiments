# The actor runtime

Part of [plan v4](../plan.md). Paths such as `hosts/fenced/fenced-actor.ts`
are relative to `upstream-eve/packages/eve/src/`. Tables are defined in
[storage.md](storage.md).

Marks: **[V]** read in source or measured here. **[J]** my judgment.
**[C]** a claim to prove with a test before we rely on it.

## 1. Parts

```text
 HTTP / channel webhook                      other nodes
        │                                         │
        ▼                                         ▼
 ┌─────────────────────────── one eve-python process ───────────────────────────┐
 │ ASGI app          deliver()  ─────────►  Store.accept  (inbox row + claim)    │
 │                                                │ acquired                      │
 │ Actor registry    one task per driven session ▼                               │
 │                   drive loop: plan slice → run_core_step → commit → react     │
 │ Committer         one per session; serial; group commit of facts              │
 │ Lease keeper      own thread, own connection; one heartbeat statement         │
 │ Liveness holder   own connection; holds the worker's advisory lock            │
 │ Listener          own connection; LISTEN eve_wake, eve_lines, eve_delta       │
 │ Sweeper           every 250 ms: due, expired, dead-owner sessions; timers     │
 │ Outbox dispatcher sends rows after commit; sweeps due rows                    │
 │ Scheduler         fires due schedules                                         │
 │ Delta bus         in-process fan-out, plus NOTIFY or Redis across nodes       │
 └───────────────────────────────────────────────────────────────────────────────┘
                              │
                          Postgres
```

One process type does everything by default. `eve-python start` runs the
HTTP server and all loops. `eve-python worker` runs the loops without HTTP.
An API node started with `--no-drive` only accepts and notifies.

The runtime is a port of four eve files, with the storage changes of
[storage.md](storage.md), section 1:

| eve file | What we port |
|---|---|
| `hosts/fenced/fenced-actor.ts` | `acquire`, `driveClaimed`, `commit`, heartbeat, `deliver`, `wake`, error release |
| `hosts/fenced/actor-shared.ts` | `planActorSlice`, `observeMailboxForSlice`, `computeCommitTransition`, waiters, controls (`cancel`, `runControl`, `redrive`) |
| `execution/core/core-step.ts` | `runCoreStep`: the boundary between the host and the pure engine |
| `hosts/runtime/fenced-strategy.ts`, `strategy-shared.ts` | session handles, stream readers, `wakeDueSessions` |

## 2. Life of a delivery

A delivery is a message, an answer, or a control (`cancel`, `clear`,
`compact`, `end`).

1. **Accept.** `Store.accept` runs one transaction: insert the inbox row,
   mark the session `runnable`, bump `inbox_seq`, claim the lease if no live
   owner holds it, and `NOTIFY eve_wake`. It returns `duplicate`,
   `acquired`, `fence`, `version`, `next_line`. This is eve's `acquire`
   (`fenced-actor.ts:255-367`) [V]. The HTTP route answers `202` as soon as
   this transaction commits.
2. **Duplicate.** The same `delivery_id` again inserts nothing and returns
   the current session report with `duplicate: true`
   (`fenced-actor.ts:316-323`). It never steers and never starts a turn.
3. **Acquired.** This process starts a drive task for the session. The task
   belongs to the process, not to the HTTP request: the request has already
   returned. This is "the turn runs inline in the process that received the
   message".
4. **Not acquired, owner is this process.** The delivery joins the running
   drive. If it can be admitted during the active turn, the local steering
   signal fires at once (`fenced-actor.ts:923-934`). No network hop.
5. **Not acquired, owner is another worker.** `NOTIFY eve_wake` reaches the
   owner's listener in about 1 ms. The owner reads its inbox and applies the
   same rule. If the notification is lost, the owner's heartbeat sees
   `inbox_seq` change within one heartbeat interval.
6. **At capacity.** If this process is already driving its maximum, it
   skips the claim (the accept runs with `claim = false`). The row stays
   `runnable` with no owner, and `NOTIFY eve_wake` lets any worker with free
   capacity claim it. The sweeper is the fallback.

### The drive loop

One loop iteration is eve's "slice": one step by default
(`DEFAULT_MAX_STEPS_PER_SLICE = 1`, `actor-shared.ts:36`).

```text
claim → load row and history → check continuation drivers exist
loop:
  plan = plan_slice(record, inbox)          # control, stop, or the next admissible delivery
  result = run_core_step(plan, abort=lease_lost|cancel|shutdown, steering=steering_signal,
                         on_event=committer.add, checkpoint=committer.commit)
  committer.commit(result, runnable, wake_at, release?)   # the fenced commit
  after commit: dispatch outbox, run hooks, settle waiters
  if released: stop
on error: release the lease, keep the inbox row unless its facts were written
```

- `plan_slice` is `planActorSlice` (`actor-shared.ts:296-342`): a queued
  control runs first; then a stop (`cancel`, or `TURN_STEP_LIMIT` after 50
  steps in a turn); otherwise the first inbox row, or the first row that may
  join the active turn.
- `run_core_step` is `runCoreStep`. It restores the context, settles calls
  the last attempt left started (section 5 of
  [crash-matrix.md](crash-matrix.md)), admits the delivery, and runs the
  kernel until it parks, settles, ends, or the slice's step budget is used.
- The commit computes what stays in the inbox and whether to keep the lease
  with `computeCommitTransition` (`actor-shared.ts:370-446`): keep it while
  there is runnable work, a pending cancel, an admissible delivery, a queued
  control or a pending hook-requested end; release it otherwise.
- A released session holds nothing in any process. A parked session is a
  row.

## 3. Lease, heartbeat, liveness and the fence

### 3.1 Three ways to lose a session, three detectors

| Failure | Detector | Time to detect |
|---|---|---|
| Worker process dies (`kill -9`, OOM, crash) | **Liveness lock.** Each worker holds `pg_advisory_lock(EVE_NS, lock_key)` on a dedicated connection. Postgres drops the lock when the connection ends. The claim and the sweep treat a lease whose owner holds no lock as free. | 3 ms for the lock to go [V]; next sweep tick for the takeover |
| Worker host dies, or the network between worker and Postgres is cut | **Lease expiry.** `lease_until < now()`, by the database clock. TCP keepalive on the liveness connection (2 s idle, 1 s interval, 2 probes) usually drops the lock first. | at most the lease, 5 s by default |
| Worker is alive but stuck (event loop blocked, deadlock) | **Watchdog.** The lease keeper thread measures event-loop lag. Over 30 s it stops renewing and the process exits. | 30 s plus the lease |

eve has the same port for the first row, `isOwnerAlive`
(`fenced-actor.ts:105`, `267-282`), and uses it with Web Locks in the
browser [V]. Postgres advisory locks are our implementation.

Measured here [V: `bench/checks/liveness_lock.py`, `bench/checks/takeover.py`]:

- `kill -9` to lock gone: p50 3.4 ms, max 6.0 ms.
- `kill -9` of the owner to another worker holding the lease with the next
  fence, 250 ms sweep, 10 s lease: p50 154 ms, max 244 ms.

The prototype's 6.8 s was a 3 s lease, a 0.5 s sweeper and four more steps
of work. With the liveness lock the lease length no longer sets recovery
time for the common failure.

**Constraint.** The liveness and listener connections must be direct
Postgres connections. A pooler in transaction mode (PgBouncer) breaks
session-level advisory locks and `LISTEN`. The pooled connections may go
through a pooler. Without a direct connection, the runtime falls back to
lease expiry only and says so at startup.

### 3.2 Defaults

| Setting | Default | eve | Why different |
|---|---|---|---|
| Lease | 5 s | 30 s (`DEFAULT_LEASE_MS`) | eve runs in serverless functions with slow, HTTP-based stores. We have a local database and want a 5 s worst case. |
| Heartbeat interval | lease / 3 = 1.67 s | lease / 3 (`fenced-actor.ts:404`) | same rule |
| Sweep tick | 250 ms, with 20% jitter | none: an external cron calls the wake endpoint | we run our own sweeper |
| Local deadline | last successful heartbeat + lease − 1 s, on the monotonic clock | none | lets a cut-off worker stop itself before another worker starts |

### 3.3 Heartbeat

- One statement renews every session this worker drives
  ([storage.md](storage.md), section 3). The prototype sent one statement
  per session.
- It runs in its own thread with its own connection. A tool that blocks the
  event loop for a few seconds must not cost the worker its leases. The
  fence still makes a wrong takeover safe; the thread only makes it rare.
- The result drives three things: a session missing from the result has
  lost its lease, so its abort signal fires; a changed `inbox_seq` makes the
  drive read its inbox; `cancel_requested` aborts the slice.

### 3.4 The fence

Every write the driver makes names `(session_id, fence, owner_id)` and, for
commits, `version`. A worker that lost its lease can do no harm in the
database: its commit matches zero rows and writes no state, no line, no
history and no outbox row [V: `bench/checks/fenced_commit.py`].

The fence cannot reach outside the database. Three rules cover that gap:

1. **Intent before effect.** A tool body starts only after a commit that
   records the call as started has succeeded under the current fence. A
   worker without a valid lease can therefore not start a tool. eve writes
   the start record "soon" and says it "may not be saved yet when the call
   begins" (`fenced-actor.ts:743`, `createOpeningCheckpointScheduler` in
   `actor-shared.ts:495-514`; `docs/concepts/execution-model-and-durability.mdx`,
   "Resuming after a crash") [V]. We wait for it. This is stricter than eve
   and costs one commit per batch of tool calls.
2. **Local deadline.** When the monotonic deadline passes without a
   successful heartbeat, the drive aborts: the model stream is cancelled,
   tool tasks get their cancel signal, and nothing more is sent.
3. **Stable keys.** Every tool call gets `idempotency_key =
   sha256(session_id, turn_id, call_id)`. Every outbox row has a
   `dedupe_key`. A side effect that does repeat can be recognised by the
   receiver.

Lease time always comes from the database (`now()` in SQL), so clock skew
between workers cannot make two workers believe they both hold a lease.

## 4. The step and its commits

### 4.1 Where a step commits

A step is one model call and the inline tool calls that follow it. In eve
the step saves at its end, and also at a tool start through the checkpoint
callback (`core-step.ts:237-248`, `597-600`; `withToolStartCheckpoint`) [V].
We make the save points explicit:

| # | Commit | Waited for by | Contains |
|---|---|---|---|
| A | Admit | the model call | `delivery.admitted`, `turn.started`, session setup on the first message; the user message in history; the inbox row marked `taken` |
| B | Model reply + intents | every tool in the batch | the assistant message, `model.settled`, `content.completed`, and `call.started` for each call that needs no approval. Calls that need approval open their interaction here and the step parks. |
| C | Call results | nothing, unless it is the last | `call.settled` for each tool as it finishes, with the result or a blob reference |
| D | Step end | the next step, a park, a turn end | the tool message in history, turn or step facts, `wake_at`, `runnable`, lease kept or released, outbox rows |

- A tool-less step is one commit (B and D together). A step with tools is
  two awaited commits (B, D); result commits (C) ride between them.
- A crash after B does not repeat the model call. eve repeats it unless a
  tool start forced a checkpoint. This saves model cost and time on every
  recovery.
- A crash after C does not lose a finished tool's result while a slower
  tool in the same batch is still running.

### 4.2 Group commit

Each driven session has one committer. It is eve's `committing` promise
chain with its `buffered` list (`fenced-actor.ts:507-694`) [V], plus the
flush rule of the Workflow SDK's stream writer: no fixed window; the first
write goes at once, and whatever arrives while a write is in flight forms
the next batch (`bench/vercel-stack.md`, section 2.1, "Stream group-commit")
[V].

- `add(facts)` appends to the buffer and returns.
- `commit(snapshot)` appends, then waits for the write that contains its
  facts.
- At most one write is in flight per session. A commit carries every fact
  buffered so far.
- An effect that depends on a fact waits for that fact's commit: starting a
  tool, sending to a channel, parking, releasing the lease. Output facts
  that nothing depends on never block the model stream.
- **Amended after the phase-1 review (docs/review/phase1-review.md):** progress
  records are now stored lines. eve's client counts every NDJSON record as a
  stream position (`client/open-stream.ts`), so a record that is not stored
  shifts its cursor and a reconnect skips committed lines. The owner buffers
  deltas, merges adjacent ones and stores them with `Store.append_progress`
  (fenced by fence and owner, not version; state is untouched) every 30 ms or
  before the next commit. A run's `model.requested` and `model.started` are
  committed at its first output, so stored deltas always refer to an open
  run; a run a crash left open is settled `abandoned` on recovery. See
  [plan amendment 1](../plan.md#amendment-1-progress-records-are-stored-lines).
- (Superseded) Progress records (token deltas) never enter the committer. They go to the
  delta bus with the line number they follow
  ([streaming-and-api.md](streaming-and-api.md)).

### 4.3 After a commit

In this order, as eve does (`fenced-actor.ts:640-688`):

1. Read the mailbox state returned by the commit and fire steering or
   cancel if needed.
2. Wake readers (`NOTIFY eve_lines` is part of the commit).
3. Dispatch the outbox rows of this commit.
4. Run channel handlers and authored hooks for the committed facts
   (`snapshot.react`). A failing hook is logged and does not fail the step.
5. Settle local waiters (`settleActiveWaiters`).

### 4.4 When a commit's outcome is unknown

If the connection drops while a commit is in flight, the worker does not
know whether it landed. It reads the row. `commit_id` equal to its own means
the commit landed; the same `version` as before means it did not, and the
worker sends it again; a different fence means the lease is lost. The
Workflow SDK does the same with a resend under the same fence count
(`bench/vercel-stack.md`, "In-band write resend") [V].

## 5. Wake-ups

| Channel | Sent by | Payload | Received by |
|---|---|---|---|
| `eve_wake` | accept, commit that hands over, timer and schedule fire, child result | session ID | every worker's listener: the owner reads its inbox; a non-owner with free capacity tries to claim a `runnable` session |
| `eve_lines` | every commit that wrote lines | session ID | stream readers on every node: read lines after their cursor |
| `eve_delta` | the delta bus, when it runs on Postgres | coalesced progress records | stream readers |

Rules, all from eve's Postgres pub/sub (`hosts/storage/postgres-pubsub.ts`)
[V]:

- A notification carries no state. It means "look at the row". Losing one
  costs latency, never correctness.
- The listener holds one dedicated connection. On error it reconnects with
  backoff from 250 ms to 10 s, and after a reconnect it wakes every local
  subscriber once, because notifications sent during the gap are gone.
- **Poll fallback.** A stream reader re-reads from its cursor every 1 s
  while it has had no notification. A driver learns of new input on its
  heartbeat. The sweeper finds unowned runnable sessions every 250 ms.

**The sweeper.** One loop per worker. Each tick, limited to the worker's
free capacity:

1. Claim `runnable` sessions with no owner, oldest first.
2. Claim sessions whose `wake_at` has passed.
3. Claim sessions whose lease expired or whose owner holds no liveness lock.
4. Claim due outbox rows and due schedules.

Claims are conditional updates, so two sweepers that pick the same session
do not both win. Ticks are jittered so workers spread out. The sweep query
took 0.2 ms here [V]. An HTTP endpoint `POST /eve/v1/wake` with a shared
secret does the same on demand; it is eve's wake endpoint
(`createWakeQueueHandler`, `hosts/runtime/node-strategies.ts:114-175`) [V] and is one of the seams for
an external scheduler.

## 6. Timers and alarms

A timer is `wake_at` on the session row. The kernel decides what a wake
means: it marks due continuations runnable (`kernel/wait.ts`,
`dueContinuations`) and re-decides.

| Timer | Set by | On wake |
|---|---|---|
| Sleep inside a durable tool | the durable tool driver (`hosts/fenced/durable-tools.ts`, `sleepWakeAtByIndex`) | the tool body resumes |
| Approval, question or sign-in expiry | the interaction's timeout | the interaction settles `expired`; the model is told |
| Idle session timeout, 30 days by default | `idleWakeAt` of the step lifecycle (`context/core-host.ts:160`) | `session.ended`, outcome `completed`; addresses released |
| Task wait timeout (`eve__task_wait`) | the kernel's `hold` and `park` effects | the wait returns |
| Retry of an interrupted or failed step | the drive's error path | the step runs again |
| Handover on shutdown | commit with `wake_at = now()` | another worker continues |

Precision: the worker that parks a session with `wake_at` less than 60 s
away also sets a local timer and wakes it itself, to the millisecond. The
sweeper is the durable path, with 250 ms resolution. A timer that fires
twice is harmless, because the second claim finds nothing due.

## 7. Several workers on several nodes

**Any worker can drive any session.** All state is in Postgres; a worker
holds only a cache for the sessions it is driving. There is no routing
table and no sticky requirement.

**How load spreads.**

- The node that receives a message drives it, if it has capacity. A load
  balancer that spreads requests therefore spreads turns.
- A parked session resumes on whichever node receives the answer.
- Sweepers claim only up to their free capacity, oldest first.
- Each worker writes `active` and `capacity` to `eve_workers` on its
  heartbeat, for metrics and for the readiness probe.

**Back-pressure.**

| Level | Limit | What happens at the limit |
|---|---|---|
| Worker | `max_active_sessions` (default 200) | accepts without claiming; the session waits `runnable` for any worker |
| Cluster | age of the oldest unowned `runnable` session | above 2 s the readiness probe fails on full workers and `/eve/v1/health` reports `saturated`; above 30 s, `POST /eve/v1/session` for a new session answers `503` with `retry-after`. A message to an existing session is always accepted: an inbox insert is cheap and dropping it would lose an answer. |
| Model provider | a semaphore per provider in each worker | the model call waits; the fork's retry handles `429` |
| Sandbox | a semaphore per host | the tool call waits |
| Postgres pool | 20 connections per worker, plus 3 dedicated (liveness, listener, lease keeper) | pool acquire waits up to 5 s, then the step fails and is retried. The pool blocks; it never raises on exhaustion. The prototype's Redis client did raise (`bench/README.md`, "Redis pool"), and `bench/checks/delta_bus.py` reproduced that with the default pool [V]. |

Cluster-wide rate limits and fair queues across tenants are not in the
core. They are a seam (plan, section 9.4).

**Stream readers** can connect to any node. Lines come from Postgres. Deltas
come from the bus. A reader on the driving node gets deltas in-process.

## 8. Graceful shutdown and deploys in the middle of a turn

On `SIGTERM`:

1. Stop claiming. Set `draining` in `eve_workers`. The readiness probe
   fails, so the load balancer stops sending new requests. Open requests
   finish.
2. For each driven session, let the current step finish, up to
   `drain_grace` (25 s by default, under Kubernetes's 30 s). At the step
   boundary, commit with the lease released, `runnable = true`,
   `wake_at = now()`, and notify. This is eve's handover
   (`shouldHandover`, `handoverWakeAt`, `onHandover`, `shutdownSignal`;
   `fenced-actor.ts:696-703`, `770-807`) [V]. Another worker, usually one
   on the new build, claims the session and runs the next step of the same
   turn.
3. A step still running when the grace ends is aborted. A model call is
   cancelled and nothing of it is committed, so the next owner makes the
   call again. A running tool gets its cancel signal; if it does not stop,
   its call is reported with outcome unknown.
4. Stream responses end with `{"$eve":"stream.lease-ended"}`. Clients
   reconnect from their cursor to another node. eve's client already does
   this for every read lease.
5. Release the liveness lock last. Then exit.

A deploy is this, node by node. A turn that is waiting on a model keeps
going on the old node until its step ends, then moves. No turn is restarted
from the beginning, and no session is pinned to an old build.

## 9. Versioning of in-flight state

### 9.1 Why this is simpler than replay

Temporal and the Workflow SDK store a history of what the code did and
rebuild state by running the code again against that history. So the code
must make the same decisions in the same order forever, or the history no
longer fits. That gives Temporal non-determinism errors, patch markers and
worker versioning, and gives eve's workflow host stranded sessions: "Only
the eve version that started a run can replay it"
(`docs/concepts/_parts/execution-model-and-durability/stranded-sessions.mdx`)
[V].

The fenced actor stores **state, not history**. The row holds the session
machine's checkpoint, and `decide_next` computes the next effect from that
checkpoint alone (`kernel/decide.ts`) [V]. New code reads the row and goes
on. It never re-runs old decisions. So:

- Kernel and harness code can change freely between releases, as long as it
  can read the checkpoint.
- There is no determinism rule for the engine, no replay test in CI, no
  pinning of sessions to builds, and no stranded session.
- The whole versioning problem becomes one data-format question: can build
  N read a checkpoint written by build M?

### 9.2 Rules

| Case | Rule |
|---|---|
| Checkpoint gains a field | Optional with a default. No version change. Old builds ignore unknown fields. |
| Checkpoint changes shape | Bump `schema_version`. Ship a pure upgrade function from the old version, tested against recorded checkpoints of every earlier version. eve keeps the same in `backcompat/checkpoints`. The upgrade runs when a session is claimed, and the next commit writes the new version. |
| Old and new workers run together (rolling deploy) | A worker never claims a row whose `schema_version` is above its `schema_max`. The sweep and the claim filter on it. So a session upgraded by a new worker is driven only by new workers. |
| Rollback after an upgrade | Sessions already written in the new format wait until a build that can read them runs. eve states the same limit: "An older release can't read a newer checkpoint" [V]. For a release that must be safe to roll back, a `write_schema` setting makes the new build keep writing the old format for one release. |
| Stream format | Fixed at v27 until phase 1 is done. Lines are never rewritten. |
| Database schema | Expand then contract ([storage.md](storage.md), section 5). |
| Agent definition changes: instructions, model, tools | The next model call uses the new definition, as eve's handoff does. A call waiting for approval whose tool is gone or has a different `version` settles with an error result that the model reads. State keys the new definition does not declare are dropped with a log line. |
| Durable tool bodies and paused code-mode programs | These are the only replay-like parts: a body is re-run with its recorded step results (`completedSteps` in `hosts/fenced/durable-tools.ts`). Step IDs must be stable. A call in flight across a change to its tool's `version` is cancelled and the model is told. |

### 9.3 What we still test

- Every release adds its checkpoints to a fixture set. CI loads every
  fixture with the current code, upgrades it, runs one step and checks the
  stream with the contract checker.
- A mixed-version test runs the previous release's worker beside the
  current one against one database and checks that neither corrupts the
  other's sessions.
