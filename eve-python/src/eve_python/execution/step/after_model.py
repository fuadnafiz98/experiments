"""What the step does with the model's response: park, continue or settle the turn.

Port of ``execution/step/after-model.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import inspect
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from eve_python.context.logging import create_logger
from eve_python.execution.compaction.engine import with_prompt_measurement
from eve_python.execution.model_port.call.response import (
    append_missing_tool_result_messages,
    extract_tool_result_call_ids,
)
from eve_python.execution.step import host_ports
from eve_python.harness.action_result_helpers import (
    create_tool_result_message_part_from_tool_error,
    is_tool_result_error,
)
from eve_python.harness.final_output import FINAL_OUTPUT_BESIDE_PENDING_CALLS
from eve_python.harness.messages import resolve_assistant_step_text
from eve_python.harness.session_machine.history import change_history
from eve_python.harness.session_machine.suspended_steps import with_result
from eve_python.harness.session_machine.transitions import complete, fail
from eve_python.harness.turn_client_context import clear_turn_client_context_state
from eve_python.kernel.after_model import decide_after_model
from eve_python.protocol.reply_tool import REPLY_TOOL_NAME
from eve_python.shared.provider_tool_history import normalize_provider_tool_history

_log = create_logger("harness.tool-loop")

type Message = Mapping[str, Any]


def _invalid_tool_call_input_errors(tool_calls: Sequence[Mapping[str, Any]]) -> list[Any]:
    from eve_python.execution.tool_port.tool_call_input_errors import (
        get_invalid_tool_call_input_error,
    )

    errors = []
    for tool_call in tool_calls:
        if tool_call["toolName"] == REPLY_TOOL_NAME:
            continue
        tool_error = get_invalid_tool_call_input_error(tool_call=tool_call)
        if tool_error is not None:
            errors.append(tool_error)
    return errors


async def handle_step_result(runtime: Any, store: Any, input: Any) -> Any:
    """``input`` is the ``ModelResponse`` that ``run_model_step`` hands ``on_response``."""
    from eve_python.execution.core.harness_next import run_next_stage
    from eve_python.execution.core.step_session import has_queued_turn_input
    from eve_python.execution.hitl.intake import park_batch

    prompt_messages, result = input.prompt_messages, input.result
    step_output = resolve_assistant_step_text(result["response"]["messages"], result.get("text"))
    invalid_input_tool_errors = _invalid_tool_call_input_errors(result.get("toolCalls") or [])
    raw_response_messages = append_missing_tool_result_messages(
        append=[
            create_tool_result_message_part_from_tool_error(e) for e in invalid_input_tool_errors
        ],
        response_messages=result["response"]["messages"],
    )
    provider_executed_outcome_ids = {
        part["toolCallId"]
        for part in [*(result.get("content") or []), *(result.get("toolResults") or [])]
        if part.get("type") in ("tool-result", "tool-error")
        and part.get("providerExecuted") is True
    }
    normalized = normalize_provider_tool_history(
        messages=raw_response_messages,
        profile={"gateway": input.profile.gateway, "provider": input.profile.provider},
        provider_executed_outcome_ids=provider_executed_outcome_ids,
    )
    response_messages = await host_ports.stage_tool_result_media(
        normalized["messages"], runtime.ctx, runtime.host_ports
    )
    usage = result.get("usage") or {}
    store.set_session(
        {
            **store.session(),
            "compaction": with_prompt_measurement(
                store.session().get("compaction") or {},
                {
                    "inputTokens": usage.get("inputTokens"),
                    "modelId": input.model_id,
                    "promptMessageCount": input.durable_model_prompt_message_count,
                    "promptMessages": prompt_messages,
                    "requestEnvelopeTokens": input.request_envelope_tokens,
                },
            ),
        }
    )

    approval_requests = result.get("approvalRequests") or []
    promoted_tasks = result.get("promotedTasks") or []
    continuations = result.get("continuations") or []
    workflow = result.get("workflow") or []
    sign_ins = result.get("signIns") or []

    if workflow or promoted_tasks or continuations or approval_requests or sign_ins:
        ends_turn = not normalized["outcomeEndsResponse"] and await _step_ends_turn(
            result, response_messages, input.ends_turn_tools
        )
        return await park_batch(
            runtime,
            store,
            ends_turn=True if ends_turn else None,
            excluded_tools=result.get("excludedTools"),
            event=store.position(),
            extend_history=prompt_messages,
            messages=_answer_calls_that_wont_run(response_messages, result),
            tools=input.catalog,
            asks=approval_requests,
            clearances=result.get("policyApprovals"),
            continuations=continuations,
            promoted=promoted_tasks,
            sign_ins=sign_ins,
            workflow_calls=[
                {"input": w["input"], "toolCallId": w["callId"], "toolName": w["toolName"]}
                for w in workflow
            ],
        )

    final_output = (
        None if store.session().get("outputSchema") is None else _extract_final_output(result)
    )
    working_tasks = host_ports.working_task_ids(store.session(), runtime.host_ports)
    called_final_output = final_output is not None
    ends_turn = await _step_ends_turn(result, response_messages, input.ends_turn_tools)
    reject_output = called_final_output and len(working_tasks) > 0
    response_tail: Sequence[Message] = (
        _reject_final_output(runtime, response_messages, result, working_tasks)
        if reject_output
        else response_messages
    )
    has_output_schema = store.session().get("outputSchema") is not None
    decision = decide_after_model(
        called_final_output=called_final_output,
        ends_turn=ends_turn,
        finish_reason=result.get("finishReason"),
        has_output_schema=has_output_schema,
        has_queued_turn_input=has_queued_turn_input(store.view()),
        last_response_role_is_tool=len(response_tail) > 0
        and response_tail[-1].get("role") == "tool",
        outcome_ends_response=normalized["outcomeEndsResponse"],
        working_task_ids=working_tasks,
    )
    history_tail: Sequence[Message] = (
        [
            {
                "content": json.dumps(final_output, separators=(",", ":"), ensure_ascii=False),
                "role": "assistant",
            }
        ]
        if decision["kind"] == "settle_turn" and decision["deliverFinalOutput"]
        else response_tail
    )
    store.set_session(
        change_history(store.session(), {"extend": [*prompt_messages, *history_tail]})  # type: ignore[list-item]
    )

    def default_action() -> dict[str, Any]:
        if decision["kind"] == "continue":
            return {"model": True}
        if decision["kind"] == "hold_tasks":
            return {"wait": "tasks"}
        return {
            "settle": {"text": step_output} if step_output is not None and not ends_turn else {}
        }

    def last_step() -> dict[str, Any]:
        return {
            "finishReason": result.get("finishReason"),
            "text": result.get("text") or "",
            "toolCalls": [
                {"input": call.get("input"), "tool": call["toolName"]}
                for call in result.get("toolCalls") or []
            ],
        }

    next_input: dict[str, Any] = {
        "defaultAction": default_action,
        "lastStep": last_step,
        "modelResult": result,
        **(
            {"modelRetry": decision["retry"]}
            if decision["kind"] == "settle_turn" and decision.get("retry") is not None
            else {}
        ),
        "modelTextEmitted": not ends_turn and step_output is not None and len(step_output) > 0,
        "reason": "model",
        "settle": lambda settled: settle_turn(runtime, store, **_settle_args(settled)),
    }
    return await run_next_stage(runtime, store, next_input)  # type: ignore[arg-type]


def _settle_args(settled: Mapping[str, Any]) -> dict[str, Any]:
    return {"result": settled.get("result"), "step_output": settled.get("stepOutput")}


def _answer_calls_that_wont_run(
    messages: Sequence[Message], result: Mapping[str, Any]
) -> list[Message]:
    answered = extract_tool_result_call_ids(messages)
    final_outputs = [c for c in result.get("toolCalls") or [] if c["toolName"] == REPLY_TOOL_NAME]
    answers = [
        {
            "output": {"type": "error-text", "value": FINAL_OUTPUT_BESIDE_PENDING_CALLS},
            "toolCallId": call["toolCallId"],
            "toolName": call["toolName"],
            "type": "tool-result",
        }
        for call in final_outputs
    ]
    next: list[Any] = list(messages)
    for part in answers:
        if part["toolCallId"] not in answered:
            next = with_result(next, part)  # type: ignore[arg-type]
    return next


async def _step_ends_turn(
    result: Mapping[str, Any],
    response_messages: Sequence[Message],
    ends_turn_tools: Mapping[str, Any],
) -> bool:
    tool_calls = result.get("toolCalls") or []
    if len(tool_calls) == 0:
        return False
    outputs: dict[str, Any] = {}
    for message in response_messages:
        if message.get("role") != "tool":
            continue
        for part in message["content"]:
            if part.get("type") == "tool-result":
                outputs[part["toolCallId"]] = part["output"]
    execute_outputs = {r["toolCallId"]: r.get("output") for r in result.get("toolResults") or []}
    return await calls_end_turn(
        [
            EndingCall(
                failed=(output := outputs.get(call["toolCallId"])) is None
                or is_tool_result_error(output),
                output=execute_outputs.get(call["toolCallId"]),
                tool_call_id=call["toolCallId"],
                tool_name=call["toolName"],
            )
            for call in tool_calls
        ],
        ends_turn_tools,
    )


@dataclass(frozen=True)
class EndingCall:
    tool_call_id: str
    tool_name: str
    failed: bool
    output: Any


async def calls_end_turn(calls: Sequence[EndingCall], ends_turn_tools: Mapping[str, Any]) -> bool:
    ends = False
    for call in calls:
        ends_turn = ends_turn_tools.get(call.tool_name)
        if ends_turn is None or call.failed:
            continue
        if not callable(ends_turn) or await _call_ends_turn(ends_turn, call.output, call):
            ends = True
    return ends


async def _call_ends_turn(
    ends_turn: Callable[[Any], Any], output: Any, tool_call: EndingCall
) -> bool:
    try:
        value = ends_turn(output)
        if inspect.isawaitable(value):
            value = await value
        return value is True
    except Exception as error:
        _log.warn(
            "endsTurn threw; continuing the turn",
            {"callId": tool_call.tool_call_id, "error": error, "toolName": tool_call.tool_name},
        )
        return False


def _reject_final_output(
    runtime: Any,
    response_messages: Sequence[Message],
    result: Mapping[str, Any],
    working_tasks: Sequence[str],
) -> list[Message]:
    call = next(
        (c for c in result.get("toolCalls") or [] if c["toolName"] == REPLY_TOOL_NAME), None
    )
    if call is None:
        return list(response_messages)
    rejection = {
        "output": {
            "type": "error-text",
            "value": host_ports.render_final_output_while_working_error(
                working_tasks, runtime.host_ports
            ),
        },
        "toolCallId": call["toolCallId"],
        "toolName": REPLY_TOOL_NAME,
        "type": "tool-result",
    }
    return [*response_messages, {"content": [rejection], "role": "tool"}]


OUTPUT_SCHEMA_NOT_FULFILLED = {
    "code": "OUTPUT_SCHEMA_NOT_FULFILLED",
    "message": "The agent could not produce a result matching the requested schema.",
}


def _extract_final_output(result: Mapping[str, Any]) -> Any:
    from eve_python.execution.tool_port.tool_call_input_errors import is_invalid_tool_call

    call = next(
        (
            c
            for c in result.get("toolCalls") or []
            if c["toolName"] == REPLY_TOOL_NAME and not is_invalid_tool_call(c)
        ),
        None,
    )
    return None if call is None else call.get("input")


async def settle_turn(
    runtime: Any,
    store: Any,
    *,
    step_output: str | None,
    result: Mapping[str, Any] | None = None,
) -> Any:
    from eve_python.execution.core.step_session import fail_turn_for_effect

    hook_failure = await fail_turn_for_effect(runtime, store)
    if hook_failure is not None:
        return hook_failure
    schema = store.session().get("outputSchema")
    store.set_session(clear_turn_client_context_state(store.session()))
    if schema is None:
        await store.apply(complete(store.view()), store.session()["history"])
        return {
            "outcome": {
                "kind": "settled",
                "turn": {"output": "" if step_output is None else step_output},
            },
            "session": store.session(),
        }
    structured = None if result is None else _extract_final_output(result)
    if structured is None:
        store.set_session({k: v for k, v in store.session().items() if k != "outputSchema"})
        await store.apply(
            fail(
                store.view(),
                code=OUTPUT_SCHEMA_NOT_FULFILLED["code"],
                message=OUTPUT_SCHEMA_NOT_FULFILLED["message"],
            )
        )
        return {
            "outcome": {
                "kind": "settled",
                "turn": {"isError": True, "output": OUTPUT_SCHEMA_NOT_FULFILLED["message"]},
            },
            "session": store.session(),
        }
    store.set_session({k: v for k, v in store.session().items() if k != "outputSchema"})
    await store.apply(complete(store.view()), store.session()["history"])
    return {
        "outcome": {"kind": "settled", "turn": {"output": structured}},
        "session": store.session(),
    }
