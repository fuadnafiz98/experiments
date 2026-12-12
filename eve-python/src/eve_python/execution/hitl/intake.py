"""Admitting human input into a step: sign-in completions, responders, answers, approvals.

Port of ``execution/hitl/intake.ts`` (upstream-eve/packages/eve/src). ``runtime`` and ``store``
are ``execution.core.step_session``'s ``StepRuntime`` and ``SessionStore``. Results are
camelCase dicts like eve's object literals.

``runIntakeStage`` (``definitions/harness/stack.ts``) is ported here as ``run_intake_stage``,
over the stack's internal ``intake`` stages.
"""

from __future__ import annotations

import asyncio
import inspect
import weakref
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, Literal, NotRequired, TypedDict

from eve_python.approval.requester_only import same_responder
from eve_python.context.core_host import core_host, resolved_core_host
from eve_python.context.keys import AuthKey, SessionKey
from eve_python.context.turn_authority import clear_turn_steered_by
from eve_python.execution.hitl.approved_calls import run_approved_calls, sign_in_reports
from eve_python.execution.tasks.tool_entry_point import with_own_outputs
from eve_python.harness.authorization import SignInCompletedKey
from eve_python.harness.hitl.approvals import (
    admit_answers,
    approval_memory,
    ask_approvals,
    ask_rechecked_approvals,
    dispatch,
    response_policy_request_ids,
    settle_approvals,
    withdraw_unavailable,
)
from eve_python.harness.hitl.budget import (
    DEFAULT_SESSION_USAGE_LIMIT,
    check_session_usage_limit,
)
from eve_python.harness.hitl.delivery import compact_input, is_empty_input, without_responses
from eve_python.harness.hitl.input_queue import clear_queued_input, queue_input
from eve_python.harness.hitl.limits import open_limit, request_limit, settle_limit
from eve_python.harness.hitl.responders import check_responders, weigh_responders
from eve_python.harness.hitl.sign_in_requests import require_sign_in, withdraw_sign_ins
from eve_python.harness.hitl.sign_ins import sign_in_attempt_key
from eve_python.harness.inline_tool_authorization import resolve_inline_authorization_interrupt
from eve_python.harness.interaction_facts import sign_in_interaction_id
from eve_python.harness.messages import coalesce_turn_inputs
from eve_python.harness.session_machine.commit import committed_messages
from eve_python.harness.session_machine.history import change_history
from eve_python.harness.session_machine.transitions import (
    complete_sign_in,
    fail,
    runnable_calls,
    save_continuations,
    settle,
    suspend_step,
)
from eve_python.harness.turn_cancellation import SessionLimitDeclinedError, throw_if_turn_aborted
from eve_python.models.definition import is_model_sign_in_name
from eve_python.protocol.catalog_tools import SEARCH_TOOL_NAME
from eve_python.protocol.projection.selectors import call_run, run_turn
from eve_python.shared.client_context import (
    attach_client_context,
    preserve_client_context,
    read_client_context,
)
from eve_python.shared.harness_definition import internal_stages_of
from eve_python.tools.task_handoff import cancel_promoted_tasks

if TYPE_CHECKING:
    from eve_python.definitions.harness.stack import HarnessStack

# ``definitions.harness.stack`` and ``execution.core.step_session`` load lazily: they import the
# model step, which loads after this layer.

__all__ = [
    "HumanDecisions",
    "HumanInputIntake",
    "admit_human_input",
    "apply_human_decisions",
    "ask_step_approvals",
    "effective_session_usage",
    "enforce_budget",
    "human_input_context",
    "park_batch",
    "run_intake_stage",
    "settle_human_input",
    "stop_for_sign_in",
]


