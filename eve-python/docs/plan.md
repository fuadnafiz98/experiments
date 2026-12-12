# Plan: eve-python

Written 2026-12-12. Replaces the plan of the same date.

- **Reference:** eve 1.11.0, `upstream-eve/` at `e73aa67`. Paths like
  `kernel/decide.ts` are relative to `upstream-eve/packages/eve/src/`; paths
  starting with `docs/` or `research/` are relative to `upstream-eve/`.
- **Model layer:** the owner's `ai-python` fork (`src/ai`, about 33k lines,
  56 commits ahead of and 6 behind upstream `main`). "The fork" below.
- **Marks:** **[V]** read or run in source during this review. **[J]** my
  judgment. **[C]** a claim that needs a failing test or a spike before we
  rely on it.

## 1. Goal and fixed decisions

eve-python is a persistent, durable agent harness in Python: sessions, turns,
durability, approvals, steering, channels, the `agent/` directory and eve's
wire protocol. These are fixed:

1. Distribution name `eve-python`. Import name **`eve_python`** [J]: it
   matches the distribution and collides with nothing (`eve` on PyPI is the
   Eve REST framework). Console script **`eve-python`**, never `eve`, so eve's
   own TypeScript CLI can sit on the same machine.
2. No Vercel anywhere. Third-party services only where a feature needs one.
3. Durability is engine-agnostic. DBOS and Temporal are both supported.
   Nothing in the core imports either.
4. Models, providers, streaming, tool schemas, retries, MCP, compaction
   helper, budgets and the sandbox protocol come from the fork. Generic
   agent-loop work goes into the fork as PRs.
5. Every important eve feature is ported. Phases order the work; they do not
   cut scope.

## 2. Review of the previous plan

| # | Finding | Kind | What changed |
|---|---|---|---|
| 1 | It made DBOS the design, with "a small protocol" as an afterthought (`step`, `recv`, `sleep`, `write event`, `start`). That protocol copies DBOS's shape. Temporal cannot fit it without leaking: workflow code replays in a deterministic sandbox, input arrives as signals, and payloads and history are size-limited. | wrong for decision 3 | Section 3: the session's state lives in eve-python's own store. An engine only drives it, through a 4-method port. |
| 2 | "One DBOS workflow per session, parked in `recv`." In DBOS 3.7.0 a parked wait holds a thread unless `suspend=True`, which the docstring marks "Transact Enterprise" (`dbos/_dbos.py:1985`) [V]. A session can idle for 30 days (`docs/concepts/sessions-runs-and-streaming.md`) [V]. Step rows also grow for the life of the workflow; DBOS has no continue-as-new [V: no such API in `dir(DBOS)`]. | risky | No workflow stays open while a session is parked. A workflow lives for one activation (section 3.3). |
| 3 | Session events on `DBOS.write_stream`. Each write is a database write, so token deltas would hit storage per token. The stream is keyed by workflow ID, so it cannot survive a handoff to a new workflow. Temporal has no native stream: its `contrib/workflow_streams` is experimental, built on signals and updates, about 100 ms per round trip [V: its README]. | risky | eve-python owns the event log for every engine. Deltas never touch storage (section 6). |
| 4 | "Default harness … your ai-python fork (24 of 27 done)". The count is right [V: porting plan]. The conclusion is not. eve makes one model call per step and runs tools itself through a persisted per-call state machine (`kernel/work-phase.ts`, `execution/tool-port/call-executor.ts`) [V]. The fork's `Agent.loop` keeps approvals and steering in memory inside one generator [V: `agents/agent.py`, `durable.py`]. | wrong | Section 4: the fork gives one model call and one tool call; eve-python owns the loop between them. Fork PRs F1-F5 come first. |
| 5 | "fork a conversation → `fork_workflow`". `fork_workflow(workflow_id, start_step)` re-runs a workflow from a step [V]. eve's fork starts a new session seeded with `history` through `ctx.to(...).send(...)` (`docs/patterns/fork-conversations-into-new-threads.md`) [V]. | false | Fork is a channel send with seeded history (item 4.2). |
| 6 | It treats eve as Workflow-only. At the pin eve also ships engine-free session strategies: `createRuntime({ sessions: sqlite() \| postgres() \| supabase() \| upstash() \| memory() \| indexedDb() \| vercel() })` (`hosts/runtime/types.ts`, `node-strategies.ts`), a Postgres CAS store (`hosts/storage/postgres-storage.ts`), LISTEN/NOTIFY pub/sub, and a conformance battery (`hosts/runtime/strategy-conformance.integration.test.ts`, 1,568 lines) [V]. | missing | That code is our base design and our spec, not a side note. |
| 7 | No performance targets, no recovery rules, no idempotency story. | missing | Section 6. |
| 8 | "eve's tests are the spec: `harness/__golden__` …". There is one golden directory with 9 files [V]. The real spec is 11 kernel test files, the stream contract checker, 6 simulation (`*.dst.test.ts`) files and 1,398 integration test files [V: `find`]. | thin | Section 7. |
| 9 | No sync process for an upstream that moves 475 to 668 commits a month [V: `git log`]. `hosts/fenced/` was first committed on 2026-12-09, three days before the pin [V]. | missing | Section 7.3. |
| 10 | Channels were one line per group. eve's channels sit on the chat SDK (`@chat-adapter/*`), which has no Python port; `channels/` is 34k lines [V]. | under-sized | Phase 4 has a channel contract and conformance kit first, then one PR per adapter. |
| 11 | "The TUI comes last." eve's TUI connects to any deployment by URL (`eve remote connect --url`, `docs/guides/deployment/index.md`) [V]. | missed shortcut | Use eve's TUI against our server; no Python TUI in this plan. |
| 12 | "Code mode: the model writes Python." eve's model-facing contract is one JavaScript program (`docs/tools/code-mode.mdx`) [V]. Changing the language changes prompts and evals. | open | Open question 2. |
| 13 | The repo still depends on `vercel-workflow` and `vercel-ai-sdk` (`pyproject.toml`) [V]. The fork ships an `ai_gateway` provider [V]. | breaks decision 2 | Item 0.1 removes the first two. eve-python never selects the gateway provider. |

