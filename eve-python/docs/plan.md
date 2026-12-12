# Plan: eve in Python, without Vercel

Written 2026-12-12. Reference: eve 1.11.0 (`upstream-eve/`, `e73aa67`).

## Goal

All of eve's features, in Python, under our own control. Rules:

1. **No Vercel.** No Vercel hosting, Workflow SDK, Sandbox, Blob, Queue,
   Schedules, Connect, OIDC, AI Gateway or Agent Runs.
2. **Open source first.** Run it ourselves wherever an open tool exists.
3. **Third-party services are fine where a feature needs one,** such as
   Photon or Linq for iMessage, Meta for WhatsApp, Slack and Telegram.
4. **Same features as eve.** Nothing is dropped. Features are ordered into
   phases, not cut.

## Durable backend: DBOS

eve runs every session as one durable workflow on Vercel's Workflow SDK.
We need an open engine with the same building blocks.

| Engine | License | Runs as | Fit |
|---|---|---|---|
| **DBOS** (`dbos` 3.7.0) | MIT | a Python library on Postgres, or SQLite for dev; no server | **chosen** |
| Temporal (`temporalio` 1.38.0) | MIT | a separate server cluster; deterministic workflow sandbox | strong, but more to run |
| Hatchet (`hatchet-sdk` 2.0.3) | MIT | a separate server on Postgres | task-queue first |
| Resonate (`resonate-sdk` 0.8.1) | Apache 2.0 | a separate server | smaller, slower releases |
| Restate | **BSL 1.1** server | a separate server | not open source; excluded |

How eve's Workflow SDK concepts map onto DBOS (all checked in `dbos` 3.7.0):

| eve uses (Workflow SDK) | DBOS |
|---|---|
| workflow per session, steps that checkpoint | `@DBOS.workflow()`, `@DBOS.step()` |
| hooks: park until an approval, answer or message arrives | `DBOS.recv(topic)` / `DBOS.send(id, value, topic)` |
| durable sleep, timers | `DBOS.sleep()` |
| session event stream that clients read | `DBOS.write_stream()` / `DBOS.read_stream()` |
| run metadata and attributes | `DBOS.set_event()` / `get_event()` |
| queues, background tasks | `Queue` |
| schedules | `WorkflowSchedule` |
| cancel, resume, list runs | `cancel_workflow`, `resume_workflow`, `list_workflows` |
| fork a conversation | `fork_workflow` |

**Spike, passed** (`spike/dbos_turn.py`): a turn runs a model step, then
waits for an approval. The process is killed with `kill -9`. A new process
sends the approval; DBOS recovers the turn, skips the model call it already
made, runs the tool and the final model call, and the session event stream
reads back complete. It needs only a SQLite file.

```sh
uv run python -m spike.dbos_turn start               # parks, then kill -9 itself
uv run python -m spike.dbos_turn approve <workflow>  # resumes and finishes
```

To keep the engine swappable, the core talks to durability through one
small Python protocol: run a step, wait for a message, sleep, write an
event, start a workflow. DBOS is the first implementation, and Temporal
could be a second one later.

## Every Vercel dependency, replaced

Measured with `grep` over `packages/eve/src` (non-test files).

| Vercel piece | eve uses it for (files) | Open replacement |
|---|---|---|
| `@workflow/core` and its worlds | durable sessions (`hosts/workflow`, 32) | **DBOS** on Postgres or SQLite |
| `@vercel/sandbox` | default remote sandbox (3) | **Docker** (eve already has a Docker sandbox); optional gVisor runtime for isolation |
| `just-bash` | in-process bash emulator for dev (22) | the host sandbox in a temp dir, or Docker |
| `@vercel/agent-runs`, `@vercel/otel` | traces and the Vercel run view (29, 6) | **OpenTelemetry** SDK to Jaeger, Grafana Tempo or Langfuse (self-hosted) |
| `@vercel/connect` | OAuth sign-in for connections (15) | our own OAuth 2.0 flow with `authlib`, tokens encrypted in Postgres |
| `@vercel/blob` | file memory provider (1) | local disk or S3-compatible storage (MinIO) |
| `@vercel/queue` | message delivery between routes (2) | DBOS `Queue` |
| `@vercel/schedules` | cron schedules (3) | DBOS `WorkflowSchedule` |
| `@vercel/oidc`, `@vercel/sdk` | Vercel auth and project setup (8) | not needed; our own API keys and JWTs (`pyjwt`) |
| AI Gateway | default model access (31) | your `ai-python` fork: Anthropic, OpenAI, OpenRouter, and Ollama or vLLM through OpenAI-compatible URLs |
| Nitro, Rolldown | HTTP host and bundling | **FastAPI** on uvicorn; `importlib` loads `agent/` |
| Vercel deploy | hosting | Docker Compose: app, Postgres, optional MinIO and Jaeger |

