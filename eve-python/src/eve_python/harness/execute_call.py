"""Rewriting catalog calls (``eve__tool``, ``eve__skill``) into the calls they stand for.

Port of ``harness/execute-call.ts`` (upstream-eve/packages/eve/src). Step results and stream
parts are AI SDK shapes as JSON dicts (``{"type": "tool-call", "toolCallId", "toolName",
"input"}``); a resolver maps a call to its ``{"call", "definition"}`` or ``None``.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterable, AsyncIterator, Callable, Mapping, Sequence
from typing import Any

from eve_python.protocol.catalog_tools import CALL_TOOL_NAME, SKILL_TOOL_NAME
from eve_python.tools.definition import ToolExecuteOptions

type CallResolver = Callable[[Mapping[str, Any]], Mapping[str, Any] | None]

_STEP_FIELDS = (
    "approvalRequests",
    "policyApprovals",
    "promotedTasks",
    "callId",
    "content",
    "continuations",
    "excludedTools",
    "finishReason",
    "providerMetadata",
    "response",
    "signIns",
    "text",
    "toolCalls",
    "toolResults",
    "usage",
    "workflow",
)


def history_call_names(messages: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    names: dict[str, str] = {}
    for message in messages:
        content = message.get("content")
        if message.get("role") != "assistant" or not isinstance(content, list):
            continue
        for part in content:
            if part.get("type") == "tool-call":
                names[part["toolCallId"]] = part["toolName"]
    return names


def run_entry_call(resolved: Mapping[str, Any], options: ToolExecuteOptions) -> Any:
    call = resolved["call"]
    definition = resolved["definition"]
    if definition.execute is None:
        raise RuntimeError(f'"{call["toolName"]}" cannot run.')
    return definition.execute(call["input"], options)


def to_entry_step(
    step: Mapping[str, Any],
    response_messages: Sequence[Mapping[str, Any]],
    resolve: CallResolver,
) -> tuple[dict[str, Any], list[Mapping[str, Any]]]:
    entry: dict[str, Any] = {key: step.get(key) for key in _STEP_FIELDS}
    entry["content"] = [_to_entry_part(part, resolve) for part in step.get("content") or []]
    entry["toolCalls"] = [_entry_call_of(call, resolve) for call in step.get("toolCalls") or []]
    entry["toolResults"] = [
        _entry_call_of(result, resolve) for result in step.get("toolResults") or []
    ]
    return entry, list(response_messages)


_MAX_PREWARM_INPUT_BUFFER_CHARS = 512


def extract_top_level_string_field(prefix: str, field: str) -> str | None:
    depth = 0
    expect_key = False
    pending = False
    i = 0
    while i < len(prefix):
        ch = prefix[i]
        if ch == '"':
            end = i + 1
            while end < len(prefix) and prefix[end] != '"':
                end += 2 if prefix[end] == "\\" else 1
            if end >= len(prefix):
                return None
            if depth == 1 and (expect_key or pending):
                try:
                    value = json.loads(prefix[i : end + 1])
                except ValueError:
                    return None
                if not isinstance(value, str):
                    return None
                if pending:
                    return value
                pending = value == field
                expect_key = False
            i = end
        elif ch in "{[":
            depth += 1
            if depth == 1 and ch == "{":
                expect_key = True
            else:
                pending = False
        elif ch in "}]":
            depth -= 1
            if depth <= 0:
                return None
            pending = False
        elif depth == 1 and ch == ",":
            expect_key = True
            pending = False
        elif depth == 1 and ch != ":" and not ch.isspace():
            pending = False
        i += 1
    return None


async def to_entry_stream(
    stream: AsyncIterable[Mapping[str, Any]],
    resolve: CallResolver,
    on_tool_input_target: Callable[[str], None] | None = None,
) -> AsyncIterator[Mapping[str, Any]]:
    execute_inputs: set[str] = set()
    catalog_input_buffers: dict[str, str] = {}
    async for part in stream:
        type = part.get("type")
        if type == "tool-input-start":
            if part["toolName"] in (CALL_TOOL_NAME, SKILL_TOOL_NAME):
                execute_inputs.add(part["id"])
                if part["toolName"] == CALL_TOOL_NAME and on_tool_input_target is not None:
                    catalog_input_buffers[part["id"]] = ""
                continue
            if part.get("providerExecuted") is not True and on_tool_input_target is not None:
                on_tool_input_target(part["toolName"])
        if type == "tool-input-delta" and part["id"] in execute_inputs:
            existing = catalog_input_buffers.get(part["id"])
            if existing is not None and len(existing) < _MAX_PREWARM_INPUT_BUFFER_CHARS:
                next = existing + part["delta"][: _MAX_PREWARM_INPUT_BUFFER_CHARS - len(existing)]
                target = extract_top_level_string_field(next, "name")
                if target is not None:
                    del catalog_input_buffers[part["id"]]
                    if on_tool_input_target is not None:
                        on_tool_input_target(target)
                else:
                    catalog_input_buffers[part["id"]] = next
            continue
        if type == "tool-input-end" and part["id"] in execute_inputs:
            execute_inputs.discard(part["id"])
            catalog_input_buffers.pop(part["id"], None)
            continue
        if type == "tool-call":
            catalog_input_buffers.pop(part["toolCallId"], None)
        yield _to_entry_part(part, resolve)


def _entry_call_of(call: Mapping[str, Any], resolve: CallResolver) -> Mapping[str, Any]:
    resolved = resolve(call)
    return call if resolved is None else resolved["call"]


def _to_entry_part(part: Mapping[str, Any], resolve: CallResolver) -> Mapping[str, Any]:
    type = part.get("type")
    if type in ("tool-call", "tool-result", "tool-error"):
        return _entry_call_of(part, resolve)
    if type == "tool-approval-request":
        call = part.get("toolCall")
        if call is None:
            return part
        return {**part, "toolCall": _entry_call_of(call, resolve)}
    return part
