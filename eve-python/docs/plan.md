# Plan: eve-python

Written 2026-12-12. Version 3 (Temporal first).

- **Reference:** eve 1.11.0, `upstream-eve/` at `e73aa67`. Paths like
  `kernel/decide.ts` are relative to `upstream-eve/packages/eve/src/`; paths
  starting with `docs/` or `research/` are relative to `upstream-eve/`.
- **Model layer:** the owner's `ai-python` fork (`src/ai`, about 33k lines,
  56 commits ahead of and 6 behind upstream `main`). "The fork" below. While
  we build, eve-python depends on it as a local path or git dependency.
- **Engine:** Temporal, Python SDK `temporalio` 1.38.0 (wheel downloaded from
  PyPI and read for this plan).
- **Marks:** **[V]** read or run in source during this review. **[J]** my
  judgment. **[C]** a claim that needs a spike or a failing test before we
  rely on it. Temporal server limits come from Temporal's docs, not from
  source, and are marked [C].

## 1. Goal and fixed decisions

eve-python is a persistent, durable agent harness in Python: sessions, turns,
durability, approvals, steering, channels, the `agent/` directory and eve's
wire protocol.

1. Distribution `eve-python`, import name `eve_python`, console script
   `eve-python` (never `eve`, so eve's TypeScript CLI can sit beside it).
2. No Vercel anywhere. Third-party services only where a feature needs one.
3. **Temporal first, and lean on it fully.** Temporal owns durability:
   workflows, activities, signals and updates, timers, child workflows,
   continue-as-new, Schedules, cancellation, retries, heartbeats, its UI.
   We write only what Temporal does not give us.
4. **DBOS later**, as a second backend that leans on DBOS's own features in
   the same way. No low-level agnostic port now. One high-level seam, the
   session runtime API, keeps DBOS possible (section 3.9).
5. No `local` engine as a product. Development uses Temporal's dev server;
   tests use the time-skipping environment.
6. Models, providers, streaming, tool schemas, retries, MCP, compaction
   helper, budgets and the sandbox protocol come from the fork. Generic
   agent-loop work goes into the fork as PRs.
7. Code mode: the model writes a **Python** program, run in the sandbox.
8. Channels: Slack and Telegram first.
9. Wire protocol: stay on eve stream v27 until phase 1 is done.
10. Every important eve feature is ported. Phases order the work.

## 2. History of this plan

| Version | Decided | Why it changed |
|---|---|---|
| v1 | DBOS as the engine: one DBOS workflow per session, events on `DBOS.write_stream`, the fork's loop as the harness. | Review found: parked waits hold a thread unless `suspend=True`, which is "Transact Enterprise" (`dbos/_dbos.py:1985`) [V]; `write_stream` is a database write per token; `fork_workflow` is not eve's conversation fork [V]; the fork's loop keeps approvals in memory [V]. |
| v2 | State in our own CAS store (a port of eve's FencedActor), with DBOS, Temporal and a `local` engine as thin drivers behind a 4-method port. | **Owner's call:** too much heavy lifting of our own (store, fence and lease actor, alarm index, mailbox, pub/sub, stranded sweeps, a driver conformance battery) before any feature works. |
| v3 (this) | Temporal owns durability. We add an event log, a blob table and a delta bus, because Temporal has none of them. | |

Kept from v2, because they do not depend on the engine: the line between the
fork and eve-python (section 4), what "1:1" means (section 5), tests from
eve as the spec, the sync process, and the feature coverage table.

Dropped with v2: the `SessionStore` CAS port, the actor, leases and fences,
the alarm index, the stranded sweep, the `Driver` port, the driver
conformance battery, the simulation harness, the `local` and `dbos` drivers.

## 3. Architecture on Temporal

### 3.1 Shape

```text
HTTP + channels      /eve/v1 routes, NDJSON stream, channel adapters
SessionRuntime       send, respond, cancel, clear, compact, end, stream, snapshot   <- the seam
--------------------------- Temporal backend ---------------------------
Session workflow     one per session; runs the kernel; holds turn state and the mailbox
Activities           model_call, tool_call, append_lines, sandbox and channel work
Child workflows      subagents, tasks, durable tools
Schedules            authored and dynamic schedules
----------------------- what Temporal does not have ---------------------
Event store          lines (the session event log) + blobs (history chunks, files)
Delta bus            token deltas and fast aborts; lossy; never stored
```

| eve concept | Temporal [V: API exists in `temporalio` 1.38.0] |
|---|---|
| Session | one workflow, ID `eve-session-<id>` |
| Start a session with its first message | `execute_update_with_start_workflow` |
| Message, answer, cancel, clear, compact, end | workflow **updates**; the update result is eve's `Delivery` |
| Fire-and-forget input (webhook callbacks, child results) | signals |
| Model call | activity `model_call` |
| Tool call | activity `tool_call`, one per call |
| Parked wait (approval, question, sign-in) | `workflow.wait_condition(...)`, with a timeout when eve has one |
| Sleeps, approval expiry, 30-day idle timeout | workflow timers |
| Subagent | child workflow of the same session type; relayed questions travel as signals (`get_external_workflow_handle`) |
| Background task, durable tool | child workflow |
| Compaction handoff, long sessions | `workflow.continue_as_new` |
| Schedules | `client.create_schedule` |
| Cancel a turn, steer | cancel the running activity; heartbeats deliver it |
| Session list, status, operations | search attributes (`upsert_search_attributes`) and Temporal's UI |
| Deploy handoff | Worker Versioning: `VersioningBehavior.PINNED`, upgrade at `continue_as_new(initial_versioning_behavior=...)` |

### 3.2 The kernel runs inside the workflow [J]

eve's kernel is pure and synchronous by rule: "no `async`, I/O, vendor
imports, or context reads" (`research/pure-kernel-workphase-v20.md`,
guard rules 70-71) [V]. It is 1,044 lines [V]. That is exactly what
Temporal workflow code must be. So the session workflow is eve's
`driveKernel` loop: ask `decide_next`, then run the effect as an activity,
a timer, a child workflow or a wait.

Rules we must hold:

- Workflow code imports only `eve_python.kernel`, `eve_python.machine` (the
  session state machine) and `temporalio`. Both are pure. They pass through
  the sandbox with `pydantic` (`contrib/pydantic.py`,
  `SandboxRestrictions.passthrough_modules`) [V].
- No clock, random or UUID in the kernel. Time comes from `workflow.now()`,
  IDs from counters in workflow state or `workflow.uuid4()` [V].
- **Every kernel change is a workflow change.** Replaying an open session on
  changed kernel code fails as non-deterministic. Answer: Worker Versioning
  pins a session to its build; it moves at continue-as-new (3.7). CI replays
  recorded histories with `temporalio.worker.Replayer` [V] on every PR.

### 3.3 Where the event stream lives

Temporal has no durable stream. Its `contrib/workflow_streams` is marked
experimental, rides on signals and updates, and states about 100 ms per
round trip [V: its README]. Signals also add history events, which pushes a
session toward continue-as-new. Not used.

**Decision [J]:** an append-only table `lines(session_id, seq, batch_key,
line)` in Postgres (SQLite in development). eve's own Postgres host stores
lines in Postgres too [V: `hosts/fenced/session-lines.ts`].

- Activities write the facts they produce, as they happen. eve does the
  same: "a step publishes session events before it saves its checkpoint"
  (`docs/concepts/execution-model-and-durability.mdx`) [V].
- The workflow writes control facts (delivery, turn, interaction, session)
  through a local activity `append_lines`. Each batch has a `batch_key` from
  a counter in workflow state; a unique index makes a retried append a no-op.
- `seq` is assigned by the database inside the insert. `(session_id, seq)` is
  eve's line position, stable across reconnects [V: positions doc].
- Readers follow the table from a cursor. Postgres `LISTEN/NOTIFY` wakes
  them; development uses an in-process event.
- The workflow never reads the log to decide. Workflow state is the truth;
  the log is output. Only a retried `model_call` reads its own step's lines
  (3.6).

**Blobs.** Model messages do not travel through workflow history. A table
`blobs(sha256, bytes)` holds history chunks, attachments and large tool
results. The workflow holds chunk references. Activities take references
and load content. This keeps every payload small and makes writes
idempotent. Temporal's experimental `converter.ExternalStorage` [V] could
replace it later [C].

### 3.4 Token deltas

Deltas are progress records, and eve's contract says any may be missing
[V: `protocol/session-events/envelope.ts`]. They never enter workflow
history and never hit the lines table.

- `model_call` publishes deltas on the **delta bus**, keyed by session.
  HTTP stream readers subscribe and merge them between stored lines.
- Bus backends: in-process (development, single process), Postgres `NOTIFY`
  with 30 ms coalescing, Redis pub/sub as an option [J].
- A reader that misses deltas still gets `content.completed` from the log.

### 3.5 Steering and cancel

eve's rule: before assistant output begins, a steering message stops the
model call and applies in the same turn; a call that is already streaming a
tool's input finishes first; an executing tool finishes and keeps its result
[V: execution-model doc].

- The update handler puts the message in the mailbox (workflow state). If a
  `model_call` is running and the policy is `steer`, the workflow cancels
  that activity. `queue` waits for the turn to end.
- The activity, not the workflow, knows whether output started. It is
  started with `ActivityCancellationType.WAIT_CANCELLATION_COMPLETED` [V].
  On cancel it either stops and returns the partial message with
  `aborted=True`, or finishes normally. Whether a cancelled activity may
  return a normal result to the workflow is spike 0.5 [C]; the fallback is
  to store the partial message in `blobs` and read it by key.
- **Latency problem.** Cancellation reaches an activity only in the reply to
  a heartbeat, and the SDK throttles heartbeats: 30 s by default, 60 s at
  most, or 0.8 of the heartbeat timeout (`worker/_worker.py:129-130`) [V].
  Answer: `model_call` uses a 5 s heartbeat timeout, and the delta bus
  carries a fast `abort` message from the workflow's cancel path (a local
  activity publishes it). The bus is the fast path; Temporal's cancel is the
  durable one.