Kept from the previous plan: the Vercel replacement table (folded into
section 8), wire compatibility as a goal, and the DBOS spike as evidence
that DBOS recovers a parked turn after `kill -9` [V: `spike/dbos_turn.py`].

## 3. Architecture and the durability port

### 3.1 The decision

**eve-python owns the session's state. An engine only makes it run.** [J]

This is eve's own design: "the kernel decides; the host acts"
(`research/pure-kernel-workphase-v20.md`). eve's engine-free host and its
Workflow-world host share one actor core (`hosts/world/world-actor.ts`
imports `hosts/fenced/actor-shared.ts`) [V].

Why not let the engine own state (the previous plan):

- Both engines need the history outside them anyway. Temporal limits payload
  and history size (server defaults, from Temporal's docs, not checked
  here). DBOS stores every step's output, so a history passed through steps
  costs O(n²) storage [J].
- eve's recovery rules are defined against eve's own checkpoint and stream:
  "a tool call whose start is in the recovered stream doesn't run again"
  (`docs/concepts/execution-model-and-durability.mdx`) [V]. They need our
  log.
- Steering must stop a model call that is already running. No engine
  primitive does that the same way. A mailbox in our store plus a wake
  message does, for all engines.
- Two engines that only drive cannot disagree about semantics. A duplicate
  or late run loses a compare-and-swap and does nothing.

### 3.2 Layers

```text
HTTP + channels   /eve/v1 routes, NDJSON stream, channel adapters
Runtime           deliver, respond, cancel, clear, compact, end, stream, wake
Actor             one slice: claim fence -> run steps -> one CAS commit -> observers
Kernel            pure, sync: decide_next, work-phase reducer, wait, admission
Step executor     one model call (fork) + eve-python's call executor
------------------------------ ports ------------------------------
SessionStore      5-method CAS key-value store        (state, history, lines, alarms)
Driver            4 methods                           (liveness only)
PubSub            publish(session_id), subscribe      (wake across workers)
Host ports        eve's seven (telemetry, attachments, model credentials, ...)
```

**SessionStore** is eve's `SessionStorage`, unchanged in meaning
(`hosts/fenced/storage.ts`) [V]:

| Method | Semantics |
|---|---|
| `get(key)` | value and version, or nothing |
| `cas(key, expected_version, value)` | write only if the version matches; `None` creates only if absent |
| `delete(key)` | remove one key |
| `delete_prefix(prefix)` | remove a key range (optional in eve) |
| `list(prefix)` | keys in byte order |

Four key spaces, as in eve's `storage-v1.schema.json` [V]: `session:<id>`
(the record: checkpoint, mailbox, last 1,024 delivery keys, fence, lease,
wake time), `chunk:<sha256>` (immutable history chunks), `lines:<id>/c/<seq>`
(the event log), `alarm:<id>:<fence>`. Adapters: memory, SQLite, Postgres.
One commit is one CAS on the record; chunks are written before it and lines
are drained after it, so a single-key CAS is the only atomicity we need [V:
`fenced-actor.ts`, `session-lines.ts`].

### 3.3 The Driver port

A **slice** is one run of the actor for one session. An **activation** is
"run slices for this session until it parks or ends". The record carries an
activation number. `deliver()` appends to the mailbox by CAS and, if no
activation is open, opens number n+1 in the same CAS, then calls the driver.

```python
class Driver(Protocol):
    async def start(self, host: DriverHost) -> None: ...
    async def activate(self, session_id: str, activation: int) -> None: ...
    async def every(self, name: str, seconds: float) -> None: ...
    async def submit(self, job: Job) -> None: ...   # key, kind, payload, run_at, queue

class DriverHost(Protocol):          # implemented by eve-python, called by drivers
    async def run_slice(self, session_id: str, activation: int) -> SliceOutcome: ...
    async def tick(self, name: str) -> None: ...     # alarm sweep, stranded sweep, schedules
    async def run_job(self, job: Job) -> None: ...
```

Rules:

- All three host methods are idempotent. Drivers promise **at-least-once**
  and nothing more. Exactly-once comes from the fence and CAS in the store.
- `activate` is idempotent on `(session_id, activation)`. It calls
  `run_slice` while the outcome is `again`, and stops on `parked` or `ended`.
- Timers are not a driver feature. A parked session writes its wake time to
  the alarm index. `tick("alarms")` scans due alarms and activates them, as
  eve's `scanDueAlarms` does [V]. Precision is the tick interval (default
  1 s). Sleeps shorter than that run inside the slice.
- Input never goes through the engine. It goes to the mailbox, then PubSub
  wakes the worker that holds the slice.
- A lost `activate` is repaired by `tick("stranded")`: records with mail and
  no live activation are activated again (`research/stranded-session-revival.md`).

