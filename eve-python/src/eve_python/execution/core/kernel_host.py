"""The kernel host: one step of the session kernel over the session machine.

Port of ``execution/core/kernel-host.ts`` (upstream-eve/packages/eve/src). ``create_kernel``
returns ``step(session, input=None) -> StepResult``; each step admits human input, opens or
joins the turn, asks the pure kernel (``kernel/decide.py``) what comes next, and then runs the
model, a continuation, the harness ``next`` stage, or parks.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Mapping, Sequence, Set
from typing import Any, cast

from eve_python.context.core_host import with_core_host
from eve_python.execution.core.continuation_driver import inspect_continuations
from eve_python.execution.core.harness_next import run_next_stage
from eve_python.execution.core.step_session import (
    SessionStore,
    StepRuntime,
    clear_task_results,
    create_step_runtime_and_store,
    fail_turn_for_effect,
    has_queued_turn_input,
    now_ms,
    open_turn,
    park_session,
    wait_of,
    working_task_ids,
)
from eve_python.harness.generation_steering import GenerationSteering
from eve_python.harness.hitl.approvals import open_deferred_approvals
from eve_python.harness.hitl.delivery import compact_input, turn_input_only, without_turn_input
from eve_python.harness.hitl.input_queue import queue_input
from eve_python.harness.publication import events_of
from eve_python.harness.session_machine.current import save_projection, step_projection
from eve_python.harness.session_machine.transitions import (
    clear,
    clear_queued_client_context,
    control_delivery_for,
    controlled,
    join,
)
from eve_python.harness.session_machine.view import (
    committed_ending_step,
    ending_step_keys,
    turn_position,
)
from eve_python.harness.types import (
    HarnessSession,
    HarnessStepInput,
    KernelConfig,
    ModelMessage,
    SessionPublication,
    StepFn,
    StepResult,
)
from eve_python.harness.usage_sink import with_usage_sink
from eve_python.kernel.continuation import earliest_wake_at
from eve_python.kernel.decide import (
    KernelSnapshot,
    decide_next,
    parks_before_turn,
    queue_turn_input_first,
)
from eve_python.kernel.wait import due_continuations
from eve_python.protocol.projection import active_turn_id_of
from eve_python.shared.client_context import (
    has_ephemeral_client_context,
    has_waking_turn_input,
    read_client_context,
)
from eve_python.shared.provider_tool_history import awaits_provider_tool_result


class MissingContinuationDriverError(Exception):
    def __init__(self, kind: str, call_id: str) -> None:
        super().__init__(
            f'No continuation driver is registered for kind "{kind}" (tool call "{call_id}").'
        )
        self.name = "MissingContinuationDriverError"


async def clear_session(runtime: StepRuntime, store: SessionStore) -> StepResult:
    delivery = control_delivery_for(store.view(), runtime.config.control_delivery)
    await store.apply(controlled(delivery, "clear", lambda cause: clear(store.view(), cause=cause)))
    return {"outcome": {"kind": "idle"}, "session": clear_task_results(runtime, store.session())}


def create_kernel(config: KernelConfig) -> StepFn:
    environment = config.environment or "unknown"
    eve_version = config.eve_version or "0.0.0"
    if config.instrumentation is not None:
        config.instrumentation.install_ai_sdk_warning_logger()
    defer = [config.defer_caller_steered_clear is True]

    def consume_defer_caller_steered_clear() -> bool:
        if not defer[0]:
            return False
        defer[0] = False
        return True

    async def run_step(
        initial_session: HarnessSession, input: HarnessStepInput | None = None
    ) -> StepResult:
        async def run() -> StepResult:
            async def execute_step(instrumentation: Any = None) -> StepResult:
                current = (
                    initial_session
                    if instrumentation is None or instrumentation.session is None
                    else instrumentation.session
                )
                ctx = config.ctx
                live = step_projection(ctx, current.get("state"))
                generation = GenerationSteering(
                    abort_signal=config.abort_signal,
                    output_started=turn_position(live.read()).get("assistantOutputStarted"),
                    steering_signal=config.steering_signal,
                )
                framework_tools: list[Set[str]] = [frozenset()]

                def is_framework_tool(name: str) -> bool:
                    return name in framework_tools[0]

                def set_framework_tools(names: Set[str]) -> None:
                    framework_tools[0] = names

                emit = (
                    config.handle_event
                    if instrumentation is None
                    else instrumentation.create_handle_event(
                        handle_event=config.handle_event, is_framework_tool=is_framework_tool
                    )
                )

                async def publish(
                    publication: SessionPublication,
                    messages: Sequence[ModelMessage] | None = None,
                ) -> None:
                    for event in events_of(publication):
                        generation.before_event(event)
                    if emit is not None:
                        await emit(publication, messages)
                    else:
                        live.record(publication)

                runtime, store = create_step_runtime_and_store(
                    config=config,
                    consume_defer_caller_steered_clear=consume_defer_caller_steered_clear,
                    ctx=ctx,
                    emit=emit,
                    instrumentation=instrumentation,
                    is_framework_tool=is_framework_tool,
                    live=live,
                    publish=publish,
                    session=current,
                    set_framework_tools=set_framework_tools,
                )
                try:
                    result = await with_usage_sink(
                        ctx, publish, lambda: _drive_kernel(runtime, store, input, generation)
                    )
                    return {**result, "session": save_projection(result["session"], live.read())}
                finally:
                    generation.dispose()

            has_input = input is not None and (
                input.get("message") is not None or len(input.get("answers") or []) > 0
            )
            if config.instrumentation is None:
                return await execute_step()
            return await config.instrumentation.run_step(  # type: ignore[no-any-return]
                {
                    "environment": environment,
                    "eveVersion": eve_version,
                    "hasInput": has_input,
                    "session": initial_session,
                },
                execute_step,
            )

        if config.host_ports is None:
            return await run()
        return await with_core_host(config.host_ports, run)

    return run_step  # type: ignore[return-value]


async def _drive_kernel(
    runtime: StepRuntime,
    store: SessionStore,
    input: HarnessStepInput | None,
    generation: GenerationSteering,
) -> StepResult:
    from eve_python.execution.hitl.intake import (
        admit_human_input,
        apply_human_decisions,
        settle_human_input,
    )
    from eve_python.execution.model_port.call.run import run_model_step
    from eve_python.execution.step.after_model import handle_step_result, settle_turn
    from eve_python.execution.step.direct_reply import is_reply_input, reply_directly
    from eve_python.execution.step.intake import (
        TurnInput,
        consume_task_wake,
        prepare_turn_input,
        settle_runtime_work,
    )

    if runtime.config.control is not None:
        return await runtime.config.control(runtime, store)
    if is_reply_input(store, input):
        return await reply_directly(runtime, store, cast(HarnessStepInput, input))

    ending = ending_step_keys(store.view())

    def snapshot(has_queued: bool = False) -> KernelSnapshot:
        view = store.view()
        session = store.session()
        active_turn_id = active_turn_id_of(view["projection"])
        now = runtime.config.now
        out: KernelSnapshot = {
            "awaitsProviderToolResult": awaits_provider_tool_result(session["history"]),
            "blocked": wait_of(runtime, store, {"hasQueuedTurnInput": has_queued})["kind"]
            == "waiting",
            "continuations": due_continuations(  # type: ignore[typeddict-item]
                cast(Any, inspect_continuations(runtime, store, active_turn_id)),
                now_ms() if now is None else now(),
            ),
            "endingStepCommitted": committed_ending_step(view, ending),
            "hasQueuedClientContext": has_ephemeral_client_context(view["turn"].get("queued")),
            "hasQueuedTurnInput": has_queued_turn_input(view),
            "queuedMessagePresent": (view["turn"].get("queued") or {}).get("message") is not None,
            "workingTaskIds": working_task_ids(runtime, session),
        }
        if active_turn_id is not None:
            out["activeTurnId"] = active_turn_id
        return out

    def idle() -> StepResult:
        return {"outcome": {"kind": "idle"}, "session": store.session()}

    runtime_work = await settle_runtime_work(runtime, store, input)
    if runtime_work is None:
        return idle()
    await store.apply(open_deferred_approvals(store.view()))
    intake = await admit_human_input(
        runtime, store, runtime_work.input, take_queued=not runtime_work.waited
    )
    if intake["kind"] == "stop":
        return intake["result"]  # type: ignore[no-any-return]
    received = intake.get("input")
    message = intake.get("message")
    decided = await settle_human_input(runtime, store, intake)
    settled = snapshot()
    if queue_turn_input_first(
        settled,
        {
            "approvedCount": len(decided["approved"]),
            "settledApprovals": decided["settledApprovals"],
        },
    ):
        await store.apply(queue_input(store.view(), turn_input_only(received)))
        received = without_turn_input(received)
        message = None
    before_turn = snapshot(has_waking_turn_input(received) or has_queued_turn_input(store.view()))
    if parks_before_turn(before_turn, len(decided["approved"])):
        await store.apply(queue_input(store.view(), compact_input(received)))
        return park_session(runtime, store, earliest_wake_at(before_turn["continuations"]))
    turn = await prepare_turn_input(
        store, received, consumed_message=bool(intake.get("consumedMessage")), ctx=runtime.ctx
    )
    deliveries = deliveries_of(input, received)
    if intake.get("opensTurn"):
        failed = await open_turn(
            runtime,
            store,
            deliveries=deliveries,
            input=cast(Any, [*turn.ephemeral, *turn.messages]),
            message=message,
        )
        if failed is not None:
            return failed
    else:
        if deliveries is not None:
            await store.apply(join(store.view(), deliveries=deliveries))  # type: ignore[arg-type]
        if active_turn_id_of(store.view()["projection"]) is None:
            return idle()
    stopped = await fail_turn_for_effect(runtime, store)
    if stopped is None:
        stopped = await apply_human_decisions(runtime, store, decided)
    if stopped is not None:
        return stopped  # type: ignore[no-any-return]

    def driver_for(kind: str, call_id: str) -> Any:
        driver = next(
            (entry for entry in runtime.config.continuations or [] if entry.kind == kind), None
        )
        if driver is None:
            raise MissingContinuationDriverError(kind, call_id)
        return driver

    step = {
        "hasTurnMessages": len(turn.messages) > 0,
        "runtimeEndsTurn": runtime_work.ends_turn,
    }
    decision = decide_next(snapshot(), step)
    while decision["kind"] == "cancel_continuation":
        await driver_for(decision["continuationKind"], decision["callId"]).cancel(  # type: ignore[typeddict-item]
            runtime,
            store,
            decision["callId"],  # type: ignore[typeddict-item]
        )
        decision = decide_next(snapshot(), step)
    explicit_task_wake = consume_task_wake(runtime, store)
    next_state: Mapping[str, Any] = store.view()["turn"].get("next") or {}
    call_wake = next_state.get("lastReason") == "call"
    fresh_input = len(turn.messages) > 0 or bool(intake.get("opensTurn"))
    next_reason: str | None = (
        "tasks"
        if explicit_task_wake
        else "call"
        if call_wake
        else "tasks"
        if runtime_work.waited
        else "input"
        if fresh_input
        else None
    )
    model_turn: list[TurnInput] = [turn]

    async def invoke_model(appended: Mapping[str, Any] | None = None) -> StepResult:
        current = model_turn[0]
        return await run_model_step(  # type: ignore[no-any-return]
            runtime,
            store,
            generation=generation,
            on_response=lambda response: handle_step_result(runtime, store, response),
            turn=current
            if appended is None
            else dataclasses.replace(current, messages=[*current.messages, appended]),
        )

    async def run_next(default_action: Callable[[], Any], reason: str) -> StepResult:
        current = model_turn[0]
        return await run_next_stage(
            runtime,
            store,
            {
                "abortSignal": generation.signal,
                "defaultAction": default_action,
                "reason": reason,  # type: ignore[typeddict-item]
                "runModel": invoke_model,
                "settle": lambda settled: settle_turn(
                    runtime,
                    store,
                    result=settled.get("result"),
                    step_output=settled.get("stepOutput"),
                ),
                "clientContext": current.client_context,
                "turnInput": current.messages,
            },
        )

    async def requeue() -> None:
        await store.apply(
            queue_input(
                store.view(),
                turn_input_only(
                    None if received is None else {**received, "message": turn.message}
                ),
            )
        )

    kind = decision["kind"]
    if kind == "resume_continuation":
        driver = driver_for(decision["continuationKind"], decision["callId"])  # type: ignore[typeddict-item]
        if decision["requeueTurnInput"]:  # type: ignore[typeddict-item]
            await requeue()
        return await driver.resume(runtime, store, decision["callId"])  # type: ignore[no-any-return,typeddict-item]
    if kind == "call_model":
        queued = (
            read_client_context(store.view()["turn"].get("queued"))
            if decision["takeQueuedClientContext"]  # type: ignore[typeddict-item]
            else None
        )
        if queued is not None:
            await store.apply(clear_queued_client_context(store.view()))
            model_turn[0] = dataclasses.replace(
                turn, client_context=[*queued, *(turn.client_context or [])]
            )
        if next_reason is None:
            return await invoke_model()
        return await run_next(lambda: {"model": True}, next_reason)
    if kind == "park":
        return park_session(runtime, store, decision.get("wakeAt"))  # type: ignore[arg-type]
    if kind == "yield_queued":
        await requeue()
        return {"outcome": {"kind": "continue"}, "session": store.session()}
    if kind == "hold":
        return await run_next(lambda: {"wait": "tasks"}, next_reason or "model")
    return await run_next(lambda: {"settle": {}}, next_reason or "model")


def deliveries_of(*inputs: Mapping[str, Any] | None) -> list[dict[str, Any]] | None:
    by_id: dict[str, dict[str, Any]] = {}
    for input in inputs:
        for delivery in (input or {}).get("deliveries") or []:
            by_id.setdefault(delivery["deliveryId"], delivery)
    return None if len(by_id) == 0 else list(by_id.values())
