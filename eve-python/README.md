# eve-python

A Python port of [eve](https://github.com/vercel/eve), Vercel's framework for
durable AI agents, with no Vercel services. Each conversation is a fenced
actor on Postgres (or SQLite for development), and the HTTP API speaks eve's
stream protocol v27, so eve's own TypeScript client works against it unchanged.

Status: phase 1. Working today:

- eve's own conversation logic ported to Python (kernel, session machine, model step on
  ai-python, tools and approvals, `run_core_step`), driven by the actor;
- an `agent/` folder with `instructions.md`, `agent.py` and Python tools in `tools/`;
- durable sessions with crash recovery, approvals, steering, cancel and token streaming;
- Postgres and SQLite stores; any `provider:model` through the ai-python fork, including Ollama;
- `eve-python dev | start | migrate | info`.

```sh
git submodule update --init eve-python/vendor/ai-python
cd eve-python && uv sync
EVE_MODEL=scripted uv run eve-python dev examples/weather          # no API key needed
EVE_MODEL=openai:<model> uv run eve-python dev examples/weather    # a real model
```

Documents:

- The plan (v4, with amendments): [docs/plan.md](docs/plan.md)
- Porting conventions: [docs/design/porting-conventions.md](docs/design/porting-conventions.md)
- Phase 1 review and status: [docs/review/phase1-review.md](docs/review/phase1-review.md)
- Design: [storage](docs/design/storage.md), [actor runtime](docs/design/actor-runtime.md), [crash matrix](docs/design/crash-matrix.md), [streaming and HTTP API](docs/design/streaming-and-api.md), [HTTP contract](docs/design/http-contract.md)
- Feasibility study: [docs/feasibility.md](docs/feasibility.md)
- Durable engine benchmark and what Vercel runs under eve: [bench/](bench/)
- Upstream eve, pinned: `upstream-eve/` (submodule, eve 1.11.0)

Tests: `uv run pytest -q tests` (Postgres tests use `EVE_TEST_PG`). Set
`EVE_CLIENT_MODULE` to eve's `dist/src/client/index.js` to also run eve's
TypeScript client against the server (`tests/client/`: approvals, steering,
cancel, reconnect and a server kill).