- Cancel of a turn is the same path with a different outcome. Tools are not
  cancelled by steering.

### 3.6 Recovery rules on activity semantics

| eve rule [V: execution-model doc] | Temporal mapping |
|---|---|
| Completed steps never re-run | activity results are in history; replay reuses them |
| An interrupted step runs again; its model call may run again | `model_call` has a retry policy; attempt 2+ reads the lines its earlier attempt wrote and continues the stream after them |
| A tool call whose start is in the stream does not run again | `tool_call` runs with `RetryPolicy(maximum_attempts=1)`. `ActivityTaskScheduled` is in history before the tool runs, which is intent before effect for free. A lost worker gives a heartbeat or start-to-close timeout; the kernel settles the call as interrupted and tells the model, which decides |
| Work the interrupted attempt left open ends `abandoned` | the retried `model_call` writes those facts from the recovered lines |
| More than 3 interrupted steps fails the turn with `STEP_INTERRUPTED`; the session stays open | `model_call` `maximum_attempts=4`; on `ActivityError` the kernel fails the turn and the workflow waits for the next message |
| Provider retries are separate | the fork retries inside the activity |
| Tools with irreversible effects need a stable key | every `tool_call` gets `session:turn:call`; Temporal's activity ID is the same value |

A zombie attempt (the worker stalled, Temporal already retried) is fenced by
the activity: it checks `activity.is_cancelled()` and its attempt number
before each write, and lines carry the attempt in `batch_key` [C].

