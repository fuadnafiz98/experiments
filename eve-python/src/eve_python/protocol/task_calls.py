"""Calls of the task control tools still waiting for a result, and their results.

Port of ``protocol/task-calls.ts`` (upstream-eve/packages/eve/src).
"""

import math
from collections.abc import Mapping, Sequence
from typing import Any, Final, Literal, NotRequired, TypedDict

from eve_python.protocol.events.json import JsonValue, js_number
from eve_python.protocol.task_tools import TASK_CANCEL_TOOL_NAME, TASK_WAIT_TOOL_NAME

TASK_WAIT_DEFAULT_TIMEOUT_MS: Final = 30 * 60 * 1_000


class TaskToolCall(TypedDict):
    """``kind`` ``eve__task_wait`` carries ``timeoutMs``; ``eve__task_cancel`` carries
    ``taskId``."""

    callId: str
    kind: Literal["eve__task_wait", "eve__task_cancel"]
    timeoutMs: NotRequired[int | float]
    taskId: NotRequired[str]


def js_string(value: object) -> str:
    """``String(value)`` as JavaScript writes it, for the JSON values a tool input holds."""
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, str):
        return value
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value:
            return "NaN"
        if value in (math.inf, -math.inf):
            return "Infinity" if value > 0 else "-Infinity"
        return js_number(value)
    if isinstance(value, list | tuple):
        return ",".join("" if item is None else js_string(item) for item in value)
    if isinstance(value, dict):
        return "[object Object]"
    return str(value)


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def pending_task_tool_calls(messages: Sequence[Mapping[str, Any]]) -> list[TaskToolCall]:
    answered: set[str] = set()
    for message in messages:
        if isinstance(message["content"], str):
            continue
        for part in message["content"]:
            if part["type"] == "tool-result":
                answered.add(part["toolCallId"])
    calls: list[TaskToolCall] = []
    for message in messages:
        if message["role"] != "assistant" or isinstance(message["content"], str):
            continue
        for part in message["content"]:
            if part["type"] != "tool-call" or part["toolCallId"] in answered:
                continue
            raw = part.get("input")
            input = raw if isinstance(raw, dict) else {}
            if part["toolName"] == TASK_CANCEL_TOOL_NAME:
                task_id = js_string(input["taskId"]) if "taskId" in input else "undefined"
                calls.append(
                    {"callId": part["toolCallId"], "kind": TASK_CANCEL_TOOL_NAME, "taskId": task_id}
                )
            elif part["toolName"] == TASK_WAIT_TOOL_NAME:
                timeout_seconds: Any = input.get("timeoutSeconds")
                calls.append(
                    {
                        "callId": part["toolCallId"],
                        "kind": TASK_WAIT_TOOL_NAME,
                        "timeoutMs": timeout_seconds * 1_000
                        if _is_number(timeout_seconds)
                        else TASK_WAIT_DEFAULT_TIMEOUT_MS,
                    }
                )
    return calls


class AwaitingTask(TypedDict):
    id: str
    waitingOn: list[str]


class TaskCancelResult(TypedDict):
    resumable: bool
    status: Literal["cancelled", "already_finished"]
    tool: str


def task_tool_result(call_id: str, tool_name: str, output: JsonValue) -> dict[str, Any]:
    return {"callId": call_id, "kind": "tool-result", "output": output, "toolName": tool_name}
