"""Running a harness tool and deciding whether a call may run.

Port of ``harness/tools.ts`` (upstream-eve/packages/eve/src).

``build_tool_set`` returns the model-facing declarations as ai-python ``ai.Tool`` objects (eve
returns an AI SDK ``ToolSet``). ``invoke_tool`` returns an awaitable or, for a tool whose
``execute`` is an async generator, an async iterable of progress values; each value is checked
to be JSON, as eve checks it.
"""

from __future__ import annotations

import dataclasses
import inspect
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from typing import Any, NotRequired, TypeGuard, cast

from eve_python.approval.definition import resolve_approval_policy
from eve_python.approval.evaluation import ApprovalMemory, evaluate_approval
from eve_python.approval.status import ApprovalDecision
from eve_python.context.build_callback_context import build_callback_context
from eve_python.context.logging import create_logger
from eve_python.harness.authorization import is_authorization_signal
from eve_python.harness.clearance import Clearance, mint_clearance, require_clearance
from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.shared.abort import AbortController, AbortSignal
from eve_python.shared.async_iterable import is_async_iterable
from eve_python.shared.guards import is_object
from eve_python.shared.json import JsonObject
from eve_python.shared.missing import MISSING
from eve_python.shared.tool_output_serialization import normalize_tool_json_output
from eve_python.shared.value_delta import snapshot_value
from eve_python.tools.definition import ToolExecuteOptions
from eve_python.tools.schema import serialize_model_input_schema, to_model_schema
from eve_python.tools.task_handoff import (
    TaskPromotion,
    call_cancel,
    is_task_promotion,
    read_task_promotion_cancel,
)

_log = create_logger("harness.tools")


def build_tool_set(
    *,
    describe: Callable[[HarnessToolDefinition], str],
    tools: Mapping[str, HarnessToolDefinition],
    disabled_provider_tools: set[str] | frozenset[str] | None = None,
) -> dict[str, Any]:
    import ai

    out: dict[str, Any] = {}
    for definition in tools.values():
        if disabled_provider_tools is not None and definition.name in disabled_provider_tools:
            continue
        schema = to_model_schema(definition.input_schema, "input")
        params = (
            schema.json_schema
            if schema is not None
            else serialize_model_input_schema(definition.input_schema) or {}
        )
        out[definition.name] = ai.Tool(
            kind="function",
            name=definition.name,
            spec=ai.types.tools.ToolSpec(
                description=describe(definition), params=params, strict=False
            ),
        )
    return out


def is_runnable_tool(definition: HarnessToolDefinition | None) -> TypeGuard[HarnessToolDefinition]:
    return definition is not None and definition.execute is not None


type RunnableTool = HarnessToolDefinition


def invoke_tool(
    definition: HarnessToolDefinition,
    input: Any,
    options: ToolExecuteOptions,
    clearance: Clearance,
) -> Awaitable[Any] | AsyncIterator[Any]:
    execute = definition.execute
    assert execute is not None
    try:
        require_clearance(clearance, options.tool_call_id)
        output = execute(input, options)
    except Exception as error:
        return _rejected(error)
    if is_async_iterable(output):
        return _normalize_tool_execute_iterable(output, definition.name, options)
    return _normalize_awaited(output, definition.name, options)


async def _rejected(error: BaseException) -> Any:
    raise error


async def _normalize_awaited(output: Any, tool_name: str, options: ToolExecuteOptions) -> Any:
    value = await output if inspect.isawaitable(output) else output
    return await _normalize_tool_execute_output(value, tool_name, options)


async def _normalize_tool_execute_iterable(
    output: Any, tool_name: str, options: ToolExecuteOptions
) -> AsyncIterator[Any]:
    iterator = output.__aiter__()
    try:
        async for value in iterator:
            yield await _normalize_tool_execute_output(value, tool_name, options)
    finally:
        close = getattr(iterator, "aclose", None)
        if close is not None:
            await close()


async def _normalize_tool_execute_output(
    output: Any, tool_name: str, options: ToolExecuteOptions
) -> Any:
    if is_authorization_signal(output):
        return output
    if is_task_promotion(output):
        assert isinstance(output, TaskPromotion)
        try:
            handoff = normalize_tool_json_output(
                output.handoff,
                boundary="execute",
                tool_call_id=options.tool_call_id,
                tool_name=tool_name,
            )
            return dataclasses.replace(output, handoff=cast(JsonObject, handoff))
        except Exception:
            await call_cancel(read_task_promotion_cancel(output))
            raise
    return normalize_tool_json_output(
        None if output is MISSING else output,
        boundary="execute",
        tool_call_id=options.tool_call_id,
        tool_name=tool_name,
    )


async def build_tool_set_with_provider_tools(
    *,
    describe: Callable[[HarnessToolDefinition], str],
    profile: Any,
    tools: Mapping[str, HarnessToolDefinition],
    disabled_provider_tools: set[str] | frozenset[str] | None = None,
) -> dict[str, Any]:
    out = build_tool_set(
        describe=describe, tools=tools, disabled_provider_tools=disabled_provider_tools
    )
    for definition in tools.values():
        handling = (definition.behavior or {}).get("handling")
        if (
            isinstance(handling, dict)
            and handling.get("kind") == "provider-tool"
            and definition.execute is None
            and (disabled_provider_tools is None or definition.name not in disabled_provider_tools)
        ):
            raise NotImplementedError(
                "Provider-managed tools (web search) are a later roadmap item in docs/plan.md"
            )
    return out


class GateDecision(ApprovalDecision):
    clearance: NotRequired[Clearance]


async def decide_approval(
    definition: HarnessToolDefinition,
    *,
    call_id: str,
    input: Any,
    abort_signal: AbortSignal | None = None,
    approval_memory: ApprovalMemory | None = None,
    recheck: bool = False,
) -> GateDecision:
    if definition.approval is None:
        decision: dict[str, Any] = {"denied": False}
    else:
        context = {
            **build_callback_context(),
            "abortSignal": abort_signal if abort_signal is not None else AbortController().signal,
            "callId": call_id,
            "toolInput": (snapshot_value(input) if recheck else input)
            if is_object(input)
            else None,
            "toolName": definition.name,
        }
        if context["toolInput"] is None:
            del context["toolInput"]
        decision = await evaluate_approval(
            resolve_approval_policy(definition.approval),
            context,
            memory=approval_memory,
            recheck=recheck,
        )
    if decision["denied"] or decision.get("awaitsPerson") is True:
        return decision  # type: ignore[return-value]
    return {**decision, "clearance": mint_clearance(call_id, decision.get("clearedBy"))}  # type: ignore[typeddict-item]