### 3.7 History size, payload size, long sessions

Temporal limits [C, Temporal docs]: about 2 MB per payload, 50 MB or 51,200
events of history per run, and a warning long before that.

- Payloads stay small because content is in `blobs` (3.3).
- Events per step: about 3 per activity plus about 3 per workflow task. A
  step with one model call and two tools is about 20 events [J]. A run can
  hold roughly 2,000 steps before the hard limit.
- **Continue-as-new** at a turn boundary when nothing is waiting, in two
  cases: after compaction, which is eve's own compaction handoff with the
  same conditions [V: execution-model doc], and when
  `workflow.info().is_continue_as_new_suggested()` is true [V]. Input to the
  new run: turn state, mailbox, chunk references, the last 1,024 delivery
  keys, counters. Handlers are drained first
  (`workflow.all_handlers_finished()`) [V].
- A message that arrives during the move is not lost: Temporal rejects the
  completing task and the workflow sees the message first [C]. eve promises
  the same [V].
- **Deploys.** Sessions are `PINNED` to their build. At an idle
  continue-as-new the session moves to the current build. eve does the same:
  it "doesn't move live work between deployments" and moves an idle session
  on its next delivery [V]. An idle session is also moved by its next
  delivery: the update handler asks for continue-as-new before the turn.

### 3.8 Idle sessions, cold start, development

- A session waiting on `wait_condition` holds no worker thread or task once
  it leaves the worker's cache (`max_cached_workflows`, default 1,000) [V].
  The server keeps it as an open execution with a timer. Parked for days is
  normal Temporal use [C: cost on your persistence store or Temporal Cloud].
- Waking an evicted session replays its history since the last
  continue-as-new. Short histories keep this fast.
- `eve-python dev` starts Temporal's dev server through
  `WorkflowEnvironment.start_local()`, which downloads the binary if needed
  [V: `testing/_workflow.py:79`], or connects to `temporal server start-dev`.
  The worker and the HTTP server run in one process. Lines and blobs go to a
  SQLite file.
- Tests use `WorkflowEnvironment.start_time_skipping()` [V], so 30-day
  timeouts run in milliseconds.

### 3.9 The seam that keeps DBOS possible

One protocol, eve's own `EveRuntime` and `RuntimeSessionHandle`
(`hosts/runtime/types.ts`) [V]:

```python
class SessionRuntime(Protocol):
    def session(self, session_id: str) -> SessionHandle: ...
    async def run(self, message, **options) -> RunResult: ...
    async def close(self) -> None: ...

class SessionHandle(Protocol):
    async def send(self, message, **options) -> Delivery: ...
    async def respond(self, answers, **options) -> Delivery: ...
    async def cancel(self, **options) -> Delivery: ...
    async def clear(self) -> Delivery: ...
    async def compact(self) -> Delivery: ...
    async def end(self) -> Delivery: ...
    def stream(self, *, start_index=None, follow=True) -> AsyncIterator[SessionEvent]: ...
    async def snapshot(self) -> SessionSnapshot: ...
    def agent(self, child) -> ChildSessionReader: ...
```

HTTP routes, channels, the CLI, evals and `sessions.*` helpers call only
this. Three more things stay engine-free at no extra cost: the kernel
(pure), the protocol package, and the bodies of `model_call` and
`tool_call` (plain async functions; the Temporal backend wraps them as
activities). One import-linter rule: only `eve_python/backends/temporal/`
imports `temporalio`. A DBOS backend later implements `SessionRuntime` with
a DBOS workflow, `send`/`recv` and steps, and reuses those three pieces and
the event store. Nothing else is abstracted now.

### 3.10 What we still write ourselves

| Piece | Why Temporal cannot give it | Size |
|---|---|---|
| Event store: `lines`, `blobs` | no stream, small payloads | 2 tables, SQLite and Postgres |
| Delta bus | history is the wrong place for tokens | 3 small backends |
| Channel address table | "one active session per address" with aliases; a unique index does it | 1 table |
| Kernel, session machine, protocol, harness, agent loader | this is eve | the bulk of the work |

## 4. The line between the fork and eve-python

Naming trap: the fork calls one model call plus its tools a **turn**. eve
calls that a **step**, and calls the whole reply to one message a **turn**.
eve-python uses eve's words. [V: `MAX_TURNS`, eve docs]

eve makes one model call per step and runs tools through its own persisted
per-call state machine (`kernel/work-phase.ts`,
`execution/tool-port/call-executor.ts`) [V]. The fork's `Agent.loop` keeps
approvals and steering in memory inside one generator [V]. So the fork
gives one model call and one tool execution; eve-python owns the loop.

