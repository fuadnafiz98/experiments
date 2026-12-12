# eve vs eve-python, head to head

> **Status:** stopped before the re-run on the new core. The eve-python numbers in `results/` were measured on the old slice engine (commit `a3bc162` plus work in progress), not on eve's ported core (`c54334b` and later). Re-run with `bench/compare/run.sh` before relying on them.

A repeatable comparison of eve (Vercel's TypeScript agent framework, 1.11.0) and eve-python on the same machine, with the same agent, the same scripted model, the same client and the same workload. It measures latency, per-step overhead, throughput, approvals, cancel, steering, reconnect, crash recovery and stream correctness.

Both servers run self-hosted with no Vercel services, no provider calls and no API keys.

## Re-run

```bash
bench/compare/run.sh             # every config and scenario, about 50 minutes
bench/compare/run.sh --quick     # fewer trials, about 20 minutes
bench/compare/run.sh --configs eve-sqlite,eve-python-sqlite --scenarios latency,throughput
```

`run.sh` downloads Node 26 into `bench/compare/.scratch/` if needed, runs `npm ci` for the eve app and the driver, runs `uv sync` for eve-python, starts the `pg` Docker container, then runs the driver for every config. It writes:

- `results/<config>.json`: raw results with every percentile and per-trial crash rows;
- `results/tables.md`: the tables below, generated from the JSON;
- `results/python-checker.json`: eve-python's port of the stream checker over the same streams;
- `.scratch/streams/<config>/*.ndjson`: every recorded session stream (not committed);
- `.scratch/*.server.log`: server output.

Scenarios: `latency steps approval cancel steer reconnect throughput crash checker`. Configs: `eve-sqlite eve-python-sqlite eve-postgres eve-python-postgres`.

eve-python is started only through `eve_python.cli.main` and its model hook `_model_override` (see `eve-python-app/serve.py`), so the comparison keeps working while the core is rewritten. If the CLI changes, that file is the only one to update. `check_streams.py` imports eve-python's checker port and skips itself if that import breaks.

## Setup

| | eve | eve-python |
|---|---|---|
| Version | eve 1.11.0 from npm, Node 26.15.0 | working tree at commit `a3bc162` with the in-progress core changes (103 changed files under `src/` at run time), Python 3.13.18 |
| SQLite mode | `eve build`, then `eve start` (production server). Default local Workflow world, stored in `.eve/.workflow-data/world.db` | `eve-python dev` (uvicorn, `.eve-python/dev.db`). eve-python has no separate production mode for SQLite; `dev` runs the same code without reload |
| Postgres mode | `eve build` with `experimental.workflow.world: "@workflow/world-postgres"` (5.6.2, the Workflow release eve 1.11 bundles), then `eve start` | `eve-python start` |
| Processes | 2 (the `eve start` CLI and the Nitro server it runs) | 1 |
| Auth | a bearer-token `AuthFn` in `agent/channels/eve.ts`, same token | `EVE_API_TOKEN`, same token |
| Agent | `eve-app/agent/`: same instructions, `get_weather`, `approve_action` (approval `always()`), `slow_lookup` (2 s) | `eve-python-app/agent/`: the same three tools; `approve_action` has `require_approval=True` |
| Model | `eve-app/agent/lib/directive-model.ts`, a local `LanguageModelV4` object | `eve-python-app/directive_model.py`, a local `ModelLike` |
| Postgres | Postgres 16.16 in Docker (`pg`), same container for both | same |

Machine: 4 vCPU Intel Xeon at 2.1 GHz, 16 GB RAM, Linux. Driver, servers and Postgres share the machine.

### The scripted model

Neither framework's own scripted model could be used for both sides unchanged: eve's `createScriptedModel` lives in its test sources and is not published, and eve-python's `ScriptedModel` plays one global list of steps, which does not work with many concurrent sessions. So both sides use a small "directive" model, written twice with the same logic. It reads the latest user message, which carries the script for that turn:

```text
bench {"tools": 1, "tool": "get_weather", "tokens": 32, "delay_ms": 10}
```

Each model call counts the tool results after that message. While there are fewer than `tools`, it streams one tool call (input start, one input delta, input end, the call). Then it streams the answer as `tokens` text deltas (`w0 w1 ...`) with `delay_ms` after each. Every session is independent, so the same script runs at any concurrency. The TypeScript model is pull-based, like a provider's HTTP body: eve gets the next chunk only when it reads, and cancelling the stream stops it, as closing the Python async generator does.

### Client and workload

One driver (`driver/bench.ts`) runs every scenario against every config. All turns go through eve's own client (`eve/client` 1.11.0): `sessions.create`, `session.send`, `session.respond`, `session.cancel`, `delivery.stream()`, `session.stream()`. The reconnect and crash scenarios also read the NDJSON stream route directly, because they need exact line positions. Times are taken in the client with `performance.now()`.

Before measuring, each config gets 30 warm-up turns. Each config starts from empty storage (`.workflow-data` or `dev.db` deleted, Postgres schema or database dropped and recreated). Logging is left at each framework's default.

## Method

| Scenario | What it does |
|---|---|
| latency | 200 turns each: a text turn of 32 tokens on a new session (`sessions.create` with a message), a text turn and a tool turn on existing sessions (`send`), and 50 turns of 32 tokens × 10 ms. Records POST → first stream record, → first `content.delta`, → `turn.settled`. With zero model delay the turn time is framework overhead |
| steps | 30 turns each with k = 1, 5, 20 tool steps and a 1-token answer; the cost of one step is the slope of the median turn time over k |
| throughput | 1, 10, 50, 200 sessions, each sending tool turns (1 tool, 8 tokens, no delay) back to back for 20 s. Turns/s, turn latency, server CPU (sum over the process tree, so 100 % = one core) and RSS sampled every 250 ms |
| approval | 50 turns that call `approve_action`; after `turn.paused`, `respond` with approve; time to `call.started`, `call.settled`, `turn.settled` |
| cancel | 30 turns of 1000 tokens × 5 ms; after 20 deltas, `cancel({turnId})`; time until the model call settles and the turn settles, deltas after the cancel, whether the partial text is kept, whether the next turn works |
| steer | 20 trials each. During a 300-token answer (5 ms per token), and 300 ms into a 2 s tool in a 2-step turn: `send` with `turnPolicy: "steer"`. When it is consumed, when the new answer starts, whether it lands in the same turn |
| reconnect | 20 turns of 200 tokens × 5 ms; drop the stream after 10 deltas, reopen at the next unread line; compare everything the client got with the stored stream |
| crash | `kill -9` of the whole server process group, 500 ms into the 2 s tool, and after 50 of 400 streamed tokens (10 ms each); restart at once with the same storage; reconnect at the last read line and wait for the turn to settle (up to 400 s). 2 trials each. Counts tool-body runs from a log the tool writes |
| checker | every stream recorded in the run (638 sessions per config), checked with eve's stream contract checker (`protocol/session-events/checker` from the published package, with schema validation). The first violation in each session is reported separately, since later ones are often knock-on effects |

RESULTS_PLACEHOLDER
