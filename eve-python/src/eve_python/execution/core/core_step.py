"""One durable slice of a conversation: drive the kernel until the session must wait.

Port of ``execution/core/core-step.ts`` (upstream-eve/packages/eve/src).

``run_core_step(...)`` hydrates the session's context, resolves who the turn acts for, admits
deliveries, recovers calls a crash interrupted, applies a control (``"clear"``, ``"compact"``,
``{"kind": "end"}``) or a stop (``"cancel"`` or ``{"code", "message"}``), and otherwise runs
kernel steps (``create_kernel``) in one slice (``run_slice``). Every fact is folded into the
live projection and handed to ``on_event``; ``checkpoint`` receives durable snapshots before a
tool starts. It returns ``CoreStepResult``: ``session``, ``serializedContext``, ``react``,
``outcome``, ``stepsRun``, ``cancelled``? and ``idleWakeAt``?.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Literal, NotRequired, TypedDict, cast

from eve_python.context.container import ContextContainer, context_storage
from eve_python.context.core_host import HostPorts, with_core_host
from eve_python.context.key import ContextKey
from eve_python.context.key_names import BUNDLE_CONTEXT_KEY_NAME, SESSION_AGENT_CONTEXT_KEY_NAME
from eve_python.context.keys import (
    AuthKey,
    CapabilitiesKey,
    InitiatorAuthKey,
    LiveCacheScopeKey,
    PendingDataPublicationsKey,
    SessionIdKey,
    SessionKey,
    SteeredByKey,
    UploadPolicyKey,
)
from eve_python.context.logging import create_logger
from eve_python.context.read_only_state import run_in_read_only_state
from eve_python.context.serialize import deserialize_context, serialize_context
from eve_python.definitions.harness.stack import EMPTY_TOOLS
from eve_python.execution.core.kernel_host import clear_session, create_kernel
from eve_python.execution.core.model_call_batching import run_slice
from eve_python.execution.core.step_session import wait_of
from eve_python.harness.messages import create_user_message, normalize_message, user_content_of
from eve_python.harness.session_machine.commit import (
    apply_transition,
    drop_closed_records,
    session_view,
    unchanged_by,
)
from eve_python.harness.session_machine.current import (
    applied_session,
    current_projection,
    enter_session_projection,
    fold_publication,
    record_applied_session,
    save_session_projection,
)
from eve_python.harness.session_machine.data import commit_data_fact
from eve_python.harness.session_machine.deliveries import admit_deliveries, end_session
from eve_python.harness.session_machine.history import change_history
from eve_python.harness.session_machine.transitions import (
    cancel,
    control_delivery_for,
    fail,
    interrupt_started_calls,
)
from eve_python.harness.session_machine.view import is_between_turns, turn_position
from eve_python.harness.session_machine.waiting import announce_waiting
from eve_python.harness.turn_cancellation import (
    TurnCancelledError,
    is_turn_cancellation,
    throw_if_turn_aborted,
)
from eve_python.harness.types import (
    HarnessSession,
    HarnessStepInput,
    KernelConfig,
    ModelMessage,
    SessionPublication,
    StepOutcome,
)
from eve_python.kernel.principal import (
    principal_of,
    resolve_post_deliver_principal,
    resolve_pre_deliver_principal,
)
from eve_python.kernel.session_state import (
    MAX_TURN_INTERRUPTIONS,
    turn_interruptions,
    with_turn_interruptions,
)
from eve_python.protocol.projection import active_turn_id_of
from eve_python.protocol.projection.fold import copy_view
from eve_python.protocol.projection.reader import open_requests
from eve_python.runtime.sessions.session_agent_key import SessionAgentKey
from eve_python.shared.abort import AbortController, AbortSignal
from eve_python.shared.missing import MISSING

log = create_logger("execution.core-step")

AnswerRespondersKey: ContextKey[dict[str, Any]] = ContextKey("eve.answerResponders")

type CoreStop = Literal["cancel"] | Mapping[str, str]
"""``"cancel"`` or ``{"code", "message"}``."""

type CoreControl = Literal["clear", "compact"] | Mapping[str, Any]
"""``"clear"``, ``"compact"`` or ``{"kind": "end", "reason"?}``."""

type OnEvent = Callable[[SessionPublication, Sequence[ModelMessage] | None], Awaitable[None] | None]


class CoreSnapshot(TypedDict):
    """``react(facts)`` runs the harness observers on facts the host committed (a no-op until
    authored ``on`` observers land, roadmap 3.x)."""

    session: HarnessSession
    serializedContext: dict[str, Any]
    react: Callable[[Sequence[Mapping[str, Any]]], Awaitable[None]]


class CoreStepResult(CoreSnapshot):
    outcome: StepOutcome
    stepsRun: int
    cancelled: NotRequired[Literal[True]]
    idleWakeAt: NotRequired[int]


DEFAULT_MAX_CORE_STEPS = 50
TURN_INTERRUPTED: dict[str, str] = {
    "code": "STEP_INTERRUPTED",
    "message": "This turn was interrupted too many times to continue.",
}
STATE_LAYOUT_CONTEXT_KEY = "eve.stateLayout"


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


async def _settle_interrupted_calls(
    ctx: ContextContainer,
    from_session: HarnessSession,
    publish: Callable[..., Awaitable[None]],
    continuations: Sequence[Any] | None,
) -> tuple[bool, HarnessSession]:
    interrupted = interrupt_started_calls(
        session_view(current_projection(ctx), from_session.get("state")), continuations
    )
    if interrupted is None:
        return False, from_session
    session = await apply_transition(from_session, interrupted, publish)
    turn_id = active_turn_id_of(current_projection(ctx))
    if turn_id is None:
        return False, session
    count = turn_interruptions(session.get("state"), turn_id) + 1
    return count > MAX_TURN_INTERRUPTIONS, with_turn_interruptions(session, turn_id, count)


def _has(mapping: Mapping[str, Any] | None, key: str) -> bool:
    return mapping is not None and key in mapping


def _without(mapping: Mapping[str, Any], *keys: str) -> dict[str, Any]:
    return {key: value for key, value in mapping.items() if key not in keys}


async def run_core_step(
    *,
    agent: Any,
    resolve_model: Callable[[Any], Awaitable[Any]],
    tools: Mapping[str, Any],
    session: HarnessSession,
    continuations: Sequence[Any] | None = None,
    external_usage: Callable[[str], Awaitable[Any]] | None = None,
    host_ports: HostPorts | None = None,
    capabilities: Mapping[str, Any] | None = None,
    abort_signal: AbortSignal | None = None,
    steering_signal: AbortSignal | None = None,
    serialized_context: Mapping[str, Any] | None = None,
    input: HarnessStepInput | None = None,
    on_event: OnEvent | None = None,
    checkpoint: Callable[[CoreSnapshot], Awaitable[None]] | None = None,
    control: CoreControl | None = None,
    stop: CoreStop | None = None,
    upload_policy: Any = None,
    now: Callable[[], int] | None = None,
    max_steps: int | None = None,
    priority: Literal["foreground", "background"] | None = None,
) -> CoreStepResult:
    """``runCoreStep(input)`` with ``CoreStepInput``'s fields as keyword arguments."""
    ports = host_ports if host_ports is not None else HostPorts()
    step_lifecycle = ports.step_lifecycle
    in_execute = [False]

    async def emit(
        publication: SessionPublication, messages: Sequence[ModelMessage] | None
    ) -> None:
        if on_event is not None:
            await _maybe_await(on_event(publication, messages))

    async def execute() -> CoreStepResult:
        ctx = await _hydrate_core_context(serialized_context)
        ctx.set(SessionIdKey, session["sessionId"])
        ctx.set(SessionAgentKey, agent)
        if getattr(agent, "id", None) is not None:
            ctx.set_virtual_context(LiveCacheScopeKey, agent.id)
        if capabilities is not None:
            ctx.set(CapabilitiesKey, dict(capabilities))

        hook_cancellation = AbortController()
        effective_abort_signal = (
            hook_cancellation.signal
            if abort_signal is None
            else AbortSignal.any([abort_signal, hook_cancellation.signal])
        )
        current_history: list[Sequence[ModelMessage]] = [session["history"]]
        lifecycle: list[Any] = [None]

        async def flush_pending_data(messages: Sequence[ModelMessage] | None = None) -> None:
            pending = ctx.get(PendingDataPublicationsKey)
            if pending is None or len(pending) == 0:
                return
            queued = list(pending)
            pending.clear()
            if current_projection(ctx)["view"]["session"]["status"] == "ended":
                return
            for entry in queued:
                data_event = fold_publication(
                    ctx, commit_data_fact(entry["data"], entry.get("scope"))
                )
                await emit(data_event, messages)

        async def publish(
            publication: SessionPublication, messages: Sequence[ModelMessage] | None = None
        ) -> None:
            if messages is not None:
                current_history[0] = messages
            await flush_pending_data(messages)
            materialized = fold_publication(ctx, publication)
            await emit(materialized, messages)
            on_publish = (
                None if step_lifecycle is None else getattr(step_lifecycle, "on_publish", None)
            )
            if on_publish is not None:
                events = materialized if isinstance(materialized, list) else [materialized]
                ends = any(event["type"] in ("turn.settled", "session.ended") for event in events)
                can_cancel = not ends and control is None

                def cancel_turn(cancel: Mapping[str, Any]) -> None:
                    reason = cancel.get("reason")
                    hook_cancellation.abort(
                        TurnCancelledError() if reason is None else TurnCancelledError(reason)
                    )

                await on_publish(
                    abort_signal=effective_abort_signal,
                    cancel_turn=cancel_turn if can_cancel else None,
                    ctx=ctx,
                    history=current_history[0],
                    publication=materialized,
                    view=current_projection(ctx)["view"],
                )
                await flush_pending_data(messages)
                if can_cancel:
                    throw_if_turn_aborted(hook_cancellation.signal)

        def snapshot(at: HarnessSession) -> CoreSnapshot:
            async def react(facts: Sequence[Mapping[str, Any]]) -> None:
                await _react_to(ctx, agent, facts, at["history"], not in_execute[0], priority)

            return {
                "react": react,
                "serializedContext": _serialize_core_context(ctx),
                "session": drop_closed_records(
                    save_session_projection(at, ctx), current_projection(ctx)
                ),
            }

        run_checkpoint: Callable[[HarnessSession], Awaitable[None]] | None = None
        if checkpoint is not None:

            async def run_checkpoint_fn(at: HarnessSession) -> None:
                scope = lifecycle[0]
                scope_checkpoint = None if scope is None else getattr(scope, "checkpoint", None)
                if scope_checkpoint is not None:
                    await scope_checkpoint(at)
                await checkpoint(snapshot(at))

            run_checkpoint = run_checkpoint_fn

        settings = agent.settings
        kernel_config = KernelConfig(
            abort_signal=effective_abort_signal,
            capabilities=capabilities,
            checkpoint=run_checkpoint,
            continuations=continuations,
            ctx=ctx,
            eager_tool_execution=settings.get("eagerToolExecution") is True,
            external_usage=external_usage,
            handle_event=publish,
            host_ports=host_ports,
            now=now,
            resolve_model=resolve_model,
            session_usage_limit=(settings.get("limits") or {}).get("sessionUsage"),
            steering_signal=steering_signal,
            tools=tools,
        )

        state: dict[str, Any] = {
            "session": session,
            "input": input,
            "slice": None,
            "cancelled": False,
            "idleWakeAt": None,
        }

        async def scoped() -> None:
            enter_session_projection(ctx, state["session"].get("state"))
            before_view = copy_view(current_projection(ctx)["view"])
            proj = current_projection(ctx)
            prev_auth = ctx.get(AuthKey) if ctx.has(AuthKey) else MISSING
            prev_steered = ctx.get(SteeredByKey) if ctx.has(SteeredByKey) else MISSING
            had_init = ctx.has(InitiatorAuthKey)
            between = is_between_turns(proj)
            open_ids = {row["interactionId"] for row in open_requests(proj["view"])}
            effective_input: HarnessStepInput | None = state["input"]
            raw_answers = None if effective_input is None else effective_input.get("answers")
            has_matching_answers = False
            has_converted_stale_answers = False
            ignored_dropped_answer_delivery = False
            if raw_answers is not None and len(raw_answers) > 0 and effective_input is not None:
                explicit_responder = (
                    effective_input["auth"] if "auth" in effective_input else MISSING
                )
                matched = [a for a in raw_answers if a["interactionId"] in open_ids]
                stale = [a for a in raw_answers if a["interactionId"] not in open_ids]
                has_matching_answers = len(matched) > 0
                if len(stale) > 0:

                    def kept(answer: Mapping[str, Any]) -> bool:
                        if proj["view"]["interactions"].get(answer["interactionId"]) is None:
                            return False
                        responder = (
                            answer["responder"]
                            if "responder" in answer
                            else (None if explicit_responder is MISSING else explicit_responder)
                        )
                        if between:
                            return (
                                explicit_responder is not MISSING
                                and principal_of(cast(Any, responder))
                                == principal_of(cast(Any, explicit_responder))
                            ) or (explicit_responder is MISSING and prev_auth in (MISSING, None))
                        return responder is not None and principal_of(
                            cast(Any, responder)
                        ) == principal_of(cast(Any, prev_auth))

                    kept_stale = [a for a in stale if kept(a)]
                    has_converted_stale_answers = not has_matching_answers and len(kept_stale) > 0
                    next_answers = [*matched, *kept_stale]
                    if len(next_answers) > 0:
                        effective_input = {**effective_input, "answers": next_answers}
                    else:
                        rest = cast(HarnessStepInput, _without(effective_input, "answers"))
                        effective_input = rest
                        ignored_dropped_answer_delivery = (
                            rest.get("message") is None
                            and len(rest.get("context") or []) == 0
                            and len(rest.get("runtimeActionResults") or []) == 0
                            and len(rest.get("history") or []) == 0
                        )
            has_answers = has_matching_answers
            has_msg = (
                has_converted_stale_answers
                or (effective_input is not None and effective_input.get("message") is not None)
                or (
                    effective_input is not None
                    and effective_input.get("context") is not None
                    and len(effective_input["context"]) > 0
                )
            )
            delivery_auth = (
                effective_input["auth"] if _has(effective_input, "auth") else MISSING  # type: ignore[index]
            )
            principal_policy = (effective_input or {}).get("principalPolicy") or "match"
            base: dict[str, Any] = {
                "delivery_auth": delivery_auth,
                "has_delivery": effective_input is not None
                and (has_msg or has_answers or len(effective_input.get("deliveries") or []) > 0),
                "principal_policy": principal_policy,
                "previous_auth": prev_auth,
                "previous_steered_by": prev_steered,
                "session_started": turn_position(proj)["sessionStarted"],
                "started_between_turns": between,
            }
            pre = resolve_pre_deliver_principal(
                **base,
                has_message_payload=has_msg,
                has_open_approval=not between
                and any(
                    row["request"]["kind"] == "approval" for row in open_requests(proj["view"])
                ),
            )
            if _has(effective_input, "initiator") and not had_init:
                ctx.set(InitiatorAuthKey, effective_input["initiator"])  # type: ignore[index]
            elif "setInitiator" in pre and not had_init:
                ctx.set(InitiatorAuthKey, pre["setInitiator"])
            pre_auth = pre["turnAuth"] if "turnAuth" in pre else prev_auth
            post = resolve_post_deliver_principal(
                **base,
                current_auth=cast(Any, pre_auth),
                defer_caller_steered_clear=pre["deferCallerSteeredClear"],
                had_initiator=had_init,
                has_answers=has_answers,
                ignored_active_delivery=False,
                resolved_has_message=has_msg,
            )
            if post["clearInitiator"]:
                ctx.delete(InitiatorAuthKey)
            auth = (
                (None if pre_auth is MISSING else pre_auth)
                if "turnAuth" not in post
                else post["turnAuth"]
            )
            ctx.set(AuthKey, auth)
            steered = (
                post["steeredBy"]
                if "steeredBy" in post
                else pre["steeredBy"]
                if "steeredBy" in pre
                else (effective_input or {}).get("steeredBy")
            )
            if steered is not None:
                if len(steered) == 0:
                    ctx.delete(SteeredByKey)
                else:
                    ctx.set(SteeredByKey, list(steered))
            current_steered_by = ctx.get(SteeredByKey)
            session_auth: dict[str, Any] = {
                "current": auth,
                "initiator": ctx.get(InitiatorAuthKey) if ctx.has(InitiatorAuthKey) else auth,
            }
            if current_steered_by is not None and len(current_steered_by) > 0:
                session_auth["steeredBy"] = current_steered_by
            ctx.set_virtual_context(
                SessionKey, cast(Any, {"auth": session_auth, "sessionId": session["sessionId"]})
            )
            effective_upload_policy = (
                upload_policy
                if upload_policy is not None
                else (effective_input or {}).get("uploadPolicy")
            )
            if effective_upload_policy is not None:
                ctx.set_virtual_context(UploadPolicyKey, effective_upload_policy)
            if (
                has_answers
                and effective_input is not None
                and effective_input.get("answers") is not None
            ):
                explicit = effective_input["auth"] if "auth" in effective_input else MISSING
                if explicit is not MISSING:
                    effective_input = {  # type: ignore[assignment]
                        **effective_input,
                        "answers": [
                            a if "responder" in a else {**a, "responder": explicit}
                            for a in effective_input["answers"]
                        ],
                    }
                entries = list((ctx.get(AnswerRespondersKey) or {}).items())
                for a in effective_input["answers"]:
                    entries.append(
                        (
                            a["responseId"],
                            a["responder"]
                            if "responder" in a
                            else (None if explicit is MISSING else explicit),
                        )
                    )
                ctx.set(AnswerRespondersKey, dict(entries[-32:]))

            was_ended = before_view["session"]["status"] == "ended"
            open_step = (
                None if step_lifecycle is None else getattr(step_lifecycle, "open_step", None)
            )
            if open_step is not None:
                scope = await open_step(
                    abort_signal=effective_abort_signal,
                    agent=agent,
                    ctx=ctx,
                    input=effective_input,
                    now=now,
                    session=state["session"],
                )
                lifecycle[0] = scope
                state["session"] = scope.session
                if hasattr(scope, "step_input"):
                    effective_input = scope.step_input
                current_history[0] = state["session"]["history"]
            state["input"] = effective_input

            scope = lifecycle[0]
            sign_in_completions = (
                None if scope is None else getattr(scope, "sign_in_completions", None)
            )
            active_config = (
                kernel_config
                if sign_in_completions is None
                else _replace(kernel_config, sign_in_completions=sign_in_completions)
            )
            active_step = create_kernel(active_config)

            async def run_body() -> None:
                await _run_body(
                    ctx=ctx,
                    state=state,
                    publish=publish,
                    active_config=active_config,
                    active_step=active_step,
                    continuations=continuations,
                    control=control,
                    stop=stop,
                    max_steps=max_steps,
                    steering_signal=steering_signal,
                    run_checkpoint=run_checkpoint,
                    effective_abort_signal=effective_abort_signal,
                    ignored_dropped_answer_delivery=ignored_dropped_answer_delivery,
                    before_view=before_view,
                    lifecycle=lifecycle[0],
                )

            idle_wake_at = None
            try:
                await run_body()
                scope = lifecycle[0]
                if (
                    scope is not None
                    and not was_ended
                    and current_projection(ctx)["view"]["session"]["status"] == "ended"
                ):
                    on_end = getattr(scope, "on_end", None)
                    if on_end is not None:
                        await on_end("completed")
                if scope is not None:
                    state["slice"] = {
                        **state["slice"],
                        "session": await scope.commit(state["slice"]["session"]),
                    }
                    idle_of = getattr(scope, "idle_wake_at", None)
                    idle_wake_at = None if idle_of is None else idle_of()
            except BaseException as error:
                scope = lifecycle[0]
                if scope is not None:
                    await scope.rollback(error)
                raise
            finally:
                scope = lifecycle[0]
                if scope is not None:
                    await scope.dispose()
            if idle_wake_at is not None:
                state["idleWakeAt"] = idle_wake_at

        await context_storage.run(ctx, scoped)

        slice = state["slice"]
        result: dict[str, Any] = {**snapshot(slice["session"])}
        if state["cancelled"]:
            result["cancelled"] = True
        if state["idleWakeAt"] is not None:
            result["idleWakeAt"] = state["idleWakeAt"]
        result["outcome"] = slice["outcome"]
        result["stepsRun"] = slice["stepsRun"]
        return cast(CoreStepResult, result)

    if abort_signal is not None and abort_signal.aborted:
        abort_signal.throw_if_aborted()
    in_execute[0] = True
    try:
        return await with_core_host(ports, execute)
    finally:
        in_execute[0] = False


