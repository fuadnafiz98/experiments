"""What an answer to an approval means for the call, and the messages for calls that can't run.

Port of ``harness/approval-outcome.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, TypedDict

from eve_python.harness.action_result_helpers import create_runtime_tool_result_from_value
from eve_python.protocol.catalog_tools import SEARCH_TOOL_NAME
from eve_python.protocol.events.json import js_stringify

_IGNORED_INPUT_REASON = "Ignored because the user continued without responding."
TOOL_EXECUTION_DENIED_MESSAGE = "Tool execution was denied."
_TOOL_EXECUTION_INVALID_APPROVAL_MESSAGE = "Invalid approval response."

type ApprovalTerminalStatus = Literal["approved", "denied", "ignored", "invalid"]


class ApprovalOutcome(TypedDict):
    approved: bool
    reason: str | None
    status: ApprovalTerminalStatus


def resolve_approval_outcome(response: Mapping[str, Any] | None) -> ApprovalOutcome:
    if response is None:
        return {"approved": False, "reason": _IGNORED_INPUT_REASON, "status": "ignored"}
    option_id = response.get("optionId")
    if option_id == "approve":
        return {"approved": True, "reason": None, "status": "approved"}
    if option_id in ("cancel", "deny"):
        text = response.get("text")
        note = text.strip() if isinstance(text, str) else None
        return {
            "approved": False,
            "reason": f"{TOOL_EXECUTION_DENIED_MESSAGE} The person who denied it wrote: "
            f"{js_stringify(note)}"
            if note
            else TOOL_EXECUTION_DENIED_MESSAGE,
            "status": "denied",
        }
    return {
        "approved": False,
        "reason": _TOOL_EXECUTION_INVALID_APPROVAL_MESSAGE,
        "status": "invalid",
    }


def unavailable_tool_message(tool_name: str, searchable: bool) -> str:
    next = (
        f"find an available tool with {SEARCH_TOOL_NAME} and make a new call"
        if searchable
        else "make a new call with an available tool"
    )
    return (
        f'The tool "{tool_name}" is no longer available, so the call didn\'t run. '
        f"If the task still needs it, {next}."
    )


def changed_since_offered(call: Mapping[str, Any], definition: Any | None) -> bool:
    if definition is None:
        return False
    version = (
        definition.get("version")
        if isinstance(definition, Mapping)
        else getattr(definition, "version", None)
    )
    return call.get("version") != version


def changed_tool_message(tool_name: str) -> str:
    return (
        f'The tool "{tool_name}" changed since it was offered, so the call didn\'t run. '
        "If the task still needs it, request it again."
    )


class FailedCall(TypedDict):
    part: dict[str, Any]
    result: dict[str, Any]


def failed_call(*, call_id: str, message: str | BaseException, tool_name: str) -> FailedCall:
    return {
        "part": {
            "output": {
                "type": "error-text",
                "value": str(message) if isinstance(message, BaseException) else message,
            },
            "toolCallId": call_id,
            "toolName": tool_name,
            "type": "tool-result",
        },
        "result": create_runtime_tool_result_from_value(
            call_id=call_id, is_error=True, output=message, tool_name=tool_name
        ),
    }
