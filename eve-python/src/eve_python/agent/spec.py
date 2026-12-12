"""The authoring API for an agent: instructions, a model, and tools.

This is the minimal phase-1 shape. The full loader (`agent/` directory,
`instructions.md`, `tools/`, `define_state`, hooks) is roadmap item 1.15;
it will build an `Agent` from files.

Tools are the ai-python fork's `@ai.tool` functions. eve's two opt-in
additions from plan v4, decision 4: `idempotent` tools may be run again
after a crash left their outcome unknown; others are settled as failed
with the `outcome-unknown` code (docs/design/crash-matrix.md).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence
from typing import Any

import ai


@dataclasses.dataclass
class Agent:
    name: str
    instructions: str
    #: An `ai.Model`, or a zero-argument factory returning one.
    model: ai.Model | Callable[[], Any]
    tools: Sequence[ai.AgentTool] = ()
    #: Tool names that may run again when a crash left their outcome unknown.
    idempotent: frozenset[str] = frozenset()
    #: Model-call retries before the first output (transport errors).
    max_retries: int = 2
    #: Upper bound on model steps in one turn.
    max_steps: int = 50
    #: The `agent/` directory it was loaded from, when loaded from files.
    root: str | None = None
    #: The configured model id ("provider:model"), when known.
    model_id: str | None = None

    def resolve_model(self) -> Any:
        m = self.model
        return m() if callable(m) and not isinstance(m, ai.Model) else m

    def tool(self, name: str) -> ai.AgentTool | None:
        for t in self.tools:
            if t.name == name:
                return t
        return None