async def run_intake_stage(
    stack: HarnessStack,
    base_ctx: Mapping[str, Any],
    bottom: Callable[[Mapping[str, Any]], Awaitable[dict[str, Any]]],
) -> dict[str, Any]:
    from eve_python.definitions.harness.stack import run_onion

    intakes = []
    for layer in stack.layers:
        definition = layer.definition
        intake = None if definition is None else internal_stages_of(definition).get("intake")
        if intake is not None:
            intakes.append(intake)

    def invoke(
        intake: Any, ctx: Mapping[str, Any], below: Callable[..., Awaitable[Any]], _index: int
    ) -> Any:
        return intake(
            ctx, lambda override=None: below(ctx if override is None else {**ctx, **override})
        )

    return await run_onion(intakes, base_ctx, invoke, bottom, False)


async def _apply_ending_sign_ins(
    ctx: Any, store: Any, transition: Mapping[str, Any], history: Sequence[Any] | None = None
) -> None:
    authorization = core_host().authorization
    if authorization is not None:
        await authorization.settle_ending_sign_ins(
            ctx,
            store.session()["sessionId"],
            store.view()["projection"]["view"],
            transition["events"],
        )
    await store.apply(transition, history)


def _step_sign_in_waiter(ctx: Any, session_id: str) -> Any:
    authorization = core_host().authorization
    return None if authorization is None else authorization.step_sign_in_waiter(ctx, session_id)


class HumanInputIntake(TypedDict):
    """``{"kind": "stop", "result"}`` or ``{"kind": "run", "input", "message"?,
    "consumedMessage", "opensTurn", "steer"}``."""

    kind: Literal["stop", "run"]
    result: NotRequired[Any]
    input: NotRequired[dict[str, Any] | None]
    message: NotRequired[Any]
    consumedMessage: NotRequired[bool]
    opensTurn: NotRequired[bool]
    steer: NotRequired[bool]


