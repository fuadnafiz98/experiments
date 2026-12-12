"""Load an agent from its directory, following eve's path rules.

Port of the discovery rules in `docs/reference/agent-files.md` for the
slots phase 1 needs (roadmap 1.15 covers the rest):

```text
agent/
  instructions.md        required: the system prompt (or instructions/ with *.md, in name order)
  agent.py               optional: MODEL, NAME, MAX_STEPS, IDEMPOTENT
  tools/<name>.py        one tool per file, named by its path
```

A tool file defines a function with the file's name. A plain function is
wrapped with `@ai.tool`; one already decorated keeps its settings (for
example `@ai.tool(require_approval=True)`). Files named `test_*` or
`*_test.py` and `__init__.py` are skipped, as eve skips `*.test.*`.

Models are named `provider:model`. A name without a provider is refused:
the fork routes such names to Vercel's AI Gateway, which eve-python never
uses. `ollama:<model>` uses Ollama's OpenAI-compatible endpoint
(`OLLAMA_BASE_URL`, default `http://localhost:11434/v1`).
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import ai

from eve_python.agent.spec import Agent


class AgentLoadError(Exception):
    pass


def resolve_model(name: str) -> Any:
    provider, sep, model_id = name.partition(":")
    if not sep or not model_id:
        raise AgentLoadError(
            f"Model {name!r} has no provider. Write it as provider:model, for example "
            "anthropic:<model>, openai:<model> or ollama:<model>."
        )
    if provider == "ollama":
        base = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434/v1")
        p = ai.get_provider(
            "openai", base_url=base, api_key=os.environ.get("OLLAMA_API_KEY", "ollama")
        )
        return ai.Model(id=model_id, provider=p)
    if provider in ("gateway", "ai_gateway", "vercel"):
        raise AgentLoadError("eve-python does not use Vercel's AI Gateway.")
    return ai.get_model(name)


def _import(path: Path, name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise AgentLoadError(f"cannot import {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def load_agent(directory: str | os.PathLike[str], *, model: Any = None) -> Agent:
    """Build an `Agent` from `directory`. `model` overrides the configured one
    (tests and the scripted model)."""
    root = Path(directory)
    if (root / "agent").is_dir():
        root = root / "agent"
    instructions = _instructions(root)
    config: ModuleType | None = None
    if (root / "agent.py").exists():
        config = _import(root / "agent.py", f"eve_agent_{abs(hash(root))}.agent")
    name = getattr(config, "NAME", None) or root.resolve().parent.name
    model_id = getattr(model, "id", None)
    if model is None:
        configured = getattr(config, "MODEL", None) or os.environ.get("EVE_MODEL")
        if configured is None:
            raise AgentLoadError(
                f"No model: set MODEL in {root / 'agent.py'} or the EVE_MODEL environment variable."
            )
        model_id = configured if isinstance(configured, str) else getattr(configured, "id", None)
        model = (
            (lambda m=configured: resolve_model(m)) if isinstance(configured, str) else configured
        )
    tools = _tools(root / "tools", f"eve_agent_{abs(hash(root))}.tools")
    return Agent(
        name=name,
        instructions=instructions,
        model=model,
        tools=tools,
        idempotent=frozenset(getattr(config, "IDEMPOTENT", ())),
        max_steps=int(getattr(config, "MAX_STEPS", 50)),
        root=str(root.resolve()),
        model_id=model_id,
    )


def _instructions(root: Path) -> str:
    if (root / "instructions.md").exists():
        return (root / "instructions.md").read_text().strip()
    folder = root / "instructions"
    if folder.is_dir():
        parts = [p.read_text().strip() for p in sorted(folder.glob("*.md"))]
        if parts:
            return "\n\n".join(parts)
    raise AgentLoadError(f"{root}: an agent needs instructions.md or instructions/")


def _tools(folder: Path, package: str) -> list[ai.AgentTool]:
    if not folder.is_dir():
        return []
    out = []
    for path in sorted(folder.glob("*.py")):
        stem = path.stem
        if stem == "__init__" or stem.startswith("test_") or stem.endswith("_test"):
            continue
        module = _import(path, f"{package}.{stem}")
        fn = getattr(module, stem, None)
        if fn is None:
            raise AgentLoadError(f"{path}: define a function named {stem}")
        tool = fn if isinstance(fn, ai.AgentTool) else ai.tool(fn)
        if tool.name != stem:
            raise AgentLoadError(f"{path}: the tool is named {tool.name!r}; it must be {stem!r}")
        out.append(tool)
    return out
