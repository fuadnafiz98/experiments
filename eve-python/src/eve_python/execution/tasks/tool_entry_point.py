"""How a tool definition enters the runtime: executed inline, started as a task, or served.

Port of ``execution/tasks/tool-entry-point.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import Any, Literal

from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.harness.types import HarnessToolLookup

type WorkflowToolEntryPoint = Literal["execute", "start", "serve"] | str


def _field(definition: Any, name: str, camel: str) -> Any:
    if definition is None:
        return None
    if isinstance(definition, Mapping):
        return definition.get(camel)
    return getattr(definition, name, None)


def entry_point_of(definition: Any) -> WorkflowToolEntryPoint:
    target = _dispatch_target_of(definition)
    if target is None:
        return "execute"
    if target.get("kind") == "workflow-tool-call":
        return str(target["entryPoint"])
    return "serve"


def is_task_tool(definition: Any) -> bool:
    return _field(definition, "framework_action", "frameworkAction") in ("task-wait", "task-cancel")


def is_workflow_tool(definition: Any) -> bool:
    return _field(definition, "workflow_id", "workflowId") is not None or is_task_tool(definition)


def starts_tasks(definition: Any) -> bool:
    return entry_point_of(definition) != "execute"


def is_agent_tool(definition: Any) -> bool:
    target = _dispatch_target_of(definition)
    return target is not None and target.get("kind") != "workflow-tool-call"


def is_program_tool(definition: Any) -> bool:
    program = _field(definition, "workflow_program", "workflowProgram")
    return isinstance(program, Mapping) and program.get("tools") is True


def without_model_output(definition: HarnessToolDefinition) -> HarnessToolDefinition:
    if definition.to_model_output is None:
        return definition
    return dataclasses.replace(definition, to_model_output=None)


class _OwnOutputs:
    def __init__(self, tools: HarnessToolLookup) -> None:
        self._tools = tools

    def get(self, name: str, /) -> Any:
        definition = self._tools.get(name)
        return None if definition is None else without_model_output(definition)


def with_own_outputs(tools: HarnessToolLookup) -> HarnessToolLookup:
    return _OwnOutputs(tools)


def _dispatch_target_of(definition: Any) -> Mapping[str, Any] | None:
    behavior = _field(definition, "behavior", "behavior")
    handling = behavior.get("handling") if isinstance(behavior, Mapping) else None
    if not isinstance(handling, Mapping) or handling.get("kind") != "dispatch":
        return None
    target = handling.get("target")
    return target if isinstance(target, Mapping) else None
