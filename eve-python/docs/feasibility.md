# Can eve be ported to Python?

Written 2026-12-12 against eve `1.11.0` (vercel/eve `e73aa67`, checked out
in `upstream-eve/`). Numbers marked **measured** were taken in this repo;
everything else is read from eve's code and docs.

> For running on our own machines without Vercel, see
> [on-prem-plan.md](on-prem-plan.md): it drops the Workflow SDK for eve's own
> storage-backed actor.

## Short answer

Yes, it is possible, and the hardest part already exists in Python: the
durable execution layer that eve is built on. A file-by-file 1:1 port of all
of eve is not worth doing. A port of eve's **core** (turn engine, harness,
tools, approvals, state, subagents, MCP, compaction) that keeps eve's
authoring layout and its session event protocol is worth doing, and is a
bigger project than the AI SDK port in `fuadnafiz98/ai-sdk-exp`.

## What eve is

eve is not a library like the AI SDK. It is a framework: you write an
`agent/` directory (`instructions.md`, `agent.ts`, `tools/`, `skills/`,
`channels/`, `sandbox/`), and eve compiles it into an app that runs every
session as a durable workflow.

| Layer | eve (TypeScript) uses | Python equivalent | State |
|---|---|---|---|
| Model calls, tool loop | AI SDK (`ai`, `@ai-sdk/*`) | `vercel-ai-sdk` (vercel-labs/ai-python) and your fork | exists; your fork has 24 of 27 loop/harness items done |
| Durable sessions, steps, parked waits | Workflow SDK (`@workflow/core`, worlds: local, Vercel, Postgres) | `vercel-workflow` 0.13.4 (official; worlds: local, Vercel) | exists; **spike passes** (below); no Postgres world |
| Sandbox | `@vercel/sandbox`, `just-bash` locally | `vercel-sandbox` 1.4.1; `LocalSandbox` in your fork | exists; no `just-bash` equivalent |
| MCP and OpenAPI connections | `@ai-sdk/mcp`, `@vercel/connect` | `mcp`, your fork's MCP work | MCP exists; Vercel Connect does not |
| Channels (Slack, Discord, Twilio, iMessage, …) | chat SDK (`chat`, `@chat-adapter/*`) | none | would be written from scratch |
| HTTP host and bundling | Nitro, Rolldown, compiler | FastAPI/ASGI and `importlib` | much simpler in Python; most of this code goes away |
| Frontends | adapters for Next, Nuxt, SvelteKit, Vite, … | keep eve's TS client | no port needed if the Python server speaks eve's protocol |

## Size and pace (measured)

- `packages/eve/src`: 3,747 files, about **330,000 lines** of non-test
  TypeScript, plus 13 extension packages.
- Largest areas: execution 35k, channels 34k, hosts 33k, CLI 30k,
  internal 23k, setup 22k, testing 18k. CLI, setup, hosts, compiler and
  framework adapters (~110k together) mostly do not need porting.
- eve's own minimal core (`embed/core-entry.ts`, published internally as
  `@eve/core`): **~840 files and ~115,000 lines** in its import closure.
  That is an upper bound: the walk counts dynamic and type-only imports.
  eve's CI caps the core at 430 KB minified.
- Pace: 561, 668 and 475 commits in Sep, Oct and Nov 2026; in the last
  30 days `packages/eve/src` gained 298k lines and lost 157k (tests
  included). 180 non-test files in `kernel/`, `harness/`,
  `execution/core/` and `hosts/fenced/` changed in those 30 days.

The pace is the main argument against a literal 1:1 port. One person
mirroring 115k lines that change this fast would fall behind within weeks.

## The good news: eve is cutting its own seam

`research/localization-seams-and-eve-core.md` (status: in progress,
2026-12-07) describes `@eve/core`: the turn engine, harness, approvals,
state, durable tools, subagents and a crash-safe actor, sealed behind
**seven host ports** (`telemetry`, `attachments`, `modelCredentials`,
`sessionAgentResolver`, `authorization`, `backgroundTasks`,
`webSearchProvider`). Every port has a safe default, and the core can run on
its own storage (`FencedActor` with memory or SQLite) without the Workflow
SDK at all.

