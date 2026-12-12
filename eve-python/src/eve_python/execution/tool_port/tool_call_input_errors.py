"""Tool-call errors for invalid or rejected tool calls.

Port of ``execution/tool-port/tool-call-input-errors.ts`` (upstream-eve/packages/eve/src).

A tool call is the model port's camelCase dict (``{"toolCallId", "toolName", "input",
"invalid"?, "error"?}``); a ``ToolCallError`` is ``{"error", "toolCallId", "toolName"}``.

The AI SDK error classes map as follows: ``NoSuchToolError`` is ``ai.errors.NoSuchToolError`` or
any error named ``AI_NoSuchToolError``; a JSON parse error (``SyntaxError``/``JSONParseError``)
is a ``json.JSONDecodeError`` or an error named ``AI_JSONParseError``; an ``AISDKError`` is an
``ai.errors.AIError`` or any error whose ``name`` starts with ``AI_``.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, NotRequired, TypedDict

from ai.errors import AIError, NoSuchToolError

from eve_python.execution.tool_port.action_presentation import (
    RuntimeActionRequestProjection,
    create_presented_runtime_action_request_from_tool_call,
)
from eve_python.execution.tool_port.coordination import resolve_tool_call_input_object
from eve_python.harness.types import HarnessToolLookup
from eve_python.shared.errors import walk_cause_chain
from eve_python.shared.missing import MISSING

MAX_REJECTION_MESSAGE_LENGTH = 500


class ToolCallError(TypedDict):
    error: Any
    toolCallId: str
    toolName: str


class RejectedToolCall(Exception):
    """eve's ``new Error(message)`` whose ``name`` copies the SDK error's name."""

    def __init__(self, message: str, name: str = "Error") -> None:
        super().__init__(message)
        self.name = name


def _sdk_name(error: object) -> str | None:
    name = getattr(error, "name", None)
    if isinstance(name, str) and name.startswith("AI_"):
        return name
    if isinstance(error, AIError):
        return type(error).__name__
    return None


def _is_no_such_tool(error: object) -> bool:
    return isinstance(error, NoSuchToolError) or getattr(error, "name", None) == (
        "AI_NoSuchToolError"
    )


def _is_json_parse_error(error: object) -> bool:
    return (
        isinstance(error, (json.JSONDecodeError, SyntaxError))
        or getattr(error, "name", None) == "AI_JSONParseError"
    )


def is_invalid_tool_call(tool_call: Mapping[str, Any]) -> bool:
    return tool_call.get("invalid") is True


def create_invalid_tool_call_input_error(tool_call: Mapping[str, Any], error: Any) -> ToolCallError:
    return {
        "error": error,
        "toolCallId": tool_call["toolCallId"],
        "toolName": tool_call["toolName"],
    }


def create_rejected_tool_call_error(tool_call: Mapping[str, Any]) -> ToolCallError:
    error = tool_call.get("error")
    message = (
        f"Unknown tool: {tool_call['toolName']}."
        if _is_no_such_tool(error)
        else _rejection_reason(error)
    )
    rejected = RejectedToolCall(message[:MAX_REJECTION_MESSAGE_LENGTH])
    name = _sdk_name(error)
    if name is not None:
        rejected.name = name
    return create_invalid_tool_call_input_error(tool_call, rejected)


def _rejection_reason(error: object) -> str:
    issues: Any = None
    for cause in walk_cause_chain(error):
        if _is_json_parse_error(cause):
            return "Tool input is not valid JSON."
        if _is_js_object(cause):
            own_issues = _get(cause, "issues")
            if own_issues is not None:
                issues = own_issues
            else:
                inner = _get(cause, "cause")
                if isinstance(inner, list):
                    issues = inner
    formatted = (
        "\n".join(line for issue in issues for line in _format_issue(issue))
        if isinstance(issues, list)
        else ""
    )
    return formatted or "Tool input failed validation."


def _is_js_object(value: object) -> bool:
    """eve's ``isObject``: any non-null object, errors included."""
    return isinstance(value, (Mapping, BaseException))


def _get(value: Any, key: str) -> Any:
    if isinstance(value, Mapping):
        found = value.get(key)
    else:
        found = getattr(value, key, None)
    return None if found is MISSING else found


def _format_issue(issue: Any) -> list[str]:
    message = _get(issue, "message") if _is_js_object(issue) else None
    if not isinstance(message, str):
        return []
    raw_path = _get(issue, "path")
    path = (
        ".".join(
            _js_string(_get(segment, "key") if _is_js_object(segment) else segment)
            for segment in raw_path
        )
        if isinstance(raw_path, list)
        else ""
    )
    return [message if path == "" else f"{path}: {message}"]


def _js_string(value: Any) -> str:
    if value is None:
        return "undefined"
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


class ProviderToolCallRequest(TypedDict):
    request: NotRequired[RuntimeActionRequestProjection]
    toolError: NotRequired[ToolCallError]


def resolve_provider_tool_call_request(
    tool_call: Mapping[str, Any], tools: HarnessToolLookup
) -> ProviderToolCallRequest:
    try:
        return {
            "request": create_presented_runtime_action_request_from_tool_call(
                tool_call=tool_call, tools=tools
            )
        }
    except TypeError as error:
        return {"toolError": create_invalid_tool_call_input_error(tool_call, error)}


def get_invalid_tool_call_input_error(*, tool_call: Mapping[str, Any]) -> ToolCallError | None:
    if is_invalid_tool_call(tool_call):
        return None
    try:
        resolve_tool_call_input_object(
            tool_call.get("input"), call_id=tool_call["toolCallId"], tool_name=tool_call["toolName"]
        )
        return None
    except TypeError as error:
        return create_invalid_tool_call_input_error(tool_call, error)