def _replace(config: KernelConfig, **changes: Any) -> KernelConfig:
    import dataclasses

    return dataclasses.replace(config, **changes)


async def _run_body(
    *,
    ctx: ContextContainer,
    state: dict[str, Any],
    publish: Callable[..., Awaitable[None]],
    active_config: KernelConfig,
    active_step: Any,
    continuations: Sequence[Any] | None,
    control: CoreControl | None,
    stop: CoreStop | None,
    max_steps: int | None,
    steering_signal: AbortSignal | None,
    run_checkpoint: Callable[[HarnessSession], Awaitable[None]] | None,
    effective_abort_signal: AbortSignal,
    ignored_dropped_answer_delivery: bool,
    before_view: Mapping[str, Any],
    lifecycle: Any,
) -> None:
    import dataclasses

    from eve_python.execution.tool_port.call_executor import with_tool_start_checkpoint

    async def cancel_continuations(from_session: HarnessSession) -> HarnessSession:
        if not continuations:
            return from_session
        pending = (
            session_view(current_projection(ctx), from_session.get("state"))["turn"].get(
                "continuations"
            )
            or []
        )
        if len(pending) == 0:
            return from_session

        async def cancel_all(runtime: Any, store: Any) -> Any:
            for entry in pending:
                driver = next((d for d in continuations if d.kind == entry["kind"]), None)
                if driver is not None:
                    await driver.cancel(runtime, store, entry["callId"])
            return {"outcome": {"kind": "idle"}, "session": store.session()}

        cancelled = await create_kernel(dataclasses.replace(active_config, control=cancel_all))(
            from_session, None
        )
        return cast(HarnessSession, cancelled["session"])

    if stop is None and (control is None or control == "compact"):
        exhausted, state["session"] = await _settle_interrupted_calls(
            ctx, state["session"], publish, continuations
        )
    else:
        exhausted = False

    async def end_now(from_session: HarnessSession, cause: Any, steps_run: int) -> None:
        current = await cancel_continuations(from_session)
        projection = current_projection(ctx)
        view = session_view(projection, current.get("state"))
        if projection["view"]["session"]["status"] == "ended":
            ended = current
        else:
            ending = (
                {"cause": cause, "outcome": "completed"}
                if cause is not None
                else {"control": control_delivery_for(view), "outcome": "completed"}
            )
            ended = await apply_transition(
                current,
                unchanged_by(
                    end_session(projection, **ending),
                    {"batches": [], "remembered": view["turn"]["remembered"]},
                ),
                publish,
            )
        state["slice"] = {
            "outcome": {"kind": "ended"},
            "session": save_session_projection(ended, ctx),
            "stepsRun": steps_run,
        }

    if control is not None:
        if current_projection(ctx)["view"]["session"]["status"] == "ended":
            state["slice"] = {
                "outcome": {"kind": "ended"},
                "session": save_session_projection(state["session"], ctx),
                "stepsRun": 0,
            }
            return
        if isinstance(control, Mapping):
            reason = control.get("reason")
            await end_now(
                state["session"],
                {"policy": reason} if reason is not None and len(reason) > 0 else None,
                0,
            )
            return
        current = (
            await cancel_continuations(state["session"]) if control == "clear" else state["session"]
        )
        if not turn_position(current_projection(ctx))["sessionStarted"]:
            current = await apply_transition(
                current,
                unchanged_by(
                    admit_deliveries([], start={}),
                    session_view(current_projection(ctx), current.get("state"))["turn"],
                ),
                publish,
            )

        async def compact(runtime: Any, store: Any) -> Any:
            try:
                from eve_python.execution.compaction.control import compact_history
            except ImportError as error:
                raise NotImplementedError("Compaction is roadmap 3.x in docs/plan.md") from error
            compacted = await compact_history(runtime, store)
            if compacted["outcome"]["kind"] != "idle":
                return compacted
            wait = wait_of(runtime, store)
            if wait["kind"] == "runnable":
                return {"outcome": {"kind": "continue"}, "session": compacted["session"]}
            if wait["kind"] == "waiting":
                outcome: dict[str, Any] = {"kind": "waiting"}
                if wait.get("wakeAt") is not None:
                    outcome["wakeAt"] = wait["wakeAt"]
                return {"outcome": outcome, "session": compacted["session"]}
            return compacted

        controlled = await create_kernel(
            dataclasses.replace(
                active_config, control=clear_session if control == "clear" else compact
            )
        )(current, None)
        state["slice"] = {
            "outcome": controlled["outcome"],
            "session": save_session_projection(controlled["session"], ctx),
            "stepsRun": 0,
        }
        return

    async def stop_with(how: CoreStop, from_session: HarnessSession) -> None:
        current = await cancel_continuations(from_session) if how == "cancel" else from_session
        view = session_view(current_projection(ctx), current.get("state"))
        stopped = await apply_transition(
            current,
            cancel(view)
            if how == "cancel"
            else fail(view, code=how["code"], message=how["message"]),  # type: ignore[index]
            publish,
        )
        settled = _without(save_session_projection(stopped, ctx), "outputSchema")
        outcome: dict[str, Any] = {"kind": "settled"}
        if how != "cancel":
            outcome["turn"] = {"isError": True, "output": how["message"]}  # type: ignore[index]
        state["slice"] = {"outcome": outcome, "session": settled, "stepsRun": 0}

    effective_input: HarnessStepInput | None = state["input"]
    deliveries = (effective_input or {}).get("deliveries")
    if deliveries is not None and len(deliveries) > 0:
        projection = current_projection(ctx)
        fresh = [
            d for d in deliveries if projection["view"]["deliveries"].get(d["deliveryId"]) is None
        ]
        if len(fresh) > 0:
            try:
                state["session"] = await apply_transition(
                    state["session"],
                    unchanged_by(
                        admit_deliveries(
                            [
                                {
                                    "deliveryId": d["deliveryId"],
                                    **(
                                        {"ignored": {"reason": "unknown-or-unauthorized-response"}}
                                        if ignored_dropped_answer_delivery
                                        else {}
                                    ),
                                }
                                for d in fresh
                            ],
                            start=None if turn_position(projection)["sessionStarted"] else {},
                        ),
                        session_view(projection, state["session"].get("state"))["turn"],
                    ),
                    publish,
                )
            except Exception as error:
                if not is_turn_cancellation(error):
                    raise
                state["cancelled"] = True
                await stop_with("cancel", state["session"])
                return
        if ignored_dropped_answer_delivery:
            effective_input = None
            state["input"] = None
    if stop == "cancel":
        state["cancelled"] = True
    if stop is not None:
        await stop_with(stop, state["session"])
        return
    if exhausted:
        await stop_with(TURN_INTERRUPTED, state["session"])
        return
    record_applied_session(ctx, state["session"])
    session = state["session"]

    def slice_of() -> Awaitable[Any]:
        initial = (
            {**session, "outputSchema": effective_input["outputSchema"]}
            if effective_input is not None and effective_input.get("outputSchema") is not None
            else session
        )
        return run_slice(
            initial_input=effective_input,
            initial_session=cast(HarnessSession, initial),
            max_steps=max_steps if max_steps is not None else DEFAULT_MAX_CORE_STEPS,
            run_step=lambda step: active_step(step["session"], step["stepInput"]),
            steering_signal=steering_signal,
        )

    try:
        if run_checkpoint is None:
            state["slice"] = await slice_of()
        else:
            checkpointer = run_checkpoint

            async def checkpoint_applied() -> None:
                await checkpointer(applied_session(ctx) or session)

            state["slice"] = await with_tool_start_checkpoint(checkpoint_applied, slice_of)
    except Exception as error:
        if not is_turn_cancellation(error) and effective_abort_signal.aborted is not True:
            raise
        state["cancelled"] = True
        applied = applied_session(ctx) or session
        message = normalize_message((effective_input or {}).get("message"))
        await stop_with(
            "cancel",
            applied
            if message is None or len(applied["history"]) > len(session["history"])
            else change_history(
                applied, {"append": [create_user_message("user", user_content_of(message))]}
            ),
        )
    announced = announce_waiting(before_view, current_projection(ctx)["view"])  # type: ignore[arg-type]
    if len(announced) > 0:
        await publish(announced)
        state["slice"] = {
            **state["slice"],
            "session": save_session_projection(state["slice"]["session"], ctx),
        }
    requested_end = None if lifecycle is None else getattr(lifecycle, "requested_end", None)
    end_request = (
        None
        if current_projection(ctx)["view"]["session"]["status"] == "ended" or requested_end is None
        else requested_end()
    )
    if end_request is not None:
        await end_now(
            state["slice"]["session"], {"hook": end_request["hook"]}, state["slice"]["stepsRun"]
        )


