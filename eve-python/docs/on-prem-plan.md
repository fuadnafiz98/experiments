# Minimal Python port of eve for on-prem

Written 2026-12-12. Goal: eve's agent features in Python, running on our own
machines with open-source tools only: no Vercel, no LangChain. Reference is
eve 1.11.0 (`upstream-eve/`, `e73aa67`). This replaces the Workflow SDK
direction in [feasibility.md](feasibility.md) for this goal.

## What changed since the feasibility study

| Finding | Source | Effect |
|---|---|---|
| eve's own non-Workflow host, `FencedActor`, needs only a 5-method compare-and-swap key-value store (`get`, `cas`, `delete`, `deletePrefix`, `list`) plus an alarm scan | `hosts/fenced/storage.ts`, `fenced-actor.ts` (3,600 lines) | We don't need the Vercel Workflow SDK. Its Python version has no multi-node world except Vercel's. |
| celld is discontinued. Its source was removed on 2026-12-10, and Durable Object clustering moved into workerd | denoland/celld `b94635d` | Target **workerd**, not celld |
| workerd has an experimental cluster mode: Durable Objects spread across instances, shared state in an S3-compatible, GCS or Azure bucket | `workerd.capnp` `ClusterConfig`; in release `v1.20261210.1`; needs `--experimental`; sample in `samples/kubernetes` | On-prem Durable Objects are possible with MinIO or RustFS, but the feature is about 2 weeks old |
| Python on workerd runs in Pyodide (WebAssembly). workerd downloads the Pyodide bundle from Cloudflare's CDN at startup; `--pyodide-bundle-disk-cache-dir` keeps it on disk | ran `workerd` 2026-12-10 here; the download host is blocked in this sandbox, so a Python worker was not run | Works offline only after a cached download. No threads, no subprocesses, no raw sockets, so no local sandbox from inside a worker |
| eve's iMessage channels go through Photon or Linq, both paid hosted services | `docs/channels/photon`, `docs/channels/linq` | iMessage on-prem needs a Mac running BlueBubbles (open source), via a new adapter |
| WhatsApp's On-Premises API was sunset on 2025-10-23; Meta's Cloud API is the only official route | Meta's sunset page | WhatsApp traffic always goes through Meta. Unofficial clients (Baileys, whatsmeow) break WhatsApp's terms and risk bans |

No messaging platform can be fully on-prem: Telegram, WhatsApp and iMessage
messages pass through their owners' servers. What we can keep on our own
machines is the agent, its state, its models and its sandbox.

## Architecture

```text
 Telegram   WhatsApp Cloud API   BlueBubbles (Mac)   eve web chat (TS client)
     \            |                   |                     /
      +---------- channel adapters (webhooks in, replies out) -+
                               |
                      eve session protocol (HTTP + SSE)
                               |
                 evepy core: kernel, harness, approvals,
                 steering, compaction, state, tools, MCP
                  |              |                 |
           host port        model port        sandbox port
       SQLite / Postgres   ai-python fork:    Docker container
       or a workerd        Ollama, vLLM,      per session
       Durable Object      llama.cpp, or
                           any OpenAI-compatible API
```

One session is one actor. The core never talks to storage directly. It
goes through eve's two host contracts:

- **Storage:** `get`, `cas`, `delete`, `delete_prefix`, `list`, ported as-is
  from `SessionStorage`.
- **Wake-ups:** run due alarms (`scan_due_alarms`), for parked turns and
  schedules.

That gives three hosts from one core:

| Host | Use | When |
|---|---|---|
| SQLite in a CPython process (uvicorn) | dev and single node | milestone 1 |
| Postgres (`cas` as a versioned `UPDATE … WHERE version = $1`) | several nodes behind a load balancer | milestone 2 |
| Python Durable Object on workerd, cluster mode on MinIO or RustFS | workerd-native deployment | after cluster mode and Python workers are proven together |

I recommend building on plain CPython first and treating workerd as a later
host. Pyodide limits (no subprocess, Pyodide-built packages only) and a
2-week-old experimental cluster mode are too much risk for the base layer.
Because the core only knows the storage contract, the workerd host can be
added later without changing the core.

