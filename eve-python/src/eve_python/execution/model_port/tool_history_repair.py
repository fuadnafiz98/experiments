"""Closing tool calls a crashed or interrupted attempt left without results.

Port of ``execution/model-port/tool-history-repair.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.execution.model_port.call.response import extract_tool_result_call_ids
from eve_python.harness.session_machine.suspended_steps import with_result
from eve_python.shared.provider_tool_history import awaited_provider_tool_call_ids

type ModelMessage = Mapping[str, Any]

_UNKNOWN_OUTCOME = (
    "The previous attempt ended without a recorded result; execution outcome is unknown; "
    "verify external state before repeating side effects."
)


def repair_tool_history(
    *,
    messages: Sequence[ModelMessage],
    insertion_index: int | None = None,
    ends_request: bool = False,
) -> dict[str, Any]:
    """Returns ``{"messages", "insertionIndex"}``."""
    closed = _close_provider_calls(messages, ends_request)
    repaired_messages: list[Any] = list(closed)
    protected_ids = set(extract_tool_result_call_ids(repaired_messages))
    seen: set[str] = set()
    for message in repaired_messages:
        content = message.get("content")
        if message.get("role") != "assistant" or not isinstance(content, list):
            continue
        for part in content:
            if part.get("type") == "tool-approval-request":
                protected_ids.add(part["toolCallId"])
            if part.get("type") != "tool-call":
                continue
            if part["toolCallId"] in seen or part.get("providerExecuted") is True:
                protected_ids.add(part["toolCallId"])
            seen.add(part["toolCallId"])
    for message in closed:
        content = message.get("content")
        if message.get("role") != "assistant" or not isinstance(content, list):
            continue
        for call in content:
            if call.get("type") != "tool-call" or call["toolCallId"] in protected_ids:
                continue
            call_index = next(
                (i for i, m in enumerate(repaired_messages) if m is message), -1
            )
            repaired = with_result(
                repaired_messages,
                {
                    "type": "tool-result",
                    "toolCallId": call["toolCallId"],
                    "toolName": call["toolName"],
                    "output": {"type": "error-text", "value": _UNKNOWN_OUTCOME},
                },
            )
            if (
                insertion_index is not None
                and len(repaired) > len(repaired_messages)
                and call_index < insertion_index
            ):
                insertion_index += 1
            repaired_messages = repaired
    return {"messages": repaired_messages, "insertionIndex": insertion_index}


def _close_provider_calls(messages: Sequence[ModelMessage], ends_request: bool) -> list[ModelMessage]:
    answered = extract_tool_result_call_ids(messages)
    awaited = awaited_provider_tool_call_ids(messages) if ends_request else set()
    asked = {
        part["toolCallId"]
        for message in messages
        if message.get("role") == "assistant" and isinstance(message.get("content"), list)
        for part in message["content"]
        if part.get("type") == "tool-approval-request"
    }
    tail = len(messages)
    while ends_request and tail > 0 and messages[tail - 1].get("role") == "assistant":
        tail -= 1
    if any(_has_local_call(m) for m in messages[tail:]):
        tail = len(messages)

    def dangling(part: Mapping[str, Any]) -> bool:
        return (
            part.get("type") == "tool-call"
            and part.get("providerExecuted") is True
            and part["toolCallId"] not in answered
            and part["toolCallId"] not in awaited
            and part["toolCallId"] not in asked
            and (_anthropic_caller(part.get("providerOptions")) or "") not in answered
        )

    out: list[ModelMessage] = []
    for index, message in enumerate(messages):
        content = message.get("content")
        if index >= tail or message.get("role") != "assistant" or not isinstance(content, list):
            out.append(message)
            continue
        if not any(dangling(part) for part in content):
            out.append(message)
            continue
        out.append(
            {
                **message,
                "content": [
                    {**part, "providerExecuted": False} if dangling(part) else part
                    for part in content
                ],
            }
        )
    return out


def _has_local_call(message: ModelMessage) -> bool:
    content = message.get("content")
    return isinstance(content, list) and any(
        part.get("type") == "tool-call" and part.get("providerExecuted") is not True
        for part in content
    )


def _anthropic_caller(options: Any) -> str | None:
    anthropic = (options or {}).get("anthropic") if isinstance(options, Mapping) else None
    caller = anthropic.get("caller") if isinstance(anthropic, Mapping) else None
    tool_id = caller.get("toolId") if isinstance(caller, Mapping) else None
    return tool_id if isinstance(tool_id, str) else None