| Feature | Fork (`ai`) | eve-python | Fork PR first |
|---|---|---|---|
| Providers, model IDs, streaming, usage | all of it | `provider/model` string resolution, per-session credentials | none |
| One model call with retries, mid-stream retry, repair, strict schemas, middleware | all of it | calls it once per `model_call` activity | **F1** |
| Loop between model calls | not used | kernel `decide_next` in the workflow | none |
| Tool definition, schema, validation, one execution | `@ai.tool`, `resolve(part)()` [V] | work phases, approvals, versions, authorization | **F5** |
| Approvals, questions | `tool_approval` gives the default policy | interactions, parked batches, responder auth | none |
| Steering, queue | not used (`ai.Steering` is in-memory [V]) | mailbox, `turnPolicy`, abort rules | **F2** |
| Stable IDs across retries | ID factory | supplies deterministic IDs from workflow state | **F3** |
| Provider-run tools (web search) | provider tools [V] | `awaitsProviderToolResult` rule | **F4** |
| Compaction | `ai.agents.compact` [V] | threshold, kept tail, failure codes, facts, clear | **F10** |
| Budgets and cost | `ai.Budget`, cost [V] | session spend cap, usage facts, subagent roll-up | **F10** |
| Recovery policies (image rejected, output cap, continue on length) | model middleware | named default-harness layers, `define_harness` | **F9** |
| MCP client | all of it [V] | connections, hidden tokens, OAuth, approval | **F8** |
| OpenAPI to tools | new | connection auth around it | **F7** |
| Sandbox | protocol, `LocalSandbox` [V], Docker provider | lifecycle per session, workspace, skills, brokering, built-in tools | **F6** |
| Structured output | `output` type [V] | per-turn `outputSchema`, retry layer | none |
| External harnesses (Claude Code, Codex, fx, Pi) | `ai.external` [V] | exposed as subagent kinds | none |
| Telemetry | spans | eve attribute names, content policy, redaction | none |
| UI message stream | `ai.ui.ai_sdk` [V] | route that maps session events to it | none |
| Scripted model for tests | `ai.testing` [V] | scenario scripts | **F11** |

| ID | Fork PR | Needed by | Status |
|---|---|---|---|
| F0 | Merge upstream `main` (6 behind); decide what to take from `up/implement-harness` | all | to do |
| F1 | A step primitive: one model call with the loop's policy. Returns the message and resolved tool calls. Runs no tools. | 1.5 | to do |
| F2 | On cancel, keep the partial message and report `output_started` and `tool_input_started` | 1.9 | to do [C] |
| F3 | Injected ID factory for messages, parts and hooks | 1.5 | to do [C] |
| F4 | Surface a provider tool call whose result is still pending | 3.1 | to do [C] |
| F5 | Public per-call execution context: call ID, cancel signal, preliminary output | 1.6 | to do |
| F6 | Docker sandbox for `ai.sandbox.Sandbox`, with `spawn` | 3.2 | to do |
| F7 | OpenAPI document to tools | 3.5 | to do |
| F8 | MCP elicitation through hooks | 3.5 | to do |
| F9 | Recovery middlewares | 3.9 | to do |
| F10 | Public context-window and price lookup (`_modelsdev.py` is private) | 1.11 | to do |
| F11 | Scripted model with eve's `createScriptedModel` behaviour | 1.5 | to do |

## 5. What "1:1 with eve" means

| Kept exactly | Source of truth |
|---|---|
| `agent/` layout and path naming: `instructions.md`, `agent.py`, `tools/`, `skills/`, `channels/`, `connections/`, `hooks/`, `subagents/`, `schedules/`, `sandbox/`, `memory`, `instrumentation/`, `extensions/`, `lib/`; `agents/<name>/agent/` workspaces | `docs/reference/agent-files.md`, `docs/concepts/project-structure.mdx` |
| Markdown formats: `SKILL.md`, schedule frontmatter, instructions roles | `docs/skills.mdx`, `docs/schedules.mdx` |
| HTTP routes under `/eve/v1`, headers `x-eve-session-id`, `x-eve-stream-version: 27`, status and error codes | `protocol/routes.ts`, `protocol/session-http.ts` |
| NDJSON stream: event lines `{at, facts}`, progress records, transport records, positions `(line, index)` | `protocol/session-events/*` |
| The 32 event types and their payloads | `protocol/session-events/catalog.ts`, `families/` |
| Agent-info version 5 | `client/agent-info-schema.ts` |
| Kernel rules: `decide_next`, the work-phase reducer ("settled is final"), wait and admission rules, 3 interruptions then `STEP_INTERRUPTED`, 1,024 delivery keys, `steer` default, dispatch order write → channel → hooks → intents | `kernel/*`, `channel/delivery-idempotency.ts`, eve docs |
| Model-facing names and schemas of built-in tools (`bash`, `read_file`, `write_file`, `edit_file`, `web_fetch`, `web_search`, `agent`, `eve__skill`, `eve__task_wait`, …) | `docs/concepts/built-in-tools.md` |

| Ported by behaviour | Python shape |
|---|---|
| Authoring API | `define_tool` becomes a decorator on a typed async function; Zod becomes Pydantic and type hints |
| Durability host | Temporal, as in section 3 |
| Workflow tools | Temporal workflows; the tool body is workflow code and must be deterministic |
| Code mode | the model writes Python, not JavaScript; our own prompt and our own evals for it |
| Compile and bundle steps | none; `importlib` discovery with eve's naming and shadowing rules |
| HTTP server | ASGI app (Starlette, uvicorn) [J] |
| Channel adapters, evals, CLI | Python clients per platform; pytest plugin; `eve-python init, dev, start, info, eval` |

