"""Runtime tool results from tool outputs, errors and history parts.

Port of ``harness/action-result-helpers.ts`` (upstream-eve/packages/eve/src). A thrown error is a
Python exception: its ``message`` is ``str(error)`` and its ``name`` the exception class name
(or a ``name`` attribute when it has one).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.harness.authorization import (
    AuthorizationSignal,
    authorization_pending_as_json_object,
    is_authorization_pending_model_output,
)
from eve_python.protocol.events.json import JsonValue
from eve_python.shared.errors import to_error
from eve_python.shared.json import parse_json_value
from eve_python.shared.missing import MISSING
from eve_python.shared.tool_output_serialization import with_tool_output_serialization_error


def error_name(error: BaseException) -> str:
    name = getattr(error, "name", None)
    return name if isinstance(name, str) else type(error).__name__


def _to_json_value(value: Any) -> JsonValue:
    if isinstance(value, AuthorizationSignal):
        return parse_json_value(
            authorization_pending_as_json_object(
                connections=[entry["name"] for entry in value.challenges]
            )
        )
    if is_authorization_pending_model_output(value):
        return parse_json_value(
            authorization_pending_as_json_object(connections=value["connections"])
        )
    return parse_json_value(None if value is MISSING else value)


def create_runtime_tool_result_from_value(
    *, call_id: str, tool_name: str, output: Any, is_error: bool | None = None
) -> dict[str, Any]:
    thrown = output if is_error is True and isinstance(output, BaseException) else None
    result: dict[str, Any] = {
        "callId": call_id,
        "kind": "tool-result",
        "output": _tool_result_output_to_json_value(
            {
                "type": "error-json" if is_error is True else "json",
                "value": output if thrown is None else str(thrown),
            },
            tool_call_id=call_id,
            tool_name=tool_name,
        ),
        "toolName": tool_name,
    }
    if is_error is not True:
        return result
    if thrown is None:
        return {**result, "isError": True}
    return {**result, "errorName": error_name(thrown), "isError": True}


def create_runtime_tool_result_from_step_result(tool_result: Mapping[str, Any]) -> dict[str, Any]:
    return create_runtime_tool_result_from_value(
        call_id=tool_result["toolCallId"],
        output=tool_result.get("output", MISSING),
        tool_name=tool_result["toolName"],
    )


def create_runtime_tool_result_from_tool_error(tool_error: Mapping[str, Any]) -> dict[str, Any]:
    return create_runtime_tool_result_from_value(
        call_id=tool_error["toolCallId"],
        is_error=True,
        output=to_error(tool_error["error"]),
        tool_name=tool_error["toolName"],
    )


def create_tool_result_message_part_from_tool_error(
    tool_error: Mapping[str, Any],
) -> dict[str, Any]:
    return {
        "type": "tool-result",
        "toolCallId": tool_error["toolCallId"],
        "toolName": tool_error["toolName"],
        "output": {"type": "error-text", "value": str(to_error(tool_error["error"]))},
    }


def create_runtime_tool_result_from_message_part(
    part: Mapping[str, Any], tool_name: str
) -> dict[str, Any]:
    return create_runtime_tool_result_from_value(
        call_id=part["toolCallId"],
        output=_tool_result_output_to_json_value(
            part["output"], tool_call_id=part["toolCallId"], tool_name=tool_name
        ),
        tool_name=tool_name,
        is_error=is_tool_result_error(part["output"]),
    )


def _tool_result_output_to_json_value(
    output: Mapping[str, Any], *, tool_call_id: str, tool_name: str
) -> JsonValue:
    def convert() -> JsonValue:
        kind = output["type"]
        if kind in ("text", "error-text"):
            text: JsonValue = output["value"]
            return text
        if kind in ("json", "error-json", "content"):
            return _to_json_value(output.get("value", MISSING))
        if kind == "execution-denied":
            reason = output.get("reason")
            return {
                "code": "TOOL_EXECUTION_DENIED",
                "message": reason if reason is not None else "Tool execution was denied.",
            }
        return None

    return with_tool_output_serialization_error(
        convert, boundary="action.result", tool_call_id=tool_call_id, tool_name=tool_name
    )


def is_tool_result_error(output: Mapping[str, Any]) -> bool:
    return output["type"] in ("error-json", "error-text", "execution-denied")