| | `local` (default) | `dbos` | `temporal` |
|---|---|---|---|
| Is | eve's FencedActor: lease in the record, heartbeat, alarm scan | a short workflow per activation | a short workflow per activation |
| `activate` | asyncio task; lease 30 s (`DEFAULT_LEASE_MS`) [V] | `DBOS.start_workflow(drive, sid, n)` under `SetWorkflowID("eve/{sid}/{n}")`; the workflow loops a `run_slice` step [V: APIs exist] | `start_workflow(Drive, id="eve-{sid}-{n}", id_conflict_policy=USE_EXISTING)`; the workflow loops `execute_activity(run_slice)` [V: APIs exist] |
| Workflow code | none | 10 lines; takes IDs only | 15 lines; imports only `temporalio`, so the deterministic sandbox never sees eve-python [J] |
| Crash takeover | lease expiry, then any worker's scan | DBOS recovery on restart; other executors need `recover_workflows` or Conductor [C] | activity heartbeat timeout, retry on any worker |
| `every` | loop in each worker | `DBOS.create_schedule` [V] | a Temporal Schedule |
| `submit` | job rows in the store, run by `tick` | `Queue` with a dedupe ID and delay | `start_workflow` with `start_delay`, ID = job key |
| History growth | n/a | bounded: workflows end at park; a retention job deletes finished ones (`DBOS.delete_workflows`) [V] | bounded the same way; `is_continue_as_new_suggested()` guards long loops [V] |
| Extra infra | none | none (shares Postgres or SQLite) | Temporal server |

What each feature of the two engines turns into:

| Concern | Temporal | DBOS | eve-python |
|---|---|---|---|
| Replay rules | workflow sandbox, deterministic code | step-order memo, no sandbox | no eve logic in workflow code, so neither rule applies |
| Input | signals, updates | `send` / `recv` | mailbox in the store, for all drivers |
| Timers | workflow timers | `DBOS.sleep` | alarm index plus `tick` |
| Child workflows | native | native | subagents are child sessions in the same store (eve core does this [V]) |
| Continue-as-new vs compaction handoff | needed for long runs | not available | not needed: an activation is already short. eve's "fresh run after compaction" is free. |
| Event stream | none native | durable stream per workflow | our `lines:` log |

**Native workflow tools.** eve's kernel plugs paused work in through a
`ContinuationDriver` (start, inspect, resume, cancel)
(`execution/core/continuation-driver.ts`) [V]. We ship three kinds:
`builtin` (a tool body with `ctx.step`, `ctx.sleep`, `ctx.wait`, stored in
the call's work phase; works on every driver; port of
`hosts/fenced/durable-tools.ts`), `dbos` (the tool body is a DBOS workflow)
and `temporal` (the tool body is a Temporal workflow). The native kinds
deliver their result back to the session as a normal delivery. This is how
the engines are useful beyond liveness: queues, concurrency limits,
dashboards, worker fleets, and user-written native workflows.

## 4. The line between the fork and eve-python

Naming trap: the fork calls one model call plus its tools a **turn**. eve
calls that a **step**, and calls the whole reply to one message a **turn**.
eve-python uses eve's words everywhere. [V: `MAX_TURNS`, eve docs]

| Feature | Fork (`ai`) | eve-python | Fork PR first |
|---|---|---|---|
| Providers, model IDs, streaming, usage | all of it | `provider/model` string resolution, per-session credentials port | none |
| One model call with retries, mid-stream retry, repair, strict schemas, middleware | all of it | calls it once per step | **F1** |
| Loop between model calls | not used | kernel `decide_next` | none |
| Tool definition, schema, validation, one execution | `@ai.tool`, `resolve(part)()` [V] | work phases, intent-before-effect, approvals, versions, authorization | **F5** |
| Approvals, questions | `tool_approval` gives the default policy | interactions, parked batches, responder auth, remembered approvals | none |
| Steering, queue | not used (`ai.Steering` is in-memory [V]) | mailbox, `turnPolicy`, abort rules | **F2** |
| Stable IDs across resume | ID factory | supplies deterministic IDs | **F3** |
| Provider-run tools (web search) | provider tools [V: `providers/anthropic/tools.py`] | `awaitsProviderToolResult` rule | **F4** |
| Compaction | `ai.agents.compact` [V] | threshold, kept tail, failure codes, stream facts, clear | **F10** |
| Budgets and cost | `ai.Budget`, cost [V] | session spend cap, usage facts, subagent roll-up | **F10** |
| Recovery policies (image rejected, output cap, continue on length) | model middleware | named default-harness layers, `define_harness` | **F9** |
| MCP client | all of it [V] | connections, hidden tokens, OAuth, per-connection approval | **F8** |
| OpenAPI to tools | new | connection auth around it | **F7** |
| Sandbox | protocol, `LocalSandbox` [V], Docker provider | lifecycle per session, workspace seeding, skills, brokering, built-in tools | **F6** |
| Structured output | `output` type [V] | per-turn `outputSchema`, retry layer | none |
| External harnesses (Claude Code, Codex, fx, Pi) | `ai.external` [V] | exposed as subagent kinds | none |
| Telemetry | spans | eve attribute names, content policy, redaction | none |
| UI message stream | `ai.ui.ai_sdk` [V] | route that maps session events to it | none |
| Scripted model for tests | `ai.testing` [V] | scenario scripts | **F11** |

Fork PRs, in order. Each is one PR-sized change with tests.