That is the right port target: a defined boundary, no Node built-ins, no
channel or bundler code. It is still private and its names are not settled,
so the port should follow it, not get ahead of it.

## Spike: an eve-shaped turn on the Python Workflow SDK

`spike/agent_turn.py` runs one turn the way eve does: a model step, a tool
call that needs approval, a parked durable wait, then the tool and a final
model step. The model is scripted so no API key is needed.

```sh
cd eve-python && uv sync
export WORKFLOW_TARGET_WORLD=local
uv run python -m spike.run start              # parks on the approval, exits
uv run python -m spike.run approve <run_id>   # fresh process resumes the run
```

Result:

```text
# process 1
status: running | steps run in this process: ['model']
# process 2
result: Done: delete_task(t1) ok
steps run in this process: ['tool', 'model']
```

The second process did not re-run the first model call; it replayed it from
the checkpoint. That is eve's "completed steps never re-run" guarantee, in
Python, with no Vercel account.

Two things I learned on the way: workflows must live in an importable
module (not `__main__`), and the process should close the world
(`get_world().aclose()`) before exit.

Not verified: whether a Python run can share a world with TypeScript runs.
Both SDKs use the same devalue serialization and a shared compat version
(`4.2.0`), which suggests yes.

## Existing Python attempts

- `pyeve` on PyPI (rxhulshxrmx/pyeve, June 2026): 948 lines, Mistral and
  SAP adapters, no durability, approvals or checkpoints. Not a usable base.
- `eve-agent` on PyPI: built on LangGraph, unrelated.
- `eve` on PyPI is the Python Eve REST framework, so the name is taken.
- Vercel's `eve-agent-python-template` keeps the agent in TypeScript and
  puts Python in a FastAPI backend that the agent's tools call. That is
  Vercel's own answer to "eve with a Python backend" today.

## Options

| Option | What you get | Cost | Risk |
|---|---|---|---|
| A. Full 1:1 port | Everything, including channels and CLI | very high, ongoing | falls behind upstream |
| B. **Core port** (recommended) | Python authoring (`agent/` with `.py` tools), durable sessions, approvals, steering, compaction, subagents, MCP, eve's session protocol so eve's TS client and web chat work unchanged | high, but bounded by `@eve/core` | `@eve/core` names still moving; `ai-python` is marked experimental |
| C. Vercel's pattern | Keep eve in TS, all business logic in Python behind FastAPI | low | you keep a TS agent shell |

## What "1:1" should mean in option B

Map three things exactly, and port the rest by behaviour, as the AI SDK port
did ("port behaviour, not names"):

1. **Authoring layout.** Same `agent/` directory and discovery rules;
   `agent.ts` becomes `agent.py`, `defineTool` becomes a decorated or plain
   async function, Zod schemas become Pydantic/type hints.
2. **Wire protocol.** Same session event stream and HTTP routes
   (`protocol/`, ~6k lines), so eve's TypeScript client, frontends and
   evals can talk to a Python agent.
3. **Kernel semantics.** Sessions, turns and steps; step checkpoints;
   approvals and questions as parked hooks; steering vs queue; interrupted
   step recovery; compaction handoff. eve's golden tests
   (`harness/__golden__`) and integration tests are the spec.

Each `@eve/core` module gets a row in a progress table that records the
upstream commit it matches, like the AI SDK port plan.

## Proposed first milestone

A Python `agent/` directory with `instructions.md` and `tools/*.py`, running
sessions on `vercel-workflow` with your `ai-python` fork for models: turns,
tool approvals as hooks, steering, and eve's session event stream over
HTTP. Done when eve's own web chat template talks to it unchanged.

## Open questions for you

1. Option B, or the cheaper option C?
2. Package name: `eve` is taken on PyPI.
3. Track `@eve/core` as it settles, or pin a revision and diverge?
4. Which channels, if any, matter to you (the chat SDK has no Python port)?
