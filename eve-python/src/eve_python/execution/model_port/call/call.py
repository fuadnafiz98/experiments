"""Step checks and facts around one model call.

Port of ``execution/model-port/call/call.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from eve_python.context.keys import SandboxKey
from eve_python.context.logging import create_logger
from eve_python.execution.model_port.call.errors import (
    ContentFilteredModelResponseError,
    EmptyModelResponseError,
)
from eve_python.execution.model_port.call.response import extract_tool_result_call_ids
from eve_python.execution.model_port.call.usage import (
    extract_gateway_cost_usd,
    read_gateway_generation_id,
    run_usage_of,
)
from eve_python.harness.action_result_helpers import create_runtime_tool_result_from_message_part
from eve_python.harness.call_facts import to_json_value
from eve_python.harness.finish_reason import normalize_assistant_step_finish_reason
from eve_python.harness.messages import resolve_assistant_step_text
from eve_python.harness.session_machine.calls import settle_call
from eve_python.harness.session_machine.runs import settle_run
from eve_python.protocol.reply_tool import REPLY_TOOL_NAME
from eve_python.shared.abort import AbortSignal

_log = create_logger("harness.tool-loop")
REASONING_TAIL_CHARS = 1_500
SANDBOX_FRAMEWORK_TOOLS = frozenset(
    {"bash", "edit_file", "glob", "grep", "read_file", "write_file"}
)

_background: set[asyncio.Task[Any]] = set()


def keep_valid_skill_reload_notice(catalog: Any, message: Mapping[str, Any]) -> bool:
    notice = (
        (message.get("metadata") or {}).get("eve.skill-reload")
        if message.get("role") == "user" and message.get("kind") == "context.instruction"
        else None
    )
    if notice is None:
        return True
    name = notice.get("name") if isinstance(notice, Mapping) else None
    skill = catalog.skills.get(name) if isinstance(name, str) else None
    source = None if skill is None else _field(skill, "source")
    current = _field(skill, "provenance") if skill is not None and source is None else None
    return current is not None and json.dumps(
        [current["scope"], current["identity"]], separators=(",", ":"), ensure_ascii=False
    ) == (notice.get("source") if isinstance(notice, Mapping) else None)


def _field(value: Any, key: str) -> Any:
    return value.get(key) if isinstance(value, Mapping) else getattr(value, key, None)


def create_tool_prewarmer(catalog: Any, runtime: Any, signal: AbortSignal) -> Callable[[str], None]:
    prewarmed: set[str] = set()

    def prewarm(tool_name: str) -> None:
        if signal.aborted:
            return
        try:
            definition = catalog.get(tool_name)
        except Exception as error:
            _log.debug("tool prewarm lookup failed", {"error": error, "toolName": tool_name})
            return
        if definition is None:
            return
        run: Callable[..., Awaitable[Any]] | None = definition.prewarm
        if (
            run is None
            and definition.framework_tool is True
            and definition.name in SANDBOX_FRAMEWORK_TOOLS
        ):

            async def open_sandbox(*, abort_signal: AbortSignal, ctx: Any = None) -> None:
                if not abort_signal.aborted:
                    sandbox = runtime.ctx.get(SandboxKey)
                    if sandbox is not None:
                        await sandbox.open()

            run = open_sandbox
        key = (
            (definition.prewarm_key or definition.name)
            if definition.prewarm is not None
            else "sandbox"
        )
        if run is None or key in prewarmed:
            return
        prewarmed.add(key)
        chosen = run

        async def go() -> None:
            try:
                await chosen(abort_signal=signal, ctx=runtime.ctx)
            except Exception as error:
                _log.debug("tool prewarm failed", {"error": error, "toolName": tool_name})

        task = asyncio.ensure_future(go())
        _background.add(task)
        task.add_done_callback(_background.discard)

    return prewarm


async def emit_step_actions(
    emit_fn: Callable[..., Awaitable[Any]],
    state: Mapping[str, Any],
    step: Mapping[str, Any],
    not_run: Sequence[Mapping[str, Any]],
) -> None:
    from eve_python.execution.tool_port.tool_call_input_errors import is_invalid_tool_call

    for part in not_run:
        await emit_fn(
            settle_call(create_runtime_tool_result_from_message_part(part, part["toolName"]))
        )
    run_id = state.get("runId")
    if run_id is None:
        return
    reply_call = next(
        (
            candidate
            for candidate in step.get("toolCalls") or []
            if candidate["toolName"] == REPLY_TOOL_NAME and not is_invalid_tool_call(candidate)
        ),
        None,
    )
    value = None if reply_call is None else to_json_value(reply_call.get("input"))
    provider_metadata = step.get("providerMetadata")
    settlement: dict[str, Any] = {
        "finishReason": normalize_assistant_step_finish_reason(step.get("finishReason")),
        "outcome": "completed",
        "runId": run_id,
    }
    generation_id = read_gateway_generation_id(provider_metadata)
    if generation_id is not None:
        settlement["generationId"] = generation_id
    usage = run_usage_of(
        cost_usd=extract_gateway_cost_usd(provider_metadata), usage=step.get("usage")
    )
    if usage is not None:
        settlement["usage"] = usage
    await emit_fn(
        settle_run(
            settlement,
            None
            if value is None
            else {
                "kind": "result",
                "partId": f"{run_id}.result",
                "phase": "reply",
                "runId": run_id,
                "value": value,
            },
        )
    )


def assert_usable_response(
    step_result: Mapping[str, Any],
    response_messages: Sequence[Mapping[str, Any]],
    *,
    allow_empty_stop: bool,
    has_inline_results: bool,
) -> None:
    finish_reason = step_result.get("finishReason")
    if finish_reason == "content-filter":
        raise ContentFilteredModelResponseError(
            read_gateway_generation_id(step_result.get("providerMetadata"))
        )
    if allow_empty_stop and finish_reason == "stop":
        return
    empty = (
        len(step_result.get("toolCalls") or []) == 0
        and len(step_result.get("toolResults") or []) == 0
        and resolve_assistant_step_text(
            (step_result.get("response") or {}).get("messages") or [], step_result.get("text")
        )
        is None
    )
    if (
        empty
        and len(extract_tool_result_call_ids(response_messages)) == 0
        and not has_inline_results
    ):

        def read(parts: Sequence[Any]) -> list[str]:
            return [
                p["text"]
                for p in parts
                if isinstance(p, Mapping)
                and p.get("type") == "reasoning"
                and isinstance(p.get("text"), str)
                and len(p["text"]) > 0
            ]

        chunks = read(step_result.get("content") or [])
        if len(chunks) == 0:
            chunks = [
                chunk
                for m in response_messages
                if m.get("role") == "assistant" and isinstance(m.get("content"), list)
                for chunk in read(m["content"])
            ]
        combined = "\n".join(chunks).strip()
        raise EmptyModelResponseError(
            finish_reason=finish_reason,
            reasoning_tail=None if len(combined) == 0 else combined[-REASONING_TAIL_CHARS:],
        )


def narrow_request_tools(
    available: Mapping[str, Mapping[str, Any]], selected: Mapping[str, Mapping[str, Any]]
) -> dict[str, Mapping[str, Any]]:
    out: dict[str, Mapping[str, Any]] = {}
    for name, tool in selected.items():
        existing = available.get(name)
        if existing is None or tool["name"] != name:
            raise RuntimeError(
                f'The harness "request" stage offered a tool "{tool["name"]}" that is not in this '
                'call\'s tool set. Add tools in the "tools" stage instead.'
            )
        out[name] = (
            {**existing, "description": tool["description"]}
            if isinstance(existing.get("description"), str)
            and existing["description"] != tool.get("description")
            else existing
        )
    if REPLY_TOOL_NAME in available and REPLY_TOOL_NAME not in out:
        out[REPLY_TOOL_NAME] = available[REPLY_TOOL_NAME]
    return out
