"""The step's intake: settling runtime work and preparing the turn's input messages.

Port of ``execution/step/intake.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass
from typing import Any

from eve_python.context.keys import UploadPolicyKey
from eve_python.execution.model_port.call.tools import ends_turn_tools
from eve_python.execution.step import host_ports
from eve_python.harness.messages import (
    TOOL_RESULT_BOUNDARY,
    anchor_to_turn,
    create_framework_user_message,
    create_imported_history_messages,
    create_user_message,
    follows_tool_results,
    framework_message_kind_for_step_input,
    normalize_message,
    user_content_of,
)
from eve_python.harness.session_machine.runs import record_late_spend as record_late_spend_fact
from eve_python.harness.session_machine.transitions import finish_run, settle
from eve_python.harness.session_machine.view import active_turn_id, runtime_wait
from eve_python.harness.turn_client_context import get_turn_client_context_state
from eve_python.kernel.session_state import next_task_hold
from eve_python.shared.action_results import resolve_runtime_action_results_for_call_ids
from eve_python.shared.client_context import read_client_context

type Message = Mapping[str, Any]


def consume_task_wake(runtime: Any, store: Any) -> bool:
    session = store.session()
    hold = next_task_hold.read(session.get("state"))
    if hold is None:
        return False
    store.set_session({**session, "state": next_task_hold.write(session.get("state"), None)})
    if hold["turnId"] != store.position().get("turnId"):
        return False
    if hold.get("woke") is True:
        return True
    working = host_ports.working_task_ids(session)
    return any(task_id not in working for task_id in hold["taskIds"])


@dataclass(frozen=True)
class SettledRuntimeWork:
    ends_turn: bool
    input: Mapping[str, Any] | None
    waited: bool


async def settle_runtime_work(
    runtime: Any, store: Any, input: Mapping[str, Any] | None
) -> SettledRuntimeWork | None:
    from eve_python.definitions.harness.stack import step_catalog
    from eve_python.execution.core.step_session import step_source_of
    from eve_python.execution.step.after_model import EndingCall, calls_end_turn
    from eve_python.execution.tool_port.coordination import (
        forget_finished_runs,
        runtime_result_calls,
    )

    pending = runtime_wait(store.session().get("state"))
    if pending is None:
        await _record_late_spend(store, (input or {}).get("delegatedUsage"), set())
        if input is None or input.get("delegatedUsage") is None:
            return SettledRuntimeWork(ends_turn=False, input=input, waited=False)
        rest = {k: v for k, v in input.items() if k != "delegatedUsage"}
        return SettledRuntimeWork(ends_turn=False, input=rest, waited=False)
    ready = resolve_runtime_action_results_for_call_ids(
        pending_call_ids=pending["callIds"],
        results=(input or {}).get("runtimeActionResults") or [],
    )
    if ready is None:
        return None
    finished = forget_finished_runs(store.session(), ready, pending["event"]["turnId"])
    store.set_session(finished["session"])
    await store.apply(finish_run(store.view(), request_ids=finished["requestIds"]))
    catalog = await step_catalog(step_source_of(runtime, store))
    view = store.view()
    raw_result_calls = {
        *(
            call_id
            for batch in view["turn"]["batches"]
            if batch.get("owner") is not None
            for call_id in batch["work"]
        ),
        *(
            result["callId"]
            for result in ready
            if (view["projection"]["view"]["calls"].get(result["callId"]) or {}).get("taskId")
            is not None
        ),
    }
    results = await runtime_result_calls(ready, catalog, runtime.ctx, raw_result_calls)
    staged = await host_ports.stage_tool_result_media(
        [{"role": "tool", "content": [r["part"] for r in results]}], runtime.ctx
    )
    parts = [
        part
        for message in staged
        if message.get("role") == "tool"
        for part in message["content"]
        if part.get("type") == "tool-result"
    ]
    usage = (input or {}).get("delegatedUsage") or {}
    await _record_late_spend(store, usage, {r["part"]["toolCallId"] for r in results})
    batches = store.view()["turn"]["batches"]
    await store.apply(
        settle(
            store.view(),
            results=[
                {
                    **result,  # type: ignore[typeddict-item]
                    "part": parts[index],
                    "usage": usage.get(result["part"]["toolCallId"]),
                }
                for index, result in enumerate(results)
            ],
            continuations=runtime.config.continuations,
        )
    )
    settled_ids = {r["part"]["toolCallId"] for r in results}
    ends_turn = (
        len(batches) > 0
        and all(
            work["phase"]["kind"] == "settled" or call_id in settled_ids
            for batch in batches
            for call_id, work in batch["work"].items()
        )
        and await calls_end_turn(
            [
                EndingCall(
                    failed=r["result"].get("isError") is True,
                    output=r["result"].get("output"),
                    tool_call_id=r["part"]["toolCallId"],
                    tool_name=r["part"]["toolName"],
                )
                for r in results
            ],
            ends_turn_tools(catalog, runtime.ends_turn),
        )
    )
    if input is None:
        return SettledRuntimeWork(ends_turn=ends_turn, input=input, waited=True)
    rest = {k: v for k, v in input.items() if k not in ("delegatedUsage", "runtimeActionResults")}
    return SettledRuntimeWork(ends_turn=ends_turn, input=rest, waited=True)


async def _record_late_spend(
    store: Any, usage: Mapping[str, Any] | None, settled: Set[str]
) -> None:
    late = [spent for call_id, spent in (usage or {}).items() if call_id not in settled]
    if len(late) > 0:
        await store.publish(record_late_spend_fact(late))


@dataclass(frozen=True)
class TurnInput:
    turn_id: str
    client_context: Sequence[str] | None
    stored_client_context: Mapping[str, Any] | None
    ephemeral: Sequence[Message]
    messages: Sequence[Message]
    has_user_message: bool
    message: Any


async def prepare_turn_input(
    store: Any,
    input: Mapping[str, Any] | None,
    *,
    consumed_message: bool,
    ctx: Any,
) -> TurnInput:
    if input is not None and input.get("uploadPolicy") is not None:
        ctx.set_virtual_context(UploadPolicyKey, input["uploadPolicy"])
    turn_id = active_turn_id(store.position())
    session = store.session()
    stored_client_context = get_turn_client_context_state(session.get("state"), turn_id)
    client_context = read_client_context(input)
    ephemeral_source = (
        client_context
        if client_context is not None
        else None
        if stored_client_context is None
        else stored_client_context["messages"]
    )
    ephemeral = [
        create_framework_user_message("context.instruction", content)
        for content in ephemeral_source or []
    ]
    imported = await host_ports.stage_history_attachments(
        create_imported_history_messages((input or {}).get("history") or [], session["history"]),
        ctx,
    )
    messages: list[Message] = [
        *imported,
        *(
            anchor_to_turn(create_framework_user_message("context.instruction", entry), turn_id)
            for entry in (input or {}).get("context") or []
        ),
    ]
    kind = framework_message_kind_for_step_input(input)  # type: ignore[arg-type]
    content = normalize_message((input or {}).get("message"))
    staged = (
        await host_ports.stage_attachments_to_sandbox(user_content_of(content), ctx)
        if content is not None and not consumed_message
        else None
    )
    has_user_message = staged is not None and kind is None
    if has_user_message and follows_tool_results(imported):
        messages.insert(len(imported), {"content": TOOL_RESULT_BOUNDARY, "role": "assistant"})
    if staged is not None:
        if _is_continuation(store, input):
            messages.append(
                anchor_to_turn(
                    create_framework_user_message("context.instruction", CONTINUATION_NOTE), turn_id
                )
            )
        messages.append(
            anchor_to_turn(
                create_user_message("user", staged)
                if kind is None
                else create_framework_user_message(kind, staged),
                turn_id,
            )
        )
    return TurnInput(
        client_context=client_context,
        ephemeral=ephemeral,
        has_user_message=has_user_message,
        message=staged,
        messages=messages,
        stored_client_context=stored_client_context,
        turn_id=turn_id,
    )


CONTINUATION_NOTE = "The next message was sent automatically after the last turn, not by a person."


def _is_continuation(store: Any, input: Mapping[str, Any] | None) -> bool:
    deliveries = (input or {}).get("deliveries") or []
    rows = store.view()["projection"]["view"]["deliveries"]
    return len(deliveries) > 0 and all(
        isinstance((source := (rows.get(d["deliveryId"]) or {}).get("source")), Mapping)
        and source.get("hook") is not None
        for d in deliveries
    )


def following_tool_results(turn: TurnInput) -> list[Message]:
    return [
        *(
            [{"content": TOOL_RESULT_BOUNDARY, "role": "assistant"}]
            if turn.has_user_message
            else []
        ),
        *turn.messages,
    ]
