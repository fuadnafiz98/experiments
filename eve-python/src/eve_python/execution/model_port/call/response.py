"""Folding inline call results into the model's step result.

Port of ``execution/model-port/call/response.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from typing import Any

from eve_python.execution.model_port.step_hooks import HarnessStepResult
from eve_python.execution.tasks.tool_entry_point import is_program_tool, is_workflow_tool
from eve_python.harness.execute_call import history_call_names
from eve_python.harness.tools import is_runnable_tool

type ModelMessage = Mapping[str, Any]


def with_call_results(
    *,
    step_result: Mapping[str, Any],
    response_messages: Sequence[ModelMessage],
    calls: Mapping[str, Any],
    answers: Sequence[Mapping[str, Any]],
) -> HarnessStepResult:
    return {
        "approvalRequests": calls.get("approvals"),  # type: ignore[typeddict-item]
        "policyApprovals": calls.get("policyApprovals"),  # type: ignore[typeddict-item]
        "promotedTasks": calls.get("promotedTasks"),  # type: ignore[typeddict-item]
        "content": step_result.get("content"),  # type: ignore[typeddict-item]
        "continuations": calls.get("continuations"),  # type: ignore[typeddict-item]
        "finishReason": step_result.get("finishReason"),  # type: ignore[typeddict-item]
        "providerMetadata": step_result.get("providerMetadata"),
        "response": {
            **(step_result.get("response") or {}),
            "messages": append_missing_tool_result_messages(
                append=[*calls.get("parts", []), *answers],
                response_messages=response_messages,
            ),
        },
        "signIns": calls.get("signIns"),  # type: ignore[typeddict-item]
        "text": step_result.get("text"),  # type: ignore[typeddict-item]
        "toolCalls": step_result.get("toolCalls"),  # type: ignore[typeddict-item]
        "toolResults": [*(step_result.get("toolResults") or []), *calls.get("toolResults", [])],
        "usage": step_result.get("usage"),
        "workflow": calls.get("workflow"),  # type: ignore[typeddict-item]
    }


def has_unanswered_tool_call(messages: Sequence[ModelMessage]) -> bool:
    call_ids: set[str] = set()
    result_ids: set[str] = set()
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if not isinstance(part, Mapping):
                continue
            if part.get("type") == "tool-call":
                call_ids.add(part["toolCallId"])
            if part.get("type") == "tool-result":
                result_ids.add(part["toolCallId"])
    return any(call_id not in result_ids for call_id in call_ids)


def append_missing_tool_result_messages(
    *, append: Sequence[Mapping[str, Any]], response_messages: Sequence[ModelMessage]
) -> list[ModelMessage]:
    existing_call_ids = extract_tool_result_call_ids(response_messages)
    call_names = history_call_names(response_messages)
    appended = [
        {**part, "toolName": call_names.get(part["toolCallId"], part.get("toolName"))}
        for part in append
        if part["toolCallId"] not in existing_call_ids
    ]
    if len(appended) == 0:
        return list(response_messages)
    last = response_messages[-1] if len(response_messages) > 0 else None
    answered = last if last is not None and last.get("role") == "tool" else None
    order: dict[str, int] = {}
    for message in response_messages:
        content = message.get("content")
        if message.get("role") != "assistant" or not isinstance(content, list):
            continue
        for part in content:
            if part.get("type") == "tool-call" and part["toolCallId"] not in order:
                order[part["toolCallId"]] = len(order)

    def position(part: Mapping[str, Any]) -> int:
        found = order.get(part["toolCallId"]) if part.get("type") == "tool-result" else None
        return len(order) if found is None else found

    content = sorted([*((answered or {}).get("content") or []), *appended], key=position)
    return [
        *(response_messages if answered is None else response_messages[:-1]),
        {"role": "tool", "content": content},
    ]


def extract_tool_result_call_ids(messages: Sequence[ModelMessage]) -> set[str]:
    call_ids: set[str] = set()
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for part in content:
            if isinstance(part, Mapping) and part.get("type") == "tool-result":
                call_ids.add(part["toolCallId"])
    return call_ids


def _is_local_or_workflow_tool(definition: Any) -> bool:
    return (
        is_runnable_tool(definition) or is_workflow_tool(definition) or is_program_tool(definition)
    )


def answer_skipped_tool_calls(
    step: Mapping[str, Any], tools: Any, excluded_call_ids: Set[str]
) -> list[dict[str, Any]]:
    from eve_python.execution.tool_port.tool_call_input_errors import (
        get_invalid_tool_call_input_error,
        is_invalid_tool_call,
    )

    finish_reason = step.get("finishReason")
    if finish_reason in ("stop", "tool-calls"):
        return []
    value = (
        "The tool did not run because the model response ended early "
        f"(finish reason: {finish_reason}). Call the tool again if you still need its result."
    )
    return [
        {
            "output": {"type": "error-text", "value": value},
            "toolCallId": tool_call["toolCallId"],
            "toolName": tool_call["toolName"],
            "type": "tool-result",
        }
        for tool_call in step.get("toolCalls") or []
        if _is_local_or_workflow_tool(tools.get(tool_call["toolName"]))
        and tool_call.get("providerExecuted") is not True
        and not is_invalid_tool_call(tool_call)
        and get_invalid_tool_call_input_error(tool_call=tool_call) is None
        and tool_call["toolCallId"] not in excluded_call_ids
    ]