Not kept [J]: resuming a TypeScript session's checkpoint in Python, eve's
pre-v27 back-compat, framework adapters (`eve/next`, `eve/nuxt`), eve's
engine-free embedding (`sqlite()`, browser, Durable Objects). eve's TS
client, hooks (`useEveAgent`) and TUI (`eve remote connect --url`) [V] are
used as they are, pointed at our `baseUrl`.

## 6. Performance and robustness

| Area | Rule | Target | Test |
|---|---|---|---|
| Token streaming | deltas go to the bus only | 0 history events and 0 table writes per delta; added latency p50 under 10 ms in one process, under 60 ms across processes | counting store and a history-length assert on a 2,000-delta step |
| Step overhead | one workflow task plus one activity per model call; one activity per tool | first-token overhead over a raw provider call under 150 ms p50 on a local dev server [C] | bench with the scripted model |
| Checkpoint cost | history holds references; content is in `blobs` | history bytes per step flat over a 200-step session; under 25 events per step | assert on `workflow.info().get_current_history_size()` |
| Tool side effects | `tool_call` never auto-retries; stable call key | 0 second runs of a started tool across 200 worker kills | kill tests |
| Recovery | rules of 3.6 | `kill -9` of the worker at 4 points (mid-delta, mid-tool, parked, mid-append) gives a stream the checker accepts | process-kill tests on the dev server |
| Steering | bus fast path, Temporal cancel behind it | message to abort under 300 ms; under 6 s with the bus down | timed test with a slow scripted model |
| Many sessions | parked sessions are open workflows with timers | 10,000 parked sessions with flat worker memory; 200 streaming at once with p99 delta latency under 100 ms | load test |
| Replay cost | continue-as-new bounds history | waking an evicted 300-step session under 500 ms | bench with `max_cached_workflows=0` |
| Determinism | kernel is pure | recorded histories of every scenario replay clean on every PR | `Replayer` in CI |
| Cold start | lazy imports | `import eve_python` under 300 ms; `dev` healthy under 4 s including the dev server | import-time gate |
| Duplicate delivery | delivery keys in workflow state | a retried key never starts a turn or steers | port of `delivery-idempotency.integration.test.ts` |

## 7. Tests as the spec, and following upstream

| eve asset | Size [V] | Becomes |
|---|---|---|
| Kernel tests, incl. `kernel-proofs.test.ts`, `trajectory.test.ts` | 11 files | pytest, ported one to one; Hypothesis for the reducers |
| Stream contract checker (`protocol/session-events/checker.ts`) | 449 lines | Python port, run by an autouse fixture on every stream a test produces, as eve does |
| Golden request layouts (`harness/__golden__/request-layout`) | 9 files | same JSON, compared after a provider-neutral normalisation |
| Strategy conformance battery, simulation tests | 1,568 lines, 6 files | not ported: they test eve's actor. Their scenario names become kill-test and replay-test cases |
| Integration tests | 1,398 files | ported per feature, listed in each PR |
| `e2e/fixtures` agent directories | about 30 | translated to Python `agent/` directories |
| Channel conformance kit | 1 | channel conformance kit |

Two black-box gates use eve's own code [J]. **Client gate:** eve's TS client
drives our server in CI. **Differential gate:** one scripted scenario runs
on eve's `createCoreSession` and on eve-python; the normalised NDJSON
streams must be equal.

**Sync.** `upstream.toml` maps each Python module to the upstream paths it
ports and the commit it matches. We follow eve releases, not commits (475
to 668 commits a month [V]). `scripts/upstream_diff.py` lists changed files
per module and flags the stream version, checkpoint version, routes and
event catalog. Until phase 1 is done the stream stays at v27 and a protocol
change upstream is recorded, not ported. Event models are generated from
the catalog [C]. One sync PR per release.

## 8. Feature coverage

Owner: **E** = eve-python, **F** = fork, **TS** = eve's TypeScript package
used unchanged.