async def admit_human_input(
    runtime: Any, store: Any, input: Mapping[str, Any] | None, *, take_queued: bool
) -> HumanInputIntake:
    from eve_python.definitions.harness.stack import session_harness
    from eve_python.execution.core.step_session import now_ms

    config = runtime.config
    completions = config.sign_in_completions
    if completions is not None and len(completions["challenges"]) > 0:
        await store.apply(
            complete_sign_in(
                store.view(),
                completions=completions["challenges"],
                declined=completions["declined"],
            )
        )
    weighed: Any = await weigh_responders(
        store.view(), ctx=runtime.ctx, now=now_ms(), tools=lambda: _tools_of(runtime, store)
    )
    await store.apply(weighed)
    if weighed.get("clientContext") is not None:
        await store.apply(
            queue_input(store.view(), attach_client_context({}, weighed["clientContext"]))
        )
    if len(weighed["unavailable"]) > 0:
        searchable = (await _tools_of(runtime, store)).get(SEARCH_TOOL_NAME) is not None
        await store.apply(
            withdraw_unavailable(
                store.view(), interaction_ids=weighed["unavailable"], searchable=searchable
            )
        )
    if len(weighed["challenges"]) > 0:
        await _apply_ending_sign_ins(
            runtime.ctx,
            store,
            require_sign_in(
                store.view(),
                challenges=weighed["challenges"],
                wait_on=_step_sign_in_waiter(runtime.ctx, store.session()["sessionId"]),
                queued=input,
            ),
        )
        return {"kind": "stop", "result": await _park(runtime, store)}
    typed_answers = config.typed_answers is not False
    prior_queued = store.view()["turn"].get("queued") if take_queued else None
    limit = open_limit(store.view())
    stack = await session_harness(runtime.ctx)

    async def bottom(ctx: Mapping[str, Any]) -> dict[str, Any]:
        incoming = ctx.get("input")
        queued = ctx.get("queued")
        merged = (
            incoming
            if queued is None
            else queued
            if incoming is None
            else coalesce_turn_inputs(queued, incoming)
        )
        return {"input": merged, "rawInput": merged}

    intake_result = await run_intake_stage(
        stack,
        {
            "hasOpenLimit": limit is not None,
            "input": input,
            "queued": prior_queued,
            "takeQueued": take_queued,
            "typedAnswersAllowed": typed_answers,
            "view": store.view(),
        },
        bottom,
    )
    if take_queued and store.view()["turn"].get("queued") is not None:
        await store.apply(clear_queued_input(store.view()))
    raw_input = intake_result.get("rawInput")
    delivered_input = raw_input if raw_input is not None else intake_result.get("input")
    result_input = intake_result.get("input")
    typed_message = (
        intake_result["typedMessage"]
        if "typedMessage" in intake_result
        else None
        if result_input is None
        else result_input.get("message")
    )
    messaged = (
        delivered_input is not None
        and delivered_input.get("message") is not None
        and typed_message is not None
    ) or intake_result.get("displayMessage") is not None
    steer = messaged and limit is None
    answered = (
        await _withdraw_steered_sign_ins(runtime, store, result_input) if steer else result_input
    )
    check = check_responders(store.view(), answered, now_ms(), runtime.ctx)
    consumed_message = answered is not None and answered.get("messageConsumed") is True
    answer_only = (
        input is not None
        and not _has_runnable_input(input, consumed_message)
        and intake_result.get("displayMessage") is None
    )
    incoming_context = read_client_context(input)
    weigh_ids = list(check["weigh"])
    context_id = weigh_ids[0] if weigh_ids else None
    defer_context_to_weigh = (
        answer_only
        and len(check["admit"]) == 0
        and context_id is not None
        and incoming_context is not None
    )
    checked: Any = (
        {
            **check,
            "weigh": {
                id: {**pending, "contextId": context_id} for id, pending in check["weigh"].items()
            },
        }
        if defer_context_to_weigh
        else check
    )
    await store.apply(
        admit_answers(
            store.view(),
            check=checked,
            delivery=answered,
            ignored_delivery_ids=intake_result.get("ignoredDeliveryIds"),
            responder_context={context_id: incoming_context}  # type: ignore[dict-item]
            if defer_context_to_weigh
            else None,
        )
    )
    if len(checked["weigh"]) > 0:
        queued = (
            preserve_client_context(compact_input(without_responses(answered)), prior_queued)
            if defer_context_to_weigh
            else compact_input(without_responses(answered))
        )
        await store.apply(queue_input(store.view(), queued))
        return {
            "kind": "stop",
            "result": {"outcome": {"kind": "continue"}, "session": store.session()},
        }
    if runtime.consume_defer_caller_steered_clear():
        if not consumed_message and messaged:
            _clear_steered_by(runtime)
    dropped_incoming = (
        answer_only
        and input is not None
        and (
            len(input.get("answers") or []) > 0
            or (consumed_message and (prior_queued is None or prior_queued.get("message") is None))
        )
        and len(check["admit"]) == 0
    )
    remaining = without_responses(answered)
    out: HumanInputIntake = {
        "consumedMessage": consumed_message,
        "input": _without_unadmitted_incoming(remaining, input, prior_queued)  # type: ignore[arg-type]
        if dropped_incoming
        else remaining,
        "kind": "run",
        "opensTurn": _has_turn_input(delivered_input) or _has_turn_input(answered),
        "steer": steer and not consumed_message,
    }
    if not consumed_message:
        display = intake_result.get("displayMessage")
        message = (
            display
            if display is not None
            else None
            if delivered_input is None
            else delivered_input.get("message")
        )
        if message is not None:
            out["message"] = message
    return out


class HumanDecisions(TypedDict):
    approved: list[Any]
    settledApprovals: bool
    limit: NotRequired[dict[str, bool]]