| ID | PR | Needed by | Status |
|---|---|---|---|
| F0 | Merge upstream `main` (6 behind); decide what to take from `up/implement-harness` | all | to do |
| F1 | A step primitive: one model call with the loop's policy (`prepare_turn`, retries, repair). Returns the message and resolved tool calls. Runs no tools. | 1.6 | to do |
| F2 | On cancel, keep the partial message and report `output_started` and `tool_input_started` | 1.10 | to do [C] |
| F3 | Injected ID factory for messages, parts and hooks, stable across resume | 1.6 | to do [C] |
| F4 | Surface a provider tool call whose result is still pending | 3.1 | to do [C] |
| F5 | Public per-call execution context: call ID, cancel signal, preliminary output | 1.7 | to do |
| F6 | Docker sandbox for `ai.sandbox.Sandbox`, with `spawn` | 3.2 | to do |
| F7 | OpenAPI document to tools | 3.5 | to do |
| F8 | MCP elicitation through hooks (open item 25 of the porting plan) | 3.5 | to do |
| F9 | Recovery middlewares | 3.9 | to do |
| F10 | Public context-window and price lookup (`_modelsdev.py` is private) | 1.13 | to do |
| F11 | Scripted model with eve's `createScriptedModel` behaviour | 1.6 | to do |

## 5. What "1:1 with eve" means

| Kept exactly | Source of truth |
|---|---|
| `agent/` layout and path naming: `instructions.md`, `agent.py`, `tools/`, `skills/`, `channels/`, `connections/`, `hooks/`, `subagents/`, `schedules/`, `sandbox/`, `memory`, `instrumentation/`, `extensions/`, `lib/`; `agents/<name>/agent/` workspaces | `docs/reference/agent-files.md`, `docs/concepts/project-structure.mdx` |
| Markdown formats: `SKILL.md`, schedule frontmatter, instructions roles | `docs/skills.mdx`, `docs/schedules.mdx` |
| HTTP routes under `/eve/v1`, headers `x-eve-session-id`, `x-eve-stream-version: 27`, status codes, error codes | `protocol/routes.ts`, `protocol/session-http.ts` |
| NDJSON stream: event lines `{at, facts}`, progress records, transport records, positions `(line, index)` | `protocol/session-events/*` |
| The 32 event types and their payloads | `protocol/session-events/catalog.ts`, `families/` |
| Agent-info version 5 | `client/agent-info-schema.ts` |
| Kernel rules: `decide_next`, the work-phase reducer ("settled is final"), wait and admission rules, 3 interruptions then `STEP_INTERRUPTED`, 1,024 delivery keys, `steer` default, dispatch order write → channel → hooks → intents | `kernel/*`, `channel/delivery-idempotency.ts`, eve docs |
| Model-facing names and schemas of built-in tools (`bash`, `read_file`, `write_file`, `edit_file`, `web_fetch`, `web_search`, `agent`, `eve__skill`, `eve__task_wait`, …) | `docs/concepts/built-in-tools.md` |
| Storage key spaces of the record, chunks, lines and alarms | `hosts/fenced/storage-v1.schema.json` |

| Ported by behaviour | Python shape |
|---|---|
| Authoring API | `define_tool` becomes a decorator on a typed async function; Zod becomes Pydantic and type hints; `defineState` becomes `define_state` |
| Compile and bundle steps | none; `importlib` discovery, with the same shadowing and naming rules |
| Hosts, HTTP server | ASGI app (Starlette, uvicorn) [J] |
| Channel adapters | Python clients of each platform |
| Evals | pytest plugin with eve's assertions and judge |
| CLI | `eve-python init, dev, start, info, eval` |

Not kept [J]: resuming a TypeScript session's checkpoint in Python, eve's
pre-v27 back-compat (`backcompat/`), framework adapters (`eve/next`,
`eve/nuxt`), the Vercel build output. eve's TS client, hooks
(`useEveAgent`) and TUI are used as they are, pointed at our `baseUrl`.

## 6. Performance and robustness

| Area | Rule | Target | Test |
|---|---|---|---|
| Token streaming | Deltas are progress records. eve's contract says any may be missing [V: `envelope.ts`]. They go to an in-process bus and to stream readers. Never to the store. | 0 store writes per delta; added latency p50 under 5 ms | counting store in a 2,000-delta step; latency bench |
| Checkpoint cost | One CAS per step. History is content-addressed chunks, so a step writes its delta, not the history. | bytes written per step flat over a 200-step session; commit p50 under 5 ms on SQLite, under 15 ms on local Postgres | bench in CI with a 2x regression gate |
| Tool side effects | Intent before effect: `call.started` is committed before the tool runs [V: eve core]. Recovery never re-runs a call whose start is recorded; it reports it to the model as interrupted. Every call gets a stable key `session:turn:call` for the tool's own idempotency. `ctx.step` results are memoized after the commit. | 0 tool runs without a committed start; 0 re-runs of a memoized step | simulation tests, 100 seeds per CI run |
| Recovery | Completed steps never re-run. An interrupted step re-runs from its checkpoint. More than 3 interruptions fails the turn; the session stays open. | `kill -9` at 4 points (mid-delta, mid-tool, parked, mid-commit) resumes correctly on all 3 drivers | process-kill integration tests |
| Takeover time | local: lease expiry. dbos, temporal: engine recovery. | local under 35 s by default, under 3 s with a 2 s dev lease | timed kill test |
| Steering | Mailbox write, then PubSub wake, then local abort. | message to abort under 100 ms in one worker, under 300 ms across workers on Postgres | timed test with a slow scripted model |
| Many sessions | A parked session costs one row: no task, no thread, no open workflow. | 10,000 parked sessions with flat worker memory; 200 sessions streaming at once in one worker with p99 delta latency under 50 ms | load test with the scripted model |
| Cold start | Lazy imports for providers, channels and drivers. | `import eve_python` under 300 ms; `dev` healthy under 1.5 s for the example agent | `python -X importtime` gate |
| Reconnect | Readers resume from a line cursor. | replay 10,000 lines under 1 s | bench |
| Duplicate delivery | Delivery keys are checked in the same CAS that admits the input. | a retried key never starts a turn or steers | port of `delivery-idempotency.integration.test.ts` |