| eve feature (docs) | Phase | Owner | Vercel piece → replacement, notes |
|---|---|---|---|
| `agent/` layout, discovery, `info` | 1 | E | Rolldown, Nitro → `importlib`, ASGI |
| Agent config: model, reasoning, limits, caching, retention | 1, 3 | E + F | AI Gateway → fork providers; `workflow.*` keys become Temporal settings |
| Instructions: md, module, directory, roles, dynamic | 1, 3 | E | none |
| Sessions, turns, steps, recovery | 1 | E | Workflow SDK → Temporal |
| Session API, NDJSON stream, positions, reconnect | 1 | E | Workflow streams → `lines` table |
| Session views and selectors | 1 | E | none |
| Human in the loop: approvals, questions, responders | 1 | E | hooks → updates and `wait_condition` |
| Steering, queue, delivery keys | 1 | E | none |
| State: `define_state` | 1 | E | lives in workflow state; large values in `blobs` |
| Hooks, custom data events | 1 | E | run in an activity after the line is written |
| Session context: `ctx.session`, `ctx.get_sandbox()` | 1, 3 | E | none |
| Default harness, compaction, clear | 1, 3 | E + F | compaction handoff → continue-as-new |
| `define_harness` layers | 3 | E + F | none |
| Tools: define, approval, model output | 1 | E + F | none |
| Workflow tools, durable waits | 2 | E | `"use workflow"` → Temporal child workflow |
| Tasks: background calls, `eve__task_wait` | 2 | E | child workflows |
| Built-in tools | 3 | E on F | `just-bash` → host sandbox in a temp directory |
| Sandbox: host, Docker, custom | 3 | F + E | Vercel Sandbox → Docker; optional gVisor runtime |
| Skills, deferred and dynamic skills | 3 | E | none |
| Connections: MCP, OpenAPI, auth modes | 3 | E + F | Vercel Connect → OAuth 2.0 with `authlib`, encrypted tokens in Postgres |
| Dynamic capabilities: `define_dynamic` | 3 | E | resolved in an activity before the model call |
| Subagents, `agent` tool, messaging | 3 | E | child workflows |
| Remote agents | 3 | E | OIDC → signed service tokens |
| Memory: slots, file and custom providers | 3 | E | Vercel Blob → local disk or S3-compatible |
| Schedules, dynamic schedules | 3 | E | Vercel Schedules → Temporal Schedules |
| Decide: model routing, typed questions | 3 | E + F | Gateway model list → configured providers |
| Auth walk, verifiers, network policy | 3 | E | `vercelOidc()` → JWT, API key, HMAC verifiers |
| Security model, credential brokering | 3 | E | none |
| Attachments, uploads, media in tool results | 3 | E | Blob → `blobs` or S3-compatible |
| Observability: instrumentation, OTel | 3 | E + F | Agent Runs → OpenTelemetry (`temporalio.contrib.opentelemetry` [V]) and Temporal's UI |
| Retention, encryption, residency | 3 | E | Temporal retention and a payload codec for encryption |
| Deployment and operations | 2 | E | Vercel deploy → Docker Compose: app, worker, Postgres, Temporal |
| Multi-deployment handoff | 2 | E | Workflow routing → Worker Versioning |
| Channel contract, eve HTTP channel, custom channels | 1, 4 | E | none |
| Slack, Telegram (first); Discord, Teams | 4 | E | chat SDK → Python platform clients |
| Twilio SMS and WhatsApp; WhatsApp direct | 4 | E | Twilio; Meta Cloud API |
| iMessage: Photon, Linq | 4 | E | third-party services |
| GitHub, Linear; A2A, MCP server channel; Recall meetings | 4 | E | their APIs |
| Chat SDK channel | 4 | E | no Python chat SDK; we port the behaviour |
| Patterns (`patterns/*`) | 4 | E | each becomes an example with a test |
| Client SDK, frontends, dev TUI | 1 | TS | used unchanged against our `baseUrl` |
| CLI | 1, 5 | E | `eve link`, `eve deploy` have no equivalent |
| Evals | 5 | E | none |
| Code mode | 5 | E | JavaScript program → Python program in the sandbox |
| Extensions, portable bundles | 5 | E | npm packages → Python packages; a wheel or OCI image |
| Self-modification, custom skills, self-improvement | 5 | E | "on Vercel" evidence store → Postgres |
| `eve-code`, git, computer use, browser, desktop, video, Slack canvas | 5 | E | Connect-brokered `gh` → our broker; Gateway video → fork providers |
| ACP, UCP | 5 | E | none |
| DBOS backend | 6 | E | later; behind `SessionRuntime` |
| Engine-free embedding (`sqlite()`, browser), upgrade guides, back-compat | n/a | n/a | not ported |
| Vercel Board channel, `eve/vercel`, Agent Runs view | n/a | n/a | Vercel products |

## 9. Roadmap

One row is one PR-sized change with its tests.