async def settle_human_input(runtime: Any, store: Any, intake: Mapping[str, Any]) -> HumanDecisions:
    limit = settle_limit(store.view())
    if len(limit["events"]) > 0:
        await store.apply(limit)
    if len(store.view()["turn"]["batches"]) > 0:
        await _tools_of(runtime, store)
    settled = settle_approvals(store.view(), steer=intake["steer"])
    await store.apply(settled)
    view = store.view()
    approved = [
        {"approval": approval, "batch": batch}
        for batch in view["turn"]["batches"]
        for approval in runnable_calls(view, batch)
    ]
    if _caller_approved_settled(runtime, approved):
        _clear_steered_by(runtime)
    decisions: HumanDecisions = {
        "approved": approved,
        "settledApprovals": settled["answered"],  # type: ignore[typeddict-item]
    }
    if limit.get("limit") is not None:  # type: ignore[typeddict-item]
        decisions["limit"] = limit["limit"]  # type: ignore[typeddict-item]
    return decisions


async def apply_human_decisions(runtime: Any, store: Any, decided: Mapping[str, Any]) -> Any:
    """Returns a ``StepResult`` or ``None``."""
    limit = decided.get("limit")
    if limit is not None and limit["granted"] is False:
        raise SessionLimitDeclinedError()
    await store.apply(settle(store.view(), results=[], continuations=runtime.config.continuations))
    return await _run_approved(runtime, store, decided["approved"])


async def _park(runtime: Any, store: Any) -> Any:
    from eve_python.execution.core.step_session import park_session

    parked = park_session(runtime, store)
    return await parked if inspect.isawaitable(parked) else parked