Limits stated up front: a reader on another worker gets committed lines
through PubSub but may miss deltas until item 2.9; eve's own Postgres host
has the same limit [V: `postgres-pubsub.ts` publishes a session ID only].
Tools with irreversible effects still need the idempotency key; eve says
the same [V].

## 7. Tests as the spec, and following upstream

### 7.1 What becomes our spec

| eve asset | Size [V] | Becomes |
|---|---|---|
| Kernel tests, incl. `kernel-proofs.test.ts` and `trajectory.test.ts` | 11 files | pytest, ported one to one; Hypothesis for the reducers |
| Stream contract checker (`protocol/session-events/checker.ts`) | 449 lines | Python port, run by an autouse fixture on every stream any test produces, as eve does |
| Golden request layouts (`harness/__golden__/request-layout`) | 9 files | same JSON files, compared after a provider-neutral normalisation |
| Simulation tests (`*.dst.test.ts`): seeded faults, crashes, ambiguous commits | 6 files | Python simulation harness: seeded RNG, fault-injecting store, virtual clock, the same 8 named regression scenarios |
| Strategy conformance battery | 1,568 lines | **driver conformance battery**, run on local+SQLite, local+Postgres, dbos, temporal |
| Integration tests | 1,398 files | not ported in bulk; ported per feature, listed in each PR |
| `e2e/fixtures` agent directories | about 30 | translated to Python `agent/` directories |
| Channel conformance (`testing/channel-conformance`) | 1 kit | channel conformance kit |

Two black-box gates use eve's own code [J]:

- **Client gate:** eve's TS client (`eve/client`) drives our server in CI:
  send, stream, reconnect, respond, cancel, compact, clear, end.
- **Differential gate:** the same scripted scenario runs on eve's
  `createCoreSession` (memory store) and on eve-python; the normalised
  NDJSON streams must be equal. This is the strongest check of "1:1".

### 7.2 Layout

```text
eve-python/
  src/eve_python/{kernel,harness,actor,store,drivers,protocol,runtime,http,agent,channels,...}
  tests/{kernel,protocol,actor,sim,conformance,integration,ts}
  examples/weather/agent/
  upstream-eve/                  pinned submodule, reference only
  upstream.toml                  module -> upstream paths -> matched commit
  scripts/upstream_diff.py       sync report
  docs/plan.md
```

### 7.3 Sync process

- `upstream.toml` has one entry per Python module: the upstream paths it
  ports and the commit it matches.
- We follow eve **releases**, not commits. For a new tag,
  `scripts/upstream_diff.py` lists changed upstream files per module and
  flags changes to four constants: the stream version (`"27"`), the
  checkpoint version (`20`), the routes, and the event catalog [V: all four
  are single constants or files].
- Order on every sync: protocol, then kernel, then actor, then the rest.
  A protocol change blocks other work until the client gate passes again.
- Event models are generated from the catalog by a script that runs in
  `upstream-eve`, so payload drift shows up as a diff, not a bug [C].
- One sync PR per release. It bumps the pin, updates `upstream.toml`, and
  lists what was ported, deferred or judged not applicable.

## 8. Feature coverage

Every area of eve's `docs/` tree. Owner: **E** = eve-python, **F** = fork,
**TS** = eve's own TypeScript package used unchanged.

