"""The types tool executors and labels use.

The parts of ``tools/definition.ts`` (upstream-eve/packages/eve/src) the tool-execution layer
reads: ``ToolExecuteOptions`` and the label shape. eve-python authors tools with ``ai.tool``
(see ``tools/ai_python.py``), so eve's ``defineTool`` authoring API is not ported.
"""

from __future__ import annotations

from collections.abc import AsyncIterable, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, TypedDict

from eve_python.shared.abort import AbortSignal


@dataclass
class ToolExecuteOptions:
    """What a tool's ``execute`` receives beside its input (``ToolExecuteOptions``)."""

    tool_call_id: str
    abort_signal: AbortSignal | None = None
    messages: Sequence[dict[str, Any]] = ()
    ctx: Any = None
    allow_task_promotion: bool = False
    #: ``{"responder": SessionAuthContext}`` when a person approved the call.
    approval: dict[str, Any] | None = None
    #: eve's ``Symbol.for("eve.skill-load-provenance")`` slot, set by the skill loader.
    skill_load_provenance: Any = field(default=None, repr=False)


type ToolExecuteFn = Callable[
    [Any, ToolExecuteOptions], Awaitable[Any] | AsyncIterable[Any] | Any
]


class InternalToolLabelDefinition(TypedDict, total=False):
    """Presentation labels: each takes the input (and output) and returns label text."""

    start: Callable[[Any], str]
    delta: Callable[[Any, Any], str]
    complete: Callable[[Any, Any], str]