async def _run_approved(runtime: Any, store: Any, approved: Sequence[Mapping[str, Any]]) -> Any:
    if len(approved) == 0:
        return None
    by_batch: list[tuple[Any, list[Any]]] = []
    for entry in approved:
        same = next((g for g in by_batch if g[0] is entry["batch"]), None)
        if same is None:
            by_batch.append((entry["batch"], [entry["approval"]]))
        else:
            same[1].append(entry["approval"])
    claimed: set[str] = set()
    groups: list[dict[str, Any]] = []
    for parked, approvals in by_batch:
        tools = await _tools_of(runtime, store)
        groups.append(
            {
                "approvals": [_reporting_once(store.view(), a, claimed) for a in approvals],
                "parked": parked,
                "tools": tools if parked.get("owner") is None else with_own_outputs(tools),
            }
        )
    calls = [approval for group in groups for approval in group["approvals"]]
    framework: set[str] = set()
    for group in groups:
        for approval in group["approvals"]:
            definition = group["tools"].get(approval["call"]["toolName"])
            if definition is not None and getattr(definition, "framework_tool", None) is True:
                framework.add(approval["call"]["toolName"])
    runtime.set_framework_tools(framework)
    sign_ins = sign_in_reports(publish=store.publish, view=lambda: store.view())
    runtime.ctx.set_virtual_context(SignInCompletedKey, sign_ins.completed(calls))

    async def run_group(group: Mapping[str, Any]) -> dict[str, Any]:
        approvals = group["approvals"]
        parked = group["parked"]
        tools = group["tools"]
        view = store.view()["projection"]["view"]
        call = view["calls"].get(approvals[0]["call"]["callId"])
        run_id = None if call is None else call_run(view, call)
        run = None if run_id is None else view["runs"].get(run_id)
        attempt = (
            None
            if run is None or run.get("attempt") is None or runtime.instrumentation is None
            else runtime.instrumentation.prepare_attempt(
                {
                    "runId": run["runId"],
                    "attempt": run["attempt"],
                    "stepIndex": run["step"],
                    "turnId": run_turn(view, run["runId"]),
                    "isFrameworkTool": runtime.is_framework_tool,
                }
            )
        )
        checkpoint = runtime.config.checkpoint

        async def before_tool_start() -> None:
            if checkpoint is not None:
                await checkpoint(store.session())

        result = await run_approved_calls(
            abort_signal=runtime.config.abort_signal,
            allow_task_promotion=parked.get("owner") is None,
            approval_memory=approval_memory(store.view()),
            approvals=approvals,
            before_tool_start=before_tool_start,
            continuations=runtime.config.continuations,
            ctx=runtime.ctx,
            event=parked["key"],
            excluded_tools=parked.get("excludedTools"),
            messages=store.session()["history"],
            publish=store.publish,
            responder_of=lambda approval: approval.get("responder"),
            telemetry=_read(attempt, "telemetry"),
            sign_ins=sign_ins,
            tools=tools,
            view=lambda: store.view(),
        )
        return {**result, "parked": parked, "tools": tools}

    ran = await asyncio.gather(*(run_group(group) for group in groups), return_exceptions=True)
    runtime.ctx.delete(SignInCompletedKey)
    fulfilled = [run for run in ran if not isinstance(run, BaseException)]
    all_promoted = [task for run in fulfilled for task in run["promotedTasks"]]
    rejected = next((run for run in ran if isinstance(run, BaseException)), None)
    if rejected is not None:
        await cancel_promoted_tasks(all_promoted)
        raise rejected
    abort_signal = runtime.config.abort_signal
    aborted = abort_signal is not None and abort_signal.aborted
    if aborted:
        await cancel_promoted_tasks(all_promoted)
    tasks: list[Any] = []
    try:
        for run in fulfilled:
            dispatch_input: dict[str, Any] = {
                "calls": [
                    {"input": w["input"], "toolCallId": w["callId"], "toolName": w["toolName"]}
                    for w in run["workflow"]
                ],
                "clearances": run["clearances"],
                "promoted": [] if aborted else run["promotedTasks"],
                "tools": run["tools"],
                "turnId": run["parked"]["key"]["turnId"],
            }
            if run["parked"].get("owner") is not None:
                dispatch_input["owner"] = run["parked"]["owner"]
            tasks.extend(_dispatch_calls(store, dispatch_input))
    except BaseException:
        if not aborted:
            await cancel_promoted_tasks(all_promoted)
        raise
    if len(tasks) > 0:
        await store.apply(dispatch(store.view(), tasks=tasks))
    continuations = [c for run in fulfilled for c in run["continuations"]]
    if len(continuations) > 0:
        await store.apply(save_continuations(store.view(), continuations))
    await store.apply(
        settle(
            store.view(),
            results=[r for run in fulfilled for r in run["settled"]],
            continuations=runtime.config.continuations,
        )
    )
    asks = [ask for run in fulfilled for ask in run["approvals"]]
    if len(asks) > 0:
        await store.apply(
            ask_rechecked_approvals(
                store.view(),
                requests=asks,
                response_auth_required_request_ids=[
                    id
                    for run in fulfilled
                    for id in response_policy_request_ids(run["tools"], run["approvals"])
                ],
            )
        )
    throw_if_turn_aborted(abort_signal)
    sign_in = resolve_inline_authorization_interrupt(
        sign_ins=[s for run in fulfilled for s in run["signIns"]]
    )
    if sign_in is None:
        return None
    by_call_id = {approval["call"]["callId"]: approval for approval in calls}

    def with_approval(stopped: Mapping[str, Any]) -> Mapping[str, Any]:
        approval = by_call_id.get(stopped["call"]["callId"])
        return stopped if approval is None else {**stopped, "approval": approval}

    await _apply_ending_sign_ins(
        runtime.ctx,
        store,
        require_sign_in(
            store.view(),
            calls=[with_approval(stopped) for stopped in sign_in["calls"]],
            challenges=sign_in["challenges"],
            wait_on=_step_sign_in_waiter(runtime.ctx, store.session()["sessionId"]),
        ),
        store.session()["history"],
    )
    return await _park(runtime, store)


def _read(value: Any, key: str) -> Any:
    if value is None:
        return None
    if isinstance(value, Mapping):
        return value.get(key)
    return getattr(value, key, None)


