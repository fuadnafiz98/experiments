# eve-python

A feasibility study for porting [eve](https://github.com/vercel/eve), Vercel's
filesystem-first framework for durable AI agents, from TypeScript to Python.

- Findings, numbers and options: [docs/feasibility.md](docs/feasibility.md)
- Plan for an on-prem, open-source-only port (workerd, no Vercel): [docs/on-prem-plan.md](docs/on-prem-plan.md)
- Upstream eve, pinned: `upstream-eve/` (submodule, vercel/eve `e73aa67`, eve 1.11.0)
- Spike: one eve-shaped turn with a durable approval wait on the Python
  Workflow SDK (`spike/`)

```sh
git submodule update --init eve-python/upstream-eve
cd eve-python && uv sync
export WORKFLOW_TARGET_WORLD=local
uv run python -m spike.run start              # runs until the approval wait, then exits
uv run python -m spike.run approve <run_id>   # a new process resumes the run and finishes it
```