async def _react_to(
    ctx: ContextContainer,
    agent: Any,
    facts: Sequence[Mapping[str, Any]],
    history: Sequence[ModelMessage],
    isolate: bool,
    priority: str | None = None,
) -> None:
    if len(facts) == 0:
        return
    try:
        stack = await agent.harness()
        layers = [
            layer
            for layer in stack.layers
            if layer.definition is not None and layer.definition.get("on")
        ]
        if len(layers) == 0:
            return
        from eve_python.definitions.harness.context import harness_context

        async def no_sections() -> list[Any]:
            return []

        async def no_tools() -> Any:
            return EMPTY_TOOLS

        async def run() -> None:
            event_ctx = harness_context(ctx, history=history, system=no_sections, tools=no_tools)
            event_ctx.pop("harness", None)
            for layer in reversed(layers):
                handlers = layer.definition.get("on")
                for fact in facts:
                    handler = handlers.get(fact["type"])
                    if handler is None:
                        continue
                    try:
                        await _maybe_await(handler(fact, event_ctx))
                    except Exception as error:
                        log.warn(
                            "a harness event handler failed",
                            {"error": error, "event": fact["type"]},
                        )

        await context_storage.run(ctx, lambda: run_in_read_only_state(run))
    except Exception as error:
        log.warn("the harness event handlers could not run", {"error": error})


def _serialize_core_context(ctx: ContextContainer) -> dict[str, Any]:
    serialized = serialize_context(ctx)
    for key in (
        SESSION_AGENT_CONTEXT_KEY_NAME,
        BUNDLE_CONTEXT_KEY_NAME,
        STATE_LAYOUT_CONTEXT_KEY,
        UploadPolicyKey.name,
    ):
        serialized.pop(key, None)
    return serialized


async def _hydrate_core_context(serialized: Mapping[str, Any] | None) -> ContextContainer:
    if serialized is None:
        return ContextContainer()
    rest = {
        key: value
        for key, value in serialized.items()
        if key
        not in (SESSION_AGENT_CONTEXT_KEY_NAME, BUNDLE_CONTEXT_KEY_NAME, UploadPolicyKey.name)
    }
    if rest.get(STATE_LAYOUT_CONTEXT_KEY) is None and any(
        value is not None and name.startswith("eve:mount.") for name, value in rest.items()
    ):
        rest[STATE_LAYOUT_CONTEXT_KEY] = 1
    return await deserialize_context(rest)