| eve feature (docs) | Phase | Owner | Vercel piece → replacement, notes |
|---|---|---|---|
| `agent/` layout, discovery, `info` (`reference/agent-files`, `concepts/project-structure`) | 1 | E | Rolldown, Nitro → `importlib`, ASGI |
| Agent config: model, reasoning, limits, caching, retention (`agent-config`) | 1, 3 | E + F | AI Gateway → fork providers; `workflow.*` keys become driver settings |
| Instructions: md, module, directory, roles, dynamic (`instructions`) | 1, 3 | E | none |
| Sessions, turns, steps, recovery (`concepts/execution-model-and-durability`) | 1 | E | Workflow SDK → store + drivers |
| Session API, NDJSON stream, positions, reconnect (`concepts/sessions-runs-and-streaming`) | 1 | E | Workflow streams → `lines:` log |
| Session views and selectors (`concepts/session-views-and-selectors`) | 1 | E | none |
| Human in the loop: approvals, questions, responders (`human-in-the-loop`) | 1 | E | none |
| Steering, queue, delivery keys | 1 | E | none |
| State: `define_state` (`concepts/state`) | 1 | E | none |
| Hooks, custom data events (`guides/hooks`) | 1 | E | none |
| Session context: `ctx.session`, `ctx.get_sandbox()` (`guides/session-context`) | 1, 3 | E | none |
| Default harness, compaction, clear (`concepts/default-harness`, `experimental/compaction`) | 1, 3 | E + F | none |
| `define_harness` layers (`research/define-harness-and-policy-layers`) | 3 | E + F | none |
| Tools: define, approval, model output (`tools/index`) | 1 | E + F | none |
| Workflow tools, durable waits (`tools/workflows`) | 2 | E | `"use workflow"` → `ctx.step/sleep/wait`, native DBOS or Temporal kinds |
| Tasks: background calls, `eve__task_wait` (`tools/tasks`) | 2 | E | none |
| Built-in tools (`concepts/built-in-tools`) | 3 | E on F | `just-bash` → host sandbox in a temp directory |
| Sandbox: host, Docker, custom (`sandbox/*`) | 3 | F + E | Vercel Sandbox → Docker; optional gVisor runtime |
| Skills, deferred and dynamic skills (`skills`) | 3 | E | none |
| Connections: MCP, OpenAPI, auth modes (`connections/*`) | 3 | E + F | Vercel Connect → OAuth 2.0 with `authlib`, tokens encrypted in the store |
| Dynamic capabilities: `define_dynamic` (`guides/dynamic-capabilities`) | 3 | E | none |
| Context control (`concepts/context-control`) | 3 | E | none |
| Subagents, `agent` tool, messaging (`subagents`) | 3 | E | Workflow child runs → child sessions in the store |
| Remote agents (`guides/remote-agents`) | 3 | E | OIDC → signed service tokens |
| Memory: slots, file and custom providers (`memory/*`) | 3 | E | Vercel Blob → local disk or S3-compatible |
| Schedules, dynamic schedules (`schedules`, `dynamic-schedules`) | 3 | E | Vercel Schedules → schedule table plus `tick` |
| Decide: model routing, typed questions (`guides/decide`) | 3 | E + F | Gateway model list → configured providers |
| Auth walk, verifiers, network policy (`guides/auth-and-route-protection`) | 3 | E | `vercelOidc()` → JWT, API key and HMAC verifiers |
| Security model, credential brokering (`concepts/security-model`) | 3 | E | none |
| Attachments, uploads, media in tool results | 3 | E | Blob → store blobs or S3-compatible |
| Observability: instrumentation, OTel (`observability/*`) | 3 | E + F | Agent Runs, `@vercel/otel` → OpenTelemetry SDK to any OTLP backend |
| Retention, encryption, residency (`guides/deployment/data-storage-and-residency`) | 3 | E | none |
| Deployment and operations (`guides/deployment/*`) | 2, 5 | E | Vercel deploy → Docker Compose: app, Postgres, optional Temporal |
| Multi-deployment handoff (`postgres-multi-deployment`) | 5 | E | Workflow routing → agent version on the record; an idle session moves on its next delivery |
| Channel contract, eve HTTP channel, custom channels (`channels/index`, `eve`, `custom`) | 1, 4 | E | none |
| Slack, Discord, Teams, Telegram | 4 | E | chat SDK → Python platform clients |
| Twilio SMS and WhatsApp; WhatsApp direct | 4 | E | Twilio; Meta Cloud API |
| iMessage: Photon, Linq | 4 | E | third-party services |
| GitHub, Linear | 4 | E | their APIs |
| A2A, MCP server channel | 4 | E | none |
| Recall meetings (`channels/recall`) | 4 | E | Recall.ai |
| Chat SDK channel (`channels/chat-sdk`) | 4 | E | no Python chat SDK; we port the channel behaviour, not the SDK |
| Patterns: ambient listening, cross-channel notifications, forks, multi-tenant (`patterns/*`) | 4 | E | built from the features above; each becomes an example with a test |
| Client SDK, frontends (`guides/client`, `guides/frontend`) | 1 | TS | used unchanged against our `baseUrl` |
| Dev TUI (`guides/dev-tui`) | 1 | TS | `eve remote connect --url` |
| CLI (`reference/cli`) | 1, 5 | E | `eve link`, `eve deploy` have no equivalent |
| Evals (`evals/*`) | 5 | E | none |
| Code mode (`tools/code-mode`) | 5 | E | bundled JS runtime → open question 2 |
| Extensions (`extensions/*`) | 5 | E | npm packages → Python packages with entry points |
| Portable bundles (`guides/portable-bundles`) | 5 | E | a wheel or an OCI image |
| Self-modification, custom skills, self-improvement | 5 | E | "on Vercel" evidence store → the session store |
| `eve-code`, git, computer use, browser, desktop, video, Slack canvas extensions | 5 | E | Connect-brokered `gh` → our broker; Gateway video models → fork providers |
| ACP, UCP (`protocols/*`) | 5 | E | none |
| Upgrade guides, back-compat (`guides/upgrade`) | n/a | n/a | we start at stream v27 |
| Vercel Board channel, `eve/vercel`, Agent Runs view | n/a | n/a | Vercel products; nothing to port |

## 9. Roadmap

One row is one PR-sized change with its tests. Status is the source of
truth; update it in the PR that does the work.