def _dispatch_calls(store: Any, input: Mapping[str, Any]) -> list[Any]:
    dispatched = resolved_core_host().background_tasks.dispatch_calls(store.session(), input)
    store.set_session(dispatched["session"])
    return list(dispatched["requests"])


def _reporting_once(
    view: Mapping[str, Any], call: Mapping[str, Any], claimed: set[str]
) -> dict[str, Any]:
    interactions = view["projection"]["view"]["interactions"]
    sign_ins = []
    for challenge in call.get("signIns") or []:
        key = sign_in_attempt_key(challenge)
        row = interactions.get(sign_in_interaction_id(challenge))
        open = row is not None and row.get("status") == "open"
        if key in claimed or not open:
            continue
        claimed.add(key)
        sign_ins.append(challenge)
    return {**call, "signIns": sign_ins}


_step_tools: weakref.WeakKeyDictionary[Any, asyncio.Future[Any]] = weakref.WeakKeyDictionary()


def _tools_of(runtime: Any, store: Any) -> asyncio.Future[Any]:
    from eve_python.definitions.harness.stack import step_catalog
    from eve_python.execution.core.step_session import step_source_of

    tools = _step_tools.get(runtime)
    if tools is None:
        tools = asyncio.ensure_future(step_catalog(step_source_of(runtime, store)))
        _step_tools[runtime] = tools

        def forget(done: asyncio.Future[Any]) -> None:
            if done.cancelled() or done.exception() is not None:
                _step_tools.pop(runtime, None)

        tools.add_done_callback(forget)
    return tools


_STEERED_SIGN_IN_REASON = "Cancelled because a new message arrived."


async def _withdraw_steered_sign_ins(
    runtime: Any, store: Any, input: Mapping[str, Any] | None
) -> dict[str, Any] | None:
    names: dict[str, None] = {}
    for challenge in store.view()["signIns"]:
        name = challenge["name"]
        if is_model_sign_in_name(name):
            display = challenge["challenge"].get("displayName")
            name = display if display is not None else name
        names[name] = None
    if len(names) == 0:
        return None if input is None else dict(input)
    await _apply_ending_sign_ins(
        runtime.ctx,
        store,
        withdraw_sign_ins(store.view(), _STEERED_SIGN_IN_REASON, runtime.config.continuations),
    )
    return {
        **(input or {}),
        "context": [
            *((input or {}).get("context") or []),
            f"Sign-in to {', '.join(names)} was cancelled because the user sent a new message "
            "instead, and it won't be asked for again in this turn. If the new message still "
            "needs it, tell the user the action needs that access and that they can ask again "
            "to sign in.",
        ],
    }


def _has_turn_input(input: Mapping[str, Any] | None) -> bool:
    if input is None:
        return False
    return (
        input.get("message") is not None
        or len(input.get("answers") or []) > 0
        or len(input.get("context") or []) > 0
    )


def _has_runnable_input(input: Mapping[str, Any] | None, consumed_message: bool) -> bool:
    if input is None:
        return False
    return (
        (input.get("message") is not None and not consumed_message)
        or len(input.get("context") or []) > 0
        or len(input.get("history") or []) > 0
        or input.get("outputSchema") is not None
        or len(input.get("runtimeActionResults") or []) > 0
    )


def _without_unadmitted_incoming(
    base: Mapping[str, Any] | None,
    incoming: Mapping[str, Any],
    prior_queued: Mapping[str, Any] | None,
) -> dict[str, Any] | None:
    if base is None:
        return None
    prior_deliveries = {
        d["deliveryId"]
        for d in ([] if prior_queued is None else prior_queued.get("deliveries") or [])
    }
    incoming_deliveries = {
        d["deliveryId"]
        for d in incoming.get("deliveries") or []
        if d["deliveryId"] not in prior_deliveries
    }
    base_deliveries = base.get("deliveries")
    deliveries = (
        None
        if base_deliveries is None
        else [d for d in base_deliveries if d["deliveryId"] not in incoming_deliveries]
    )
    rest = {key: value for key, value in base.items() if key != "deliveries"}
    if deliveries is not None and len(deliveries) > 0:
        rest["deliveries"] = deliveries
    stripped = preserve_client_context(compact_input(rest), prior_queued)
    return None if is_empty_input(stripped) else stripped