<!-- progress -->
| # | Item | Depends on | Status |
|---|---|---|---|
| **0** | **Foundations** | | |
| 0.1 | Package skeleton, CI (ruff, mypy, pytest, import-linter); remove `vercel-workflow`, `vercel-ai-sdk`, `dbos`; fork as a path dependency | none | to do |
| 0.2 | `upstream.toml` and `scripts/upstream_diff.py` | none | to do |
| 0.3 | Event models generated from eve's catalog; envelope, positions, transport records | none | to do |
| 0.4 | Stream contract checker and its autouse fixture | 0.3 | to do |
| 0.5 | Spike: a session workflow for one turn with an approval. Proves update-with-start, a cancelled `model_call` returning its partial message, continue-as-new with a message in flight, worker `kill -9`, and a pure function running in the sandbox | none | to do |
| 0.6 | Fork PRs F0-F3, F5, F11 | none | to do |
| **1** | **Core session on Temporal** | | |
| 1.1 | Kernel: `decide`, `continuation`, `wait`, `admission`, `after_model`, `relay`, `projection`, `principal`, with eve's tests; sandbox-clean | 0.1 | to do |
| 1.2 | Session machine: batches, work phases, transitions, receipts | 1.1 | to do |
| 1.3 | Event store: `lines` and `blobs`, SQLite and Postgres, cursor reads, tail wake | 0.3 | to do |
| 1.4 | Session projection: fold, views, selectors | 0.3 | to do |
| 1.5 | `model_call` activity: one model call through the fork, facts to lines, deltas to the in-process bus, heartbeats | 1.3, F1, F3, F11 | to do |
| 1.6 | `tool_call` activity: inline tools, no auto-retry, tool errors, `to_model_output` | 1.3, F5 | to do |
| 1.7 | Session workflow: kernel loop, mailbox, updates and signals, delivery keys, `append_lines`, idle timeout timer | 1.2, 1.5, 1.6, 0.5 | to do |
| 1.8 | Interactions: approvals, questions, responders, remembered approvals, stale answers | 1.7 | to do |
| 1.9 | Steering, queue and cancel: activity cancellation, partial message, abort rules | 1.7, F2 | to do |
| 1.10 | Recovery: retried `model_call` continues the stream, abandoned work, interrupted tools, turn failure codes | 1.7 | to do |
| 1.11 | Compaction and clear (basic path), then continue-as-new at idle boundaries | 1.7, F10 | to do |
| 1.12 | Agent loader: `instructions.md`, `agent.py`, `tools/`, naming rules, `define_state`, hooks | 1.6 | to do |
| 1.13 | `SessionRuntime` protocol and its Temporal implementation | 1.7 | to do |
| 1.14 | HTTP: `/eve/v1` routes, NDJSON stream with cursor, heartbeat, health, info v5, `local_dev` auth | 1.13, 1.4 | to do |
| 1.15 | CLI: `dev` (starts the dev server and a worker), `start`, `worker`, `info`; `examples/weather` | 1.14, 1.12 | to do |
| 1.16 | Client gate and differential gate | 1.14 | to do |
| 1.17 | Kill tests, replay tests in CI, benchmarks from section 6 | 1.14 | to do |
| **2** | **Durable work and operations** | | |
| 2.1 | Durable tools as child workflows; `ctx.step`, `ctx.sleep`, `ctx.wait` helpers | 1.8 | to do |
| 2.2 | Tasks: background calls, `eve__task_wait`, hold and cancel rules | 2.1 | to do |
| 2.3 | Delta bus across processes: Postgres `NOTIFY`, optional Redis; fast abort | 1.9 | to do |
| 2.4 | Worker Versioning: pinned sessions, upgrade at continue-as-new, version handoff rules | 1.11 | to do |
| 2.5 | Search attributes, session listing, retention, payload encryption codec | 1.13 | to do |
| 2.6 | Docker Compose (app, worker, Postgres, Temporal); multi-worker kill and load tests; operations guide | 2.3 | to do |
| **3** | **Harness completeness** | | |
| 3.1 | Provider-run tools, web search and fetch tools | 1.6, F4 | to do |
| 3.2 | Sandbox lifecycle, workspace seeding, host and Docker providers, custom providers | 1.12, F6 | to do |
| 3.3 | Built-in tools: `bash`, `read_file`, `write_file`, `edit_file`, `glob`, `grep`, `sleep` | 3.2 | to do |
| 3.4 | Skills: markdown, modules, supporting files, deferred, `eve__skill` | 3.2 | to do |
| 3.5 | Connections: MCP and OpenAPI, static and per-caller auth, approval | 1.8, F7, F8 | to do |
| 3.6 | OAuth sign-in: `awaiting_sign_in` phase, callback route, encrypted token store | 3.5 | to do |
| 3.7 | Dynamic capabilities: `define_dynamic` | 1.12 | to do |
| 3.8 | Subagents as child workflows: declared, `agent` tool, relayed interactions, usage roll-up, descendant streams | 2.2 | to do |
| 3.9 | `define_harness` layers and the default layers | 1.5, F9 | to do |
| 3.10 | Compaction in full: kept tail, fallbacks, failure codes, custom strategies | 1.11 | to do |
| 3.11 | Memory: slots, scope, file provider, custom providers | 1.12 | to do |
| 3.12 | Schedules and dynamic schedules on Temporal Schedules | 1.13 | to do |
| 3.13 | Auth walk, verifiers, principals, multiplayer identity, network policy | 1.14 | to do |
| 3.14 | Credential brokering for sandbox processes | 3.2, 3.6 | to do |
| 3.15 | Attachments and uploads; media in tool results | 1.3 | to do |
| 3.16 | Structured output per turn; `decide` | 1.5 | to do |
| 3.17 | Observability: instrumentation files, OTel spans, content policy, redaction | 1.7 | to do |
| 3.18 | Limits: spend cap, step and turn limits, run-data retention | 2.5 | to do |
| 3.19 | Remote agents | 3.8, 3.13 | to do |
| **4** | **Channels** | | |
| 4.1 | Channel contract: adapter, address table, continuation tokens, audience, interaction prompts, `wait_until` | 1.14 | to do |
| 4.2 | `ctx.to()`, cross-channel hand-off, seeded history (conversation forks) | 4.1 | to do |
| 4.3 | Channel conformance kit; custom channels | 4.1 | to do |
| 4.4 | Slack | 4.3 | to do |
| 4.5 | Telegram | 4.3 | to do |
| 4.6-4.7 | Discord; Teams | 4.3 | to do |
| 4.8-4.9 | Twilio SMS and WhatsApp; WhatsApp on Meta's Cloud API | 4.3 | to do |
| 4.10-4.11 | iMessage on Photon; iMessage on Linq | 4.3 | to do |
| 4.12-4.15 | GitHub; Linear; A2A; MCP server channel | 4.3 | to do |
| 4.16-4.17 | Recall meetings; UI message stream route | 4.3 | to do |
| **5** | **Tooling and extras** | | |
| 5.1 | Evals: cases, assertions, judge, targets, reporters, tool stubs, CI | 1.14 | to do |
| 5.2 | CLI: `init`, `add`, `eval` | 5.1 | to do |
| 5.3 | Extensions as Python packages; portable bundles | 3.7 | to do |
| 5.4 | Code mode in Python: program runner in the sandbox, tool calls journaled so a paused program resumes by replay, new prompt and evals | 3.3, 2.1 | to do |
| 5.5 | Self-modification; custom skills; self-improvement | 3.4, 5.1 | to do |
| 5.6 | Coding, git, computer-use, browser, desktop, video extensions | 5.3, 3.14 | to do |
| 5.7 | ACP; UCP | 4.1 | to do |
| **6** | **DBOS backend (later)** | | |
| 6.1 | `SessionRuntime` on DBOS: session workflow, `send`/`recv`, steps, queues, schedules; the runtime test suite runs on both backends | phase 3 | to do |
<!-- /progress -->

