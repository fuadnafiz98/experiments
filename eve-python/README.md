# eve-python

A feasibility study for porting [eve](https://github.com/vercel/eve), Vercel's
filesystem-first framework for durable AI agents, from TypeScript to Python.

- Findings, numbers and options: [docs/feasibility.md](docs/feasibility.md)
- The plan (v4): every eve feature in Python, with no Vercel, on a fenced session actor on Postgres: [docs/plan.md](docs/plan.md)
- Design documents: [storage](docs/design/storage.md), [actor runtime](docs/design/actor-runtime.md), [delivery guarantees and crash matrix](docs/design/crash-matrix.md), [streaming and HTTP API](docs/design/streaming-and-api.md)
- Durable engine benchmark (Temporal, Restate, DBOS, Hatchet, an eve-style Postgres actor) and what Vercel runs under eve: [bench/](bench/)
- Upstream eve, pinned: `upstream-eve/` (submodule, vercel/eve `e73aa67`, eve 1.11.0)
- Spikes (`spike/`): one eve-shaped turn with a durable approval wait, on
  DBOS (`dbos_turn.py`, the engine chosen in plan v1) and on Vercel's Python Workflow
  SDK (`agent_turn.py`, kept for comparison)

```sh
git submodule update --init eve-python/upstream-eve
cd eve-python && uv sync
uv run python -m spike.dbos_turn start               # waits for approval, then kill -9 itself
uv run python -m spike.dbos_turn approve <workflow>  # a new process resumes the turn and finishes it
```
