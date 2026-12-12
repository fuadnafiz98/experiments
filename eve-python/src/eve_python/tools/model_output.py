"""What ``toModelOutput`` returns and receives.

Port of ``tools/model-output.ts`` (upstream-eve/packages/eve/src). A model output is JSON:
``{"type": "text" | "error-text" | "json" | "content", "value": ...}``. The context a tool's
``to_model_output`` receives is a ``ToolModelOutputContext`` object.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

type ToolModelOutput = dict[str, Any]
type ToolModelOutputPart = dict[str, Any]


def default_tool_model_output(output: Any) -> ToolModelOutput:
    if isinstance(output, str):
        return {"type": "text", "value": output}
    return {"type": "json", "value": output}


@dataclass(frozen=True)
class ToolModelOutputContext:
    call_id: str
    tool_name: str
    get_sandbox: Callable[[], Awaitable[Any]]
    default_model_output: Callable[[Any], ToolModelOutput] = default_tool_model_output
    #: eve's ``WARN_ONCE`` symbol member.
    warn_once: Callable[[str, str, dict[str, Any] | None], None] | None = field(
        default=None, repr=False
    )
    #: eve's ``CALL_SANDBOX`` symbol member.
    call_sandbox: Callable[[], Awaitable[Any]] | None = field(default=None, repr=False)


async def get_call_sandbox(context: ToolModelOutputContext) -> Any:
    reader = context.call_sandbox
    return await (context.get_sandbox() if reader is None else reader())
