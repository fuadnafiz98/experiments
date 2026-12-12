# Durable workflow engines for eve-python

Written 2026-12-12. Licences were read from each project's `LICENSE` file.
SDK versions and dates come from PyPI. SDK capabilities were checked by
reading the installed or downloaded packages. "Fit" is my judgement.

## What eve needs from an engine

An eve session is a long-lived conversation. It needs:

1. **One writer per session.** Messages to the same session are handled in
   order.
2. **Outside input while running.** Approvals, answers, and new messages
   that steer the turn in progress.
3. **Cheap idle.** A session can wait days for a reply without holding a
   worker or a thread.
4. **Live streaming** of tokens and events to clients.
5. **Cancellation** of a running model call.
6. **Child work:** subagents, background tasks, schedules.
7. **Self-hostable** and actively maintained, with a solid Python SDK.

## Short list

| Engine | Licence | Runs as | Python SDK | Fit for eve |
|---|---|---|---|---|
| **Temporal** | MIT | server and a database (Postgres, MySQL, Cassandra; SQLite in dev) | `temporalio` 1.38.0, 2026-12-09, since 2022 | Most mature. Signals and updates for input, child workflows, schedules, versioning and a UI. **No streaming**, history limits per workflow, and deterministic workflow code. |
| **Restate** | BSL 1.1: free for any production self-hosting of your own services; you may not resell it as a public Restate platform | one Rust binary with its own log storage | `restate-sdk` 1.6.0, 2026-12-09 | **Closest match to eve's model.** A Virtual Object is a keyed single-writer actor with its own state: one object per session. Exclusive handlers run turns; shared handlers take input while a turn runs. Awakeables and durable promises cover approvals. Invocations suspend while they wait. Cancellation is built in. No streaming. |
| **Hatchet** | MIT | server and Postgres | `hatchet-sdk` 2.0.3, 2026-12-12 | Best MIT alternative to Temporal. Durable tasks with `wait_for` events and durable sleep. **Built-in streaming** (`put_stream`). Durable eviction frees the worker slot while a task waits. Concurrency keys give one run per session. Child runs, cron and cancellation. Younger than Temporal. |
| **DBOS** | MIT | a library on Postgres or SQLite; no server | `dbos` 3.7.0, 2026-12-11 | Lightest to run, and has **built-in streams**. But a waiting workflow holds a thread unless you use `suspend=True`, which is an Enterprise feature. There is no continue-as-new. Our spike passes on it. |

## Also checked, not recommended for eve

| Engine | Licence | Why not |
|---|---|---|
| Absurd (Earendil) | Apache 2.0 | Postgres-only and elegant, but young: `absurd-sdk` 0.5.1 has 5 releases since 2026-03 |
| Resonate | Apache 2.0 | Last SDK release 2026-09-03 (0.8.1); smaller ecosystem |
| Conductor OSS | Apache 2.0 | JSON workflow definitions on a JVM server; built for service orchestration, not code-first agent loops |
| Cadence | Apache 2.0 | Temporal's predecessor; no maintained Python SDK |
| Inngest | SSPL 1.0 | Restrictive licence; Python SDK still 0.5 |
| Golem | BSL 1.1 | WebAssembly component runtime; Python support is indirect |
| LittleHorse | AGPL 3.0 | Copyleft licence; microservice orchestration focus |
| Rivet | Apache 2.0 | Actors with workflows, but TypeScript-first |
| Prefect, Flyte, Dagster, ZenML | Apache 2.0 | Pipeline and data orchestration, not per-session actors |
| AgentField | Apache 2.0 (its own claim, not checked) | Young agent control plane; only vendor-written comparisons |

Pydantic AI is not an engine, but it runs durable agents on Temporal,
DBOS, Prefect, Restate, Hatchet, Absurd and others. Its integrations are a
useful reference for how each engine wraps an agent loop.

## Recommendation

- **Restate is the best fit for eve's model.** One Virtual Object per
  session gives us the single writer, the session state, suspended waits
  and cancellation that eve builds by hand. It is the least custom code of
  any option. The trade-offs are a BSL licence (fine for self-hosting) and
  no built-in streaming.
- **Temporal is the safest choice:** the most mature engine with the best
  operations story, but it needs more of our own code for streaming and
  for long histories.
- **Hatchet is the best MIT option if streaming matters most,** because it
  is the only server-based engine here with streaming built in.
- **DBOS stays the zero-infrastructure option,** with the thread-per-wait
  limit noted above.

Before committing to one engine, run the existing spike (a turn waits for
approval, gets `kill -9`, then resumes) on Temporal, Restate and Hatchet,
and add a steering case: a new message cancels the model call in progress.
