"""Provider-executed tool calls in AI SDK ``ModelMessage`` history.

Port of ``shared/provider-tool-history.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from typing import Any

type ModelMessage = Mapping[str, Any]


def normalize_provider_tool_history(
    *,
    messages: Sequence[ModelMessage],
    provider_executed_outcome_ids: Set[str],
    profile: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    to_normalize = _find_provider_tool_calls_to_normalize(
        messages, provider_executed_outcome_ids, profile
    )
    if len(provider_executed_outcome_ids) == 0:
        return {"messages": list(messages), "outcomeEndsResponse": False}

    normalized: list[ModelMessage] = []
    last_outcome_position = -1
    last_text_position = -1
    position = 0

    for message in messages:
        content = message.get("content")
        if message.get("role") != "assistant" or not isinstance(content, list):
            normalized.append(message)
            if (
                message.get("role") == "assistant"
                and isinstance(content, str)
                and len(content.strip()) > 0
            ):
                last_text_position = position
            position += 1
            continue

        assistant_content: list[Any] = []
        tool_content: list[Any] = []
        after_provider_result = False
        split_after_provider_result = (profile or {}).get("gateway") is not False
        local_call_parts: list[Any] = []
        splits = any(
            part.get("type") == "tool-result" and part.get("toolCallId") in to_normalize
            for part in content
        )

        def flush_assistant(message: Mapping[str, Any] = message) -> None:
            nonlocal assistant_content
            if len(assistant_content) == 0:
                return
            normalized.append({**message, "content": assistant_content})
            assistant_content = []

        def flush_tool() -> None:
            nonlocal tool_content
            if len(tool_content) == 0:
                return
            normalized.append({"role": "tool", "content": tool_content})
            tool_content = []

        for part in content:
            is_local_call = (
                part.get("type") == "tool-call"
                and part.get("providerExecuted") is not True
                and part.get("toolCallId") not in provider_executed_outcome_ids
            )
            if part.get("type") == "tool-result" and part.get("toolCallId") in to_normalize:
                flush_assistant()
                tool_content.append(part)
            elif splits and is_local_call:
                local_call_parts.append(part)
            else:
                flush_tool()
                if (
                    split_after_provider_result
                    and after_provider_result
                    and part.get("type") != "tool-result"
                ):
                    flush_assistant()
                after_provider_result = part.get("type") == "tool-result"
                if is_local_call:
                    split_after_provider_result = False
                assistant_content.append(
                    {**part, "providerExecuted": False}
                    if part.get("type") == "tool-call" and part.get("toolCallId") in to_normalize
                    else part
                )

            if (
                part.get("type") == "tool-result"
                and part.get("toolCallId") in provider_executed_outcome_ids
            ):
                last_outcome_position = position
            elif part.get("type") == "text" and len(part.get("text", "").strip()) > 0:
                last_text_position = position
            position += 1

        flush_tool()
        assistant_content.extend(local_call_parts)
        flush_assistant()

    return {
        "messages": normalized,
        "outcomeEndsResponse": last_outcome_position >= 0
        and last_outcome_position > last_text_position,
    }


def awaits_provider_tool_result(messages: Sequence[ModelMessage]) -> bool:
    return len(awaited_provider_tool_call_ids(messages)) > 0


def awaited_provider_tool_call_index(messages: Sequence[ModelMessage]) -> int | None:
    if len(awaited_provider_tool_call_ids(messages)) == 0:
        return None
    index = len(messages)
    while index > 0 and messages[index - 1].get("role") == "tool":
        index -= 1
    return index - 1


def awaited_provider_tool_call_ids(messages: Sequence[ModelMessage]) -> set[str]:
    index = len(messages)
    while index > 0 and messages[index - 1].get("role") == "tool":
        index -= 1
    assistant_start = index
    while assistant_start > 0 and messages[assistant_start - 1].get("role") == "assistant":
        assistant_start -= 1
    if index == len(messages) or assistant_start == index:
        return set()
    assistant_parts = [p for m in messages[assistant_start:index] for p in _content_parts(m)]
    answered = {
        p["toolCallId"]
        for m in messages[assistant_start:]
        for p in _content_parts(m)
        if p.get("type") == "tool-result"
    }
    return {
        p["toolCallId"]
        for p in assistant_parts
        if p.get("type") == "tool-call"
        and p.get("providerExecuted") is True
        and p["toolCallId"] not in answered
    }


def _content_parts(message: ModelMessage) -> list[Any]:
    content = message.get("content")
    return content if isinstance(content, list) else []


def _find_provider_tool_calls_to_normalize(
    messages: Sequence[ModelMessage],
    outcome_ids: Set[str],
    profile: Mapping[str, Any] | None,
) -> set[str]:
    result: set[str] = set()
    normalize_mixed = (profile or {}).get("provider") != "anthropic"
    for message in messages:
        content = message.get("content")
        if message.get("role") != "assistant" or not isinstance(content, list):
            continue
        has_local_tool_call = normalize_mixed and any(
            part.get("type") == "tool-call"
            and part.get("providerExecuted") is not True
            and part.get("toolCallId") not in outcome_ids
            for part in content
        )
        for part in content:
            if (
                part.get("type") == "tool-call"
                and part.get("toolCallId") in outcome_ids
                and (part.get("providerExecuted") is not True or has_local_tool_call)
            ):
                result.add(part["toolCallId"])
    return result