<!-- progress -->
| # | Item | Depends on | Status |
|---|---|---|---|
| **0** | **Foundations** | | |
| 0.1 | Package skeleton `src/eve_python`, CI (ruff, mypy, pytest); remove `vercel-workflow` and `vercel-ai-sdk` | none | to do |
| 0.2 | `upstream.toml` and `scripts/upstream_diff.py` | none | to do |
| 0.3 | Event models generated from eve's catalog; envelope, positions, transport records | none | to do |
| 0.4 | Stream contract checker and its autouse fixture | 0.3 | to do |
| 0.5 | Spike: Temporal driver for one parked turn, `kill -9`, on the time-skipping test server | none | to do |
| 0.6 | Spike: steering abort of a running model call with the fork (needs F2) | F0 | to do |
| 0.7 | Fork PRs F0-F3, F5, F11 | none | to do |
| **1** | **Core session on the local driver** | | |
| 1.1 | Kernel: `decide`, `continuation`, `wait`, `admission`, `after_model`, `relay`, `projection`, `principal`, with eve's tests | 0.1 | to do |
| 1.2 | Session machine: batches, work phases, transitions, receipts | 1.1 | to do |
| 1.3 | SessionStore port; memory and SQLite adapters; store conformance tests | 0.1 | to do |
| 1.4 | Session record, history chunks, line store, alarm index | 1.3, 0.3 | to do |
| 1.5 | Session projection: fold, views, selectors | 0.3 | to do |
| 1.6 | Step executor: one model call through the fork, publication of facts and progress | 1.2, F1, F3, F11 | to do |
| 1.7 | Call executor: inline tools, intent before effect, tool errors, `to_model_output` | 1.6, F5 | to do |
| 1.8 | Actor: slices, fence, lease, commit, observers after commit; local driver | 1.4, 1.7 | to do |
| 1.9 | Interactions: approvals, questions, responders, remembered approvals, stale answers | 1.8 | to do |
| 1.10 | Deliveries: mailbox, delivery keys, `steer` and `queue`, cancel | 1.8, F2 | to do |
| 1.11 | Recovery: interrupted steps, abandoned work, turn failure codes | 1.8 | to do |
| 1.12 | Simulation harness and the 8 regression scenarios | 1.8 | to do |
| 1.13 | Compaction and clear: basic path and stream facts | 1.8, F10 | to do |
| 1.14 | Agent loader: `instructions.md`, `agent.py`, `tools/`, naming rules, `define_state`, hooks | 1.7 | to do |
| 1.15 | Runtime and session handle: send, respond, cancel, clear, compact, end, stream, wake | 1.10 | to do |
| 1.16 | HTTP: `/eve/v1` routes, NDJSON stream with cursor, heartbeat, health, info v5, `local_dev` auth | 1.15, 1.5 | to do |
| 1.17 | CLI: `dev`, `start`, `info`; `examples/weather` | 1.16, 1.14 | to do |
| 1.18 | Client gate: eve's TS client and web chat against our server | 1.16 | to do |
| 1.19 | Differential gate against `createCoreSession` | 1.16 | to do |
| 1.20 | Benchmarks and gates from section 6 | 1.16 | to do |
| **2** | **Engines and scale** | | |
| 2.1 | Postgres store; PubSub on LISTEN/NOTIFY; blob spill for large values | 1.3 | to do |
| 2.2 | Driver port extracted from the local driver; job table; `tick` sweeps | 1.8 | to do |
| 2.3 | Driver conformance battery | 2.2 | to do |
| 2.4 | DBOS driver | 2.3 | to do |
| 2.5 | Temporal driver | 2.3, 0.5 | to do |
| 2.6 | Durable tools: `ctx.step`, `ctx.sleep`, `ctx.wait`, the `builtin` continuation kind | 1.9 | to do |
| 2.7 | Tasks: background calls, `eve__task_wait`, hold and cancel rules | 2.6 | to do |
| 2.8 | Native workflow tools: `dbos` and `temporal` continuation kinds | 2.4, 2.5, 2.6 | to do |
| 2.9 | Delta relay across workers (coalesced, lossy) | 2.1 | to do |
| 2.10 | Multi-worker kill and takeover tests; load test; Docker Compose | 2.4, 2.5 | to do |
| **3** | **Harness completeness** | | |
| 3.1 | Provider-run tools, web search and fetch tools | 1.7, F4 | to do |
| 3.2 | Sandbox lifecycle, workspace seeding, host and Docker providers, custom providers | 1.14, F6 | to do |
| 3.3 | Built-in tools: `bash`, `read_file`, `write_file`, `edit_file`, `glob`, `grep`, `sleep` | 3.2 | to do |
| 3.4 | Skills: markdown, modules, supporting files, deferred, `eve__skill` | 3.2 | to do |
| 3.5 | Connections: MCP and OpenAPI, static and per-caller auth, approval | 1.9, F7, F8 | to do |
| 3.6 | OAuth sign-in: `awaiting_sign_in` phase, callback route, encrypted token store | 3.5 | to do |
| 3.7 | Dynamic capabilities: `define_dynamic` for models, tools, skills, instructions, connections, subagents | 1.14 | to do |
| 3.8 | Subagents: declared, `agent` tool, child sessions, relayed interactions, usage roll-up, descendant streams | 2.7 | to do |
| 3.9 | `define_harness` layers and the default layers | 1.6, F9 | to do |
| 3.10 | Compaction in full: kept tail, fallbacks, failure codes, custom strategies | 1.13 | to do |
| 3.11 | Memory: slots, scope, file provider, custom providers | 1.14 | to do |
| 3.12 | Schedules and dynamic schedules | 2.2 | to do |
| 3.13 | Auth walk, verifiers, principals, multiplayer identity, network policy | 1.16 | to do |
| 3.14 | Credential brokering for sandbox processes | 3.2, 3.6 | to do |
| 3.15 | Attachments and uploads; media in tool results | 2.1 | to do |
| 3.16 | Structured output per turn; `decide` | 1.6 | to do |
| 3.17 | Observability: instrumentation files, OTel spans, content policy, redaction | 1.8 | to do |
| 3.18 | Limits and retention: session timeout, spend cap, run-data retention, encryption at rest | 2.1 | to do |
| 3.19 | Remote agents | 3.8, 3.13 | to do |
| **4** | **Channels** | | |
| 4.1 | Channel contract: adapter, addresses, continuation tokens, audience, prompts for interactions, `wait_until` | 1.16 | to do |
| 4.2 | `ctx.to()`, cross-channel hand-off, seeded history (conversation forks) | 4.1 | to do |
| 4.3 | Channel conformance kit; custom channels | 4.1 | to do |
| 4.4-4.7 | Slack; Telegram; Discord; Teams | 4.3 | to do |
| 4.8-4.9 | Twilio SMS and WhatsApp; WhatsApp on Meta's Cloud API | 4.3 | to do |
| 4.10-4.11 | iMessage on Photon; iMessage on Linq | 4.3 | to do |
| 4.12-4.13 | GitHub; Linear | 4.3 | to do |
| 4.14-4.15 | A2A; MCP server channel | 4.3 | to do |
| 4.16 | Recall meetings | 4.3 | to do |
| 4.17 | UI message stream route | 1.16 | to do |
| **5** | **Tooling and extras** | | |
| 5.1 | Evals: cases, assertions, judge, targets, reporters, tool stubs, CI | 1.16 | to do |
| 5.2 | CLI: `init`, `add`, `eval` | 5.1 | to do |
| 5.3 | Extensions as Python packages; mounting | 3.7 | to do |
| 5.4 | Portable bundles | 5.3 | to do |
| 5.5 | Code mode | 2.6, question 2 | to do |
| 5.6 | Self-modification; custom skills; self-improvement | 3.4, 5.1 | to do |
| 5.7 | Coding, git, computer-use, browser, desktop, video extensions | 5.3, 3.14 | to do |
| 5.8 | ACP; UCP | 4.1 | to do |
| 5.9 | Version handoff between deployments; operations guide | 2.10 | to do |
<!-- /progress -->

