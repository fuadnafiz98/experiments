"""Turning tool calls into runtime action requests and runtime results into tool-result parts.

Port of ``execution/tool-port/coordination.ts`` (upstream-eve/packages/eve/src).

eve marks a workflow tool action with a hidden symbol property; here the marked action is a
``dict`` subclass with a class attribute, so the action's JSON and equality stay the same.
"""

from __future__ import annotations

import copy
import inspect
from collections.abc import Mapping, Sequence, Set
from typing import Any

from eve_python.execution.tasks.tool_entry_point import starts_tasks
from eve_python.execution.tool_port.tool_model_output import (
    normalize_tool_model_output,
    tool_model_output_context,
)
from eve_python.harness.hitl.requests import read_hitl_state
from eve_python.harness.types import HarnessSession, HarnessToolLookup
from eve_python.protocol.catalog_tools import SKILL_ENTRY_NAME, SKILL_TOOL_NAME
from eve_python.shared.action_request_name import skill_target
from eve_python.shared.tool_call_input import resolve_tool_call_input_object

__all__ = [
    "assert_unique_coordination_call_ids",
    "create_runtime_action_request_from_tool_call",
    "forget_finished_runs",
    "is_runtime_workflow_tool_action",
    "mark_runtime_workflow_tool_action",
    "resolve_tool_call_input_object",
    "runtime_result_calls",
]


def assert_unique_coordination_call_ids(requests: Sequence[Mapping[str, Any]]) -> None:
    seen: set[str] = set()
    for request in requests:
        if request["callId"] in seen:
            raise Exception(
                f'Coordination batch contains duplicate callId "{request["callId"]}".'
            )
        seen.add(request["callId"])


def _workflow_tool_runs() -> Any:
    """``execution/core/workflow-tool-runs`` is ported with ``execution/core``; until then no
    blocking workflow tool runs exist."""
    try:
        from eve_python.execution.core import workflow_tool_runs  # type: ignore[import-not-found]
    except ImportError:
        return None
    return workflow_tool_runs


def forget_finished_runs(
    session: HarnessSession, results: Sequence[Mapping[str, Any]], turn_id: str
) -> dict[str, Any]:
    runs = _workflow_tool_runs()
    next: Any = session
    request_ids: list[str] = []
    for result in results:
        if result["kind"] != "tool-result" or runs is None:
            continue
        record = runs.find_blocking_workflow_tool_run(next.get("state"), result["callId"], turn_id)
        if record is None:
            continue
        for request_id, route in read_hitl_state(next.get("state"))["relays"].items():
            if route.get("runId") == record["address"]["runId"]:
                request_ids.append(request_id)
        next = runs.remove_blocking_workflow_tool_runs(next, turn_id, record["callId"])
    return {"requestIds": request_ids, "session": next}


async def runtime_result_calls(
    results: Sequence[Mapping[str, Any]],
    tools: HarnessToolLookup | None,
    ctx: Any,
    program_calls: Set[str] = frozenset(),
) -> list[dict[str, Any]]:
    settled: list[dict[str, Any]] = []
    for result in results:
        kind = result.get("kind")
        if kind == "load-skill-result":
            settled.append(
                {
                    "part": _tool_result(result, SKILL_TOOL_NAME, _to_tool_result_output(result)),
                    "result": result,
                }
            )
            continue
        if kind == "subagent-result":
            settled.append(
                {
                    "part": _tool_result(
                        result, result["subagentName"], _to_tool_result_output(result)
                    ),
                    "result": result,
                }
            )
            continue
        if kind == "tool-result":
            output = (
                _to_tool_result_output(result)
                if result["callId"] in program_calls
                else await _project_tool_result_output(
                    result, None if tools is None else tools.get(result["toolName"]), ctx
                )
            )
            settled.append({"part": _tool_result(result, result["toolName"], output), "result": result})
            continue
        raise Exception(f'Unsupported runtime action result kind "{result}".')
    return settled


def _tool_result(
    result: Mapping[str, Any], tool_name: str, output: dict[str, Any]
) -> dict[str, Any]:
    return {
        "output": output,
        "toolCallId": result["callId"],
        "toolName": tool_name,
        "type": "tool-result",
    }


class _MarkedAction(dict[str, Any]):
    """A tool-call action dict carrying eve's hidden workflow-tool mark."""

    runtime_workflow_tool_action = True


def mark_runtime_workflow_tool_action(action: dict[str, Any]) -> dict[str, Any]:
    return _MarkedAction(action)


def is_runtime_workflow_tool_action(action: Mapping[str, Any]) -> bool:
    return action.get("kind") == "workflow-tool-call" or (
        action.get("kind") == "tool-call"
        and getattr(action, "runtime_workflow_tool_action", False) is True
    )


def create_runtime_action_request_from_tool_call(
    *, tool_call: Mapping[str, Any], tools: HarnessToolLookup
) -> dict[str, Any]:
    tool_name = tool_call["toolName"]
    call_id = tool_call["toolCallId"]
    definition = tools.get(tool_name)
    tool_input = resolve_tool_call_input_object(
        tool_call.get("input"), call_id=call_id, tool_name=tool_name
    )
    skill = skill_target(tool_input) if tool_name == SKILL_ENTRY_NAME else None
    if skill is not None:
        return {"callId": call_id, "input": tool_input, "kind": "load-skill", "name": skill}
    behavior = None if definition is None else getattr(definition, "behavior", None)
    handling = behavior.get("handling") if isinstance(behavior, Mapping) else None
    if (
        definition is not None
        and isinstance(handling, Mapping)
        and handling.get("kind") == "dispatch"
        and handling["target"]["kind"] != "workflow-tool-call"
    ):
        target = handling["target"]
        common = {
            "callId": call_id,
            "description": definition.description,
            "input": tool_input,
            "name": tool_name,
            "nodeId": target["nodeId"],
        }
        if target["kind"] == "remote-agent-call":
            return {
                **common,
                "kind": "remote-agent-call",
                "remoteAgentName": target["remoteAgentName"],
            }
        return {**common, "kind": "subagent-call", "subagentName": target["subagentName"]}
    action: dict[str, Any] = {
        "callId": call_id,
        "input": tool_input,
        "kind": "tool-call",
        "toolName": tool_name,
    }
    if definition is None or getattr(definition, "workflow_id", None) is None:
        return action
    return mark_runtime_workflow_tool_action(action)


async def _project_tool_result_output(
    result: Mapping[str, Any], definition: Any, ctx: Any
) -> dict[str, Any]:
    to_model_output = None if definition is None else getattr(definition, "to_model_output", None)
    if result.get("isError") is True or to_model_output is None or starts_tasks(definition):
        return _to_tool_result_output(result)
    projected = to_model_output(
        result.get("output"), tool_model_output_context(ctx, result["toolName"], result["callId"])
    )
    if inspect.isawaitable(projected):
        projected = await projected
    return normalize_tool_model_output(
        output=projected, tool_call_id=result["callId"], tool_name=result["toolName"]
    )


def _to_tool_result_output(result: Mapping[str, Any]) -> dict[str, Any]:
    is_error = result.get("isError") is True
    output = result.get("output")
    if isinstance(output, str):
        return {"type": "error-text" if is_error else "text", "value": output}
    return {"type": "error-json" if is_error else "json", "value": copy.deepcopy(output)}