def _clear_steered_by(runtime: Any) -> None:
    clear_turn_steered_by(runtime.ctx)
    current = runtime.ctx.get(SessionKey)
    if current is not None and current["auth"].get("steeredBy") is not None:
        auth = current["auth"]
        runtime.ctx.set_virtual_context(
            SessionKey,
            {
                **current,
                "auth": {"current": auth.get("current"), "initiator": auth.get("initiator")},
            },
        )


def _caller_approved_settled(runtime: Any, approved: Sequence[Mapping[str, Any]]) -> bool:
    caller = _current_requester(runtime)
    if caller is None:
        return False
    for entry in approved:
        approval, batch = entry["approval"], entry["batch"]
        if approval.get("interactionId") is None:
            continue
        responder = approval.get("responder")
        if responder is None:
            responder = batch.get("requester")
        if responder is not None and same_responder(caller, responder):
            return True
    return False


def _current_requester(runtime: Any) -> dict[str, Any] | None:
    auth = runtime.ctx.get(AuthKey)
    if auth is None:
        session = runtime.ctx.get(SessionKey)
        auth = None if session is None else session["auth"].get("current")
    if auth is None or auth.get("principalType") == "anonymous":
        return None
    return auth  # type: ignore[no-any-return]


async def ask_step_approvals(
    runtime: Any,
    store: Any,
    *,
    event: Mapping[str, Any],
    messages: Sequence[Mapping[str, Any]],
    requests: Sequence[Mapping[str, Any]],
    tasks: Sequence[Mapping[str, Any]],
    tools: Any,
    ends_turn: bool | None = None,
    excluded_tools: Sequence[str] | None = None,
    program: Mapping[str, Any] | None = None,
) -> None:
    next = ask_approvals(
        store.view(),
        ends_turn=ends_turn,
        event=event,
        excluded_tools=excluded_tools,
        messages=messages,
        program=program,
        requests=requests,
        requester=_current_requester(runtime),
        response_auth_required_request_ids=response_policy_request_ids(tools, requests),
        tasks=tasks,
    )
    history = store.session()["history"]
    await store.apply(next, [*history, *committed_messages(next)])


async def park_batch(
    runtime: Any,
    store: Any,
    *,
    event: Mapping[str, Any],
    messages: Sequence[Mapping[str, Any]],
    tools: Any,
    ends_turn: bool | None = None,
    excluded_tools: Sequence[str] | None = None,
    extend_history: Sequence[Mapping[str, Any]] | None = None,
    program: Mapping[str, Any] | None = None,
    asks: Sequence[Mapping[str, Any]] | None = None,
    clearances: Mapping[str, Any] | None = None,
    continuations: Sequence[Any] | None = None,
    promoted: Sequence[Any] | None = None,
    sign_ins: Sequence[Mapping[str, Any]] | None = None,
    workflow_calls: Sequence[Mapping[str, Any]] | None = None,
) -> Any:
    """eve's ``parkBatch(runtime, store, step, batch)`` with the step's and the batch's fields
    as keyword arguments."""
    dispatch_input: dict[str, Any] = {
        "calls": list(workflow_calls or []),
        "clearances": dict(clearances or {}),
        "tools": tools,
        "turnId": event["turnId"],
    }
    if promoted is not None:
        dispatch_input["promoted"] = promoted
    tasks = _dispatch_calls(store, dispatch_input)
    if extend_history is not None:
        store.set_session(
            change_history(store.session(), {"extend": [dict(m) for m in extend_history]})
        )
    if asks:
        await ask_step_approvals(
            runtime,
            store,
            ends_turn=True if ends_turn is True else None,
            event=event,
            excluded_tools=excluded_tools,
            messages=messages,
            program=program,
            requests=asks,
            tasks=tasks,
            tools=tools,
        )
    else:
        await store.apply(
            suspend_step(
                store.view(),
                ends_turn=True if ends_turn is True else None,
                event=event,  # type: ignore[arg-type]
                excluded_tools=excluded_tools,
                messages=messages,  # type: ignore[arg-type]
                program=program,
                tasks=tasks,
            )
        )
    if continuations:
        await store.apply(save_continuations(store.view(), continuations))
    sign_in = resolve_inline_authorization_interrupt(sign_ins=sign_ins or [])
    if sign_in is not None:
        return await stop_for_sign_in(
            runtime, store, challenges=sign_in["challenges"], calls=sign_in["calls"]
        )
    return await _park(runtime, store)