### Definition of done

| Phase | Done when |
|---|---|
| 0 | CI is green on an empty package. `uv tree` shows no Vercel package. The checker rejects a hand-broken stream. Both spikes pass or have changed this plan. F0-F3, F5 and F11 are merged in the fork. |
| 1 | `examples/weather` runs with `eve-python dev` on SQLite. eve's TS client and web chat work unchanged: streaming, tool calls, approvals, questions, steering, cancel, reconnect. `kill -9` at the 4 points resumes correctly. The simulation suite passes 100 fresh seeds. The differential gate is green for the scenario set. Every section 6 target that needs no second worker is met. |
| 2 | The conformance battery is green on local+SQLite, local+Postgres, dbos and temporal. No file under `kernel`, `harness`, `actor`, `store`, `protocol` or `runtime` imports `dbos` or `temporalio` (import-linter rule). Two workers on Postgres survive killing either one. The 10,000-session and 200-stream targets are met. |
| 3 | Every phase 3 row of section 8 has an example agent and tests. eve's translated `e2e/fixtures` for tools, HITL, sandbox, skills, subagents, memory, schedules, compaction and tasks pass. A session runs with Anthropic, OpenAI and Ollama. |
| 4 | Each channel passes the conformance kit and one recorded-webhook replay test. Slack and Telegram are verified by hand against the live services. |
| 5 | `eve-python eval` runs eve's translated eval fixtures. Each extension has a mounted example. The operations guide covers upgrade, replicas, schedules and data deletion. |

## 10. Risks

| Risk | Why it is real | Mitigation |
|---|---|---|
| Upstream moves under us | 475 to 668 commits a month; `hosts/fenced` is 3 days old at the pin; `@eve/core` is private (`packages/eve-core/package.json`) [V] | Follow releases, not commits. Port protocol and kernel first; they are small (kernel 1,044 lines [V]) and guarded upstream. |
| Size | `packages/eve/src` is about 330k lines; channels alone 34k [V] | Phase 1 is the 115k-line core closure cut down by Python (no bundler, no back-compat). Channels are one PR each and can be parallel. |
| Wire drift | Stream version 27 will change | Generated models, the client gate and the differential gate fail first. |
| Fork drift | The fork is 56 ahead of upstream [V]; F1-F5 touch the loop | Keep fork PRs small and upstreamable. F0 first. |
| Driver design is too thin for an engine's users | Engines only drive; state is ours | Native workflow tools (2.8) give engine users real workflows. Stated plainly in docs. |
| DBOS takeover across executors | Startup recovery covers the local executor ID only [V: `_recovery.py`] | Conformance battery case "dead owner"; the stranded sweep is the backstop. [C] |
| asyncio cancellation | Steering and lease loss must stop work at once without losing the partial message | Spike 0.6; F2; simulation scenario "aborted slice". |
| Sync tools block the loop | Python tools may be sync | Run sync tools in threads; warn on slow callbacks in `dev`. |
| Python cold start | Heavy imports | Lazy imports and the import-time gate. |
| Channel behaviour without the chat SDK | eve gets formatting, threading and retries from it | Conformance kit first; port behaviour per platform from eve's channel tests. |

## 11. Open questions for the owner

1. **Confirm the base design.** State in eve-python's store, engines as
   drivers (section 3). It meets decision 3 fully, but DBOS and Temporal
   then do less than in the previous plan: liveness, queues, schedules and
   native workflow tools. Agree, or do you want engine-owned state despite
   findings 1 to 3?
2. **Code mode language.** JavaScript keeps eve's model-facing contract and
   its evals, and needs a JS runtime in the sandbox. Python is natural here
   but is a behaviour change. Which?
3. **How the fork is shipped.** PyPI does not accept dependencies on git
   URLs, and the fork's distribution name is `ai` [V]. Publish the fork
   under its own name, vendor it, or get F1-F5 upstream first?
4. **Channel order.** Phase 4 lists Slack and Telegram first. Is iMessage or
   WhatsApp more urgent for you?
5. **Protocol policy.** Stay on stream v27 until phase 1 is done, or follow
   each eve release from the start? I recommend the first.
