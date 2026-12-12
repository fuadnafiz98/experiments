"""The tool definition the harness executes.

Port of ``harness/execute-tool.ts`` (upstream-eve/packages/eve/src). eve's
``HarnessToolDefinition`` is an object literal of fields and callbacks; here it is a dataclass
with the same fields in snake_case. ``tools/ai_python.py`` builds one from an ``ai.AgentTool``.

- ``input_schema``: a ``ToolSchema``, a plain JSON Schema dict, a pydantic model class, or a
  ``ModelSchema`` (see ``tools/schema.py``).
- ``execute(input, options)``: sync or async, or an async generator for streaming progress.
- ``approval``: a policy function or an ``ApprovalConfiguration`` (``approval/definition.py``).
- ``to_model_output(output, context)``: sync or async; returns a model output dict.
- ``label``: ``{"start", "delta", "complete"}`` callables, or ``False`` to hide the call.
- ``behavior``: eve's ``PreparedToolBehavior`` dict (``{"handling": {...}}``).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal


@dataclass(frozen=True)
class HarnessToolDefinition:
    name: str
    description: str
    input_schema: Any
    execute: Callable[..., Any] | None = None
    approval: Any = None
    to_model_output: Callable[..., Any] | None = None
    output_schema: Any = None
    version: str | None = None
    workflow_id: str | None = None
    workflow_program: dict[str, Any] | None = None
    ends_turn: Any = None
    label: Any = None
    behavior: dict[str, Any] | None = None
    deferred: bool | None = None
    agent_approval_included: bool | None = None
    available_in_subagents: bool | None = None
    execute_input: Callable[[Any], Any] | None = None
    framework_tool: bool | None = None
    framework_action: Literal["task-cancel", "task-wait"] | None = None
    interaction_only: bool | None = None
    promotes_to_task: bool | None = None
    prewarm: Callable[..., Any] | None = None
    prewarm_key: str | None = None
    root_only: bool | None = None
    #: eve-python: the tool may run again after a crash left its outcome unknown.
    idempotent: bool = False