### How much smaller than v2

| | v2 | v3 |
|---|---|---|
| Items in phases 1 and 2 | 30 | 23 |
| Infrastructure we write | CAS store port and 3 adapters, record and chunk layer, alarm index, actor with fence and lease, local driver, driver port, job table and sweeps, conformance battery, simulation harness, DBOS driver, Temporal driver, native-workflow kinds, delta relay | event store (2 tables), delta bus, session workflow, 3 activities |
| Later phases | schedules on our own tick; subagents as child sessions in our store; deploy handoff by hand | Temporal Schedules; child workflows; Worker Versioning |

My estimate is about 40% less code in phases 1 and 2 [J]. The kernel,
session machine, protocol, loader and HTTP items are unchanged; what went
away is the eleven infrastructure items, replaced by four. The price is in
section 10.

### Definition of done

| Phase | Done when |
|---|---|
| 0 | CI is green. `uv tree` shows no Vercel package. The checker rejects a hand-broken stream. Spike 0.5 passes on all five points, or this plan is changed. F0-F3, F5, F11 are merged in the fork. |
| 1 | `examples/weather` runs with `eve-python dev`. eve's TS client and web chat work unchanged: streaming, tool calls, approvals, questions, steering, cancel, reconnect. Worker `kill -9` at the 4 points resumes correctly. The differential gate is green. Recorded histories replay clean. Single-process targets of section 6 are met. Only `backends/temporal/` imports `temporalio`. |
| 2 | Two workers and a separate HTTP process on Postgres: deltas and steering meet their cross-process targets; killing either worker loses nothing. A new build takes over idle sessions and leaves a running turn alone. 10,000 parked sessions and 200 streaming sessions meet their targets. |
| 3 | Every phase 3 row of section 8 has an example agent and tests. eve's translated `e2e/fixtures` for tools, HITL, sandbox, skills, subagents, memory, schedules, compaction and tasks pass. A session runs with Anthropic, OpenAI and Ollama. |
| 4 | Each channel passes the conformance kit and a recorded-webhook replay test. Slack and Telegram are checked by hand against the live services. |
| 5 | `eve-python eval` runs eve's translated eval fixtures. Code mode passes its own eval set. Each extension has a mounted example. |
| 6 | The runtime test suite passes on DBOS without changes outside `backends/dbos/`. |

## 10. What Temporal costs us, and other risks

| Risk or cost | Why it is real | Answer |
|---|---|---|
| Temporal is always required | no engine-free mode; eve's `sqlite()` embedding is not ported | `dev` starts the dev server for you; Compose file for production |
| We still run Postgres | Temporal has no stream and small payloads | two tables and a bus; no locking logic of our own |
| Kernel changes break open sessions | the kernel is workflow code | Worker Versioning, continue-as-new at idle, `Replayer` in CI. A session stuck mid-turn on an old build needs that build's worker until the turn ends |
| Steering is slower without the bus | heartbeat throttle is 30 s by default [V] | 5 s heartbeat timeout plus the bus fast path |
| Eager tool execution | eve can start a tool while the model still streams (`docs/_parts/agent-config/workflow-and-retention.md`) [V]; a separate `tool_call` activity cannot start mid-`model_call` | opt-in mode runs eager tools inside `model_call` and uses the lines log for the "do not run again" rule; default is off [J] |
| `modelCallsPerStep` batching | one activity per model call is the natural unit | same opt-in: several cycles in one activity, with eve's stated trade-off |
| Per-step latency | each hop is a server round trip | measured in 0.5; local activities for `append_lines` |
| Workflow tool bodies must be deterministic | they are Temporal workflow code | documented; helpers `ctx.step/sleep/wait`; sandbox errors are clear |
| Zombie activity attempts write lines | Temporal retries after a heartbeat timeout while the old attempt may still run | attempt number in `batch_key`, cancel check before writes [C] |
| Server limits | payload, history and pending-signal limits [C] | references not content; continue-as-new; updates for input |
| Upstream moves under us | 475 to 668 commits a month [V] | follow releases; stream v27 until phase 1 is done |
| Size | `packages/eve/src` is about 330k lines; channels 34k [V] | channels are one PR each and can run in parallel |
| Fork drift | 56 ahead of upstream [V] | F0 first; small PRs |
| DBOS later is not free | a parked DBOS wait holds a thread without the enterprise `suspend` [V]; no continue-as-new [V] | the seam is high enough that DBOS can use a different shape, for example a new workflow per activation |

## 11. Open questions for the owner

1. **Temporal for development.** Is it acceptable that `eve-python dev`
   downloads and starts the Temporal dev server binary on first run? The
   alternative is to require the `temporal` CLI to be installed.
2. **Delta bus in production.** Postgres `NOTIFY` only, or Redis as well
   from the start? I recommend Postgres only until a load test says no.
3. **Eager tool execution.** Keep it as an opt-in with weaker recovery
   (section 10), or leave it out until someone needs it?