## What to port (minimal valuable set)

Line counts are eve's non-test TypeScript, the reference to read, not the
size of the Python result. Where your `ai-python` fork already does the
job, we reuse it.

| # | Feature | eve source (lines) | Python plan |
|---|---|---|---|
| 1 | `agent/` authoring: `instructions.md`, `agent.py`, `tools/*.py`, `skills/*/SKILL.md` | `definitions/authoring` 1.9k, `discover` 4.4k | `importlib` discovery; tools are typed async functions, as in your fork |
| 2 | Sessions, turns, steps; crash-safe actor with lease and fencing | `kernel` 1.0k, `execution/core` 2.5k, `hosts/fenced` 3.6k | port closely: this is eve's real value |
| 3 | Agent loop: retries, stop conditions, repair, strict schemas, budget | `execution/model-port` 5.9k, `tool-port` 2.0k | mostly **already in your fork** (PRs 4–19) |
| 4 | Approvals and questions, parked until answered | `harness/hitl` 2.0k, `execution/hitl` 1.3k, `approval` 0.5k | port; park the turn in storage, resume on `answer` |
| 5 | Steering vs queue, delivery idempotency keys | `harness` 7.8k (part), `channel/delivery*` | port |
| 6 | Compaction | `execution/compaction` 2.1k | reuse fork's `ai.agents.compact`, port eve's handoff rules |
| 7 | Session event protocol and HTTP routes | `protocol` 6.4k, `channel` 8.1k (part) | port the wire format exactly, so eve's web chat works unchanged |
| 8 | Sandbox tools: `bash`, `read_file`, `write_file`, `edit_file` | `sandbox/runtime` 7.9k (part), `tools` 5.4k (part) | Docker container per session; fork's `Sandbox` protocol |
| 9 | MCP connections | `connections` 3.8k | reuse fork's MCP client |
| 10 | Telegram channel | `channels/telegram` 2.3k | port; Bot API over `httpx` |

The reference for milestones 1–3 is about 45k lines of TypeScript, some of
which the fork already covers. My rough guess for the Python result is
15–20k lines. That is a guess, not a measurement.

**Later:** WhatsApp (Cloud API, new adapter), iMessage (BlueBubbles, new
adapter), schedules (`schedules` 2.6k, on alarms), subagents, Postgres host,
workerd host, evals, OpenTelemetry to Jaeger or Langfuse.

**Not ported:** CLI and TUI, setup, Nitro and Rolldown bundling,
framework adapters, Vercel Connect, AI Gateway OAuth, Vercel Blob,
self-modification, backward-compatibility code, Slack, Teams, GitHub and
Linear channels.

## Milestones

1. **One agent, one node.** `agent/` discovery, the actor on SQLite, the
   turn loop on the fork with a local model through Ollama, approvals,
   steering, eve's event stream over HTTP. Done when eve's web chat
   template talks to it unchanged, and when killing the process during a
   turn resumes from the last step.
2. **Usable on-prem.** Docker sandbox tools, MCP, compaction, Telegram,
   Postgres host.
3. **Reach.** WhatsApp Cloud API, iMessage through BlueBubbles, schedules,
   subagents.
4. **workerd host.** A Python Durable Object host on workerd cluster mode
   with MinIO, once a spike shows Python workers, Durable Objects and
   cluster mode work together.

eve's tests are the specification: `harness/__golden__`,
`hosts/fenced/*.dst.test.ts` (simulation tests for the actor) and the
`*.integration.test.ts` files for each ported module.

## Open questions

1. Is Postgres acceptable as the multi-node store, with workerd later? Or
   must workerd be the runtime from the start?
2. Which models: Ollama, vLLM, or a hosted OpenAI-compatible API?
3. Is WhatsApp through Meta's Cloud API acceptable, given that the
   on-prem API no longer exists?
4. Is a Mac running BlueBubbles acceptable for iMessage?
5. Python package name (`eve` is taken on PyPI): `evepy`?