async def stop_for_sign_in(
    runtime: Any,
    store: Any,
    *,
    challenges: Sequence[Mapping[str, Any]],
    calls: Sequence[Mapping[str, Any]] | None = None,
) -> Any:
    await _apply_ending_sign_ins(
        runtime.ctx,
        store,
        require_sign_in(
            store.view(),
            calls=calls,
            challenges=challenges,
            wait_on=_step_sign_in_waiter(runtime.ctx, store.session()["sessionId"]),
            requester=_current_requester(runtime),
        ),
        store.session()["history"],
    )
    return await _park(runtime, store)


async def effective_session_usage(runtime: Any, store: Any) -> dict[str, Any]:
    base = store.view()["projection"]["view"]["usage"]["total"]
    external = runtime.config.external_usage
    extra = None if external is None else await external(store.session()["sessionId"])
    if extra is None:
        return base  # type: ignore[no-any-return]
    cost = (
        (base.get("costUsd") or 0) + (extra.get("costUsd") or 0)
        if base.get("costUsd") is not None or extra.get("costUsd") is not None
        else None
    )
    out: dict[str, Any] = {
        "cacheReadTokens": base["cacheReadTokens"] + extra["cacheReadTokens"],
        "cacheWriteTokens": base["cacheWriteTokens"] + extra["cacheWriteTokens"],
    }
    if cost is not None:
        out["costUsd"] = cost
    out["inputTokens"] = base["inputTokens"] + extra["inputTokens"]
    out["outputTokens"] = base["outputTokens"] + extra["outputTokens"]
    return out


async def enforce_budget(runtime: Any, store: Any, messages: Sequence[Mapping[str, Any]]) -> Any:
    config = runtime.config
    capabilities = config.capabilities or {}
    limit = check_session_usage_limit(
        can_ask=runtime.emit is not None and capabilities.get("requestInput") is True,
        limit=config.session_usage_limit
        if config.session_usage_limit is not None
        else DEFAULT_SESSION_USAGE_LIMIT,
        session=store.session(),
        turn_sequence=store.position()["sequence"],
        usage=await effective_session_usage(runtime, store),
        window=store.view()["projection"].get("usageWindow"),
    )
    if limit["kind"] == "within":
        return None
    if limit["kind"] == "ask":
        store.set_session(change_history(store.session(), {"extend": [dict(m) for m in messages]}))
        opened = open_limit(store.view())
        if opened is None or opened["row"]["interactionId"] != limit["ask"]["interactionId"]:
            await store.apply(request_limit(store.view(), limit["ask"]), store.session()["history"])
        return await _park(runtime, store)
    await store.apply(
        fail(
            store.view(),
            code=limit["code"],
            details=limit["details"],
            message=limit["message"],
            terminal=True,
        )
    )
    return {"outcome": {"kind": "ended", "output": ""}, "session": store.session()}


def human_input_context(store: Any) -> dict[str, Any]:
    return {"approvalMemory": approval_memory(store.view())}