## Every eve feature, in Python

Phase numbers are order of work, not scope: all of it gets built.

| eve feature | Phase | Python plan |
|---|---|---|
| `agent/` layout: `instructions.md`, `agent.ts`, tools, skills | 1 | same layout; `agent.py`; tools are typed async functions; `SKILL.md` unchanged |
| Sessions, turns, steps, crash recovery | 1 | DBOS workflow per session, step per model call plus its tools; eve's recovery rules |
| Default harness: model loop, retries, stop rules, tool repair, budgets | 1 | your `ai-python` fork (24 of 27 parity items done) |
| Human-in-the-loop: approvals, questions | 1 | `recv` on an answer topic; eve's approval rules |
| Steering vs queue, idempotency keys | 1 | DBOS messages; keys in Postgres |
| Session event protocol, HTTP routes, streaming | 1 | port the wire format exactly, so eve's TS client and web chat work unchanged |
| `eve` web channel and frontends (React, Vue, Svelte, Solid, Next, …) | 1 | keep eve's published TS client packages; they talk to our HTTP API |
| State (`defineState`), session context, hooks | 1 | port |
| Built-in tools: bash, read, write, edit, glob, grep, web fetch, web search | 2 | port; sandbox port backed by Docker |
| Sandbox: host, Docker, custom providers | 2 | port the provider interface; Docker and host first |
| Connections: MCP and OpenAPI, with hidden tokens | 2 | fork's MCP client; OpenAPI tools; OAuth with `authlib` |
| Compaction, context control | 2 | fork's `compact`, eve's rules |
| Memory (file and custom providers) | 2 | port; disk or MinIO |
| Subagents, remote agents | 2 | child workflows; HTTP for remote agents |
| Schedules, dynamic schedules | 2 | DBOS `WorkflowSchedule` |
| Workflow tools, background tasks | 2 | DBOS child workflows and `Queue` |
| Auth and route protection, multi-tenant | 2 | FastAPI dependencies, JWT |
| Observability | 2 | OpenTelemetry with eve's attribute names |
| Channels: Telegram, Slack, Discord, Teams | 3 | port each adapter; their APIs are third-party but free |
| Channels: iMessage (Photon, Linq), Twilio SMS/WhatsApp | 3 | port; third-party services |
| WhatsApp direct | 3 | new adapter on Meta's Cloud API (the on-prem API ended 2025-10-23) |
| Channels: GitHub, Linear, A2A, MCP server, custom, Recall meetings | 3 | port |
| Evals: cases, judge, assertions, CI, tool stubs | 3 | port, on `pytest` |
| Code mode (the model writes one program that calls tools) | 3 | the model writes Python, run in the sandbox |
| Self-modification, custom skills, self-improvement | 3 | port |
| Extensions and portable bundles | 3 | Python packages with entry points; a wheel or Docker image |
| ACP and UCP protocols | 3 | port |
| Dev CLI (`init`, `dev`, `eval`) | 3 | small `typer` CLI; the TUI comes last |
| Vercel Board channel, Vercel deploy | n/a | Vercel products; nothing to port |

## Repo layout

```text
eve-python/
  upstream-eve/        vercel/eve, pinned (reference only)
  packages/evepy/      the framework (src/evepy/...)
  examples/weather/    an agent/ directory that runs end to end
  docker-compose.yml   app, Postgres, Jaeger
  docs/plan.md         this plan, with a progress table per feature
  spike/               the durability spikes
```

Each ported module records the upstream commit it matches. eve's tests are
the spec: `harness/__golden__`, `*.integration.test.ts` and the actor
simulation tests.

## Phase 1, done when

- `examples/weather` runs with `evepy dev` on SQLite and with Docker Compose
  on Postgres.
- eve's own web chat template talks to it unchanged: streaming, tool calls,
  approvals, steering.
- `kill -9` during a turn resumes it from the last step.
- No Vercel package anywhere in the dependency tree.

## Open questions

1. DBOS as the engine, or Temporal if you'd rather run a server?
2. Python package name (`eve` is taken on PyPI): `evepy`?
3. Which models first: Anthropic or OpenAI keys, or local through Ollama?
