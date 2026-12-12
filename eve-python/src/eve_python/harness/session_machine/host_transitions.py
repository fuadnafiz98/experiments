"""Transitions a host drives around tasks, relayed interactions, routed answers and steps
interrupted by a restart.

Port of ``harness/session-machine/host-transitions.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence, Set
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.approval.evaluation import ApprovalDecisionRecord, remember_decisions
from eve_python.harness.approval_outcome import (
    TOOL_EXECUTION_DENIED_MESSAGE,
    resolve_approval_outcome,
)
from eve_python.harness.call_facts import call_settled_from, call_started
from eve_python.harness.clearance import approved_clearance
from eve_python.harness.facts import defined, delivery_applied, fact
from eve_python.harness.hitl.relays import Relay, WorkflowAskRoute
from eve_python.harness.hitl.sign_ins import CallsBack, sign_in_attempt_key, waiting_sign_in
from eve_python.harness.interaction_facts import (
    interaction_settled,
    response_admitted,
    response_settled,
    response_submitted,
)
from eve_python.harness.interrupted_attempt import InterruptedCall, interrupted_call_result
from eve_python.harness.session_machine.commit import Transition
from eve_python.harness.session_machine.state import Batch, TurnState
from eve_python.harness.session_machine.suspended_steps import (
    ToolResultPart,
    batch_approval_asks,
    set_work_phase,
)
from eve_python.harness.session_machine.transitions import (
    ContinuationTransitionHooks,
    commit_batches,
    consumed,
    orphaned_child_batches,
    unchanged,
    withdraw_interaction,
)
from eve_python.harness.session_machine.view import SessionView
from eve_python.harness.types import SessionEvent
from eve_python.kernel.interrupted_batch import recover_interrupted_batch
from eve_python.kernel.relay import matches_relayed_mirror, resolve_relay_subject_call_id
from eve_python.kernel.work_phase import in_work_phase, is_work_approved, reduce_work_phase
from eve_python.protocol.projection.tables import SessionView as PublicView
from eve_python.shared.missing import MISSING

_FORWARDED_SHARE = re.compile(r"^(.+)_forwarded_\d+$")


def forwarded_share_id(delivery_id: str, share: int) -> str:
    return delivery_id if share == 0 else f"{delivery_id}_forwarded_{share}"


def forwarded_from(delivery_id: str) -> str:
    match = _FORWARDED_SHARE.match(delivery_id)
    return delivery_id if match is None else match.group(1)


type TaskCancelReason = Literal[
    "deployment-handoff",
    "superseded-by-message",
    "task-cancel",
    "turn-cancelled",
    "turn-ended",
]


def cleared_by_attempt(view: SessionView) -> Transition:
    return {
        "events": [],
        "history": {"rewrite": []},
        "signIns": [],
        "turn": {"batches": [], "remembered": view["turn"]["remembered"]},
    }


class TaskCallStart(TypedDict):
    callId: str
    taskId: str
    turnId: str
    kind: Literal["agent", "tool"]
    name: str
    clearedBy: NotRequired[dict[str, Any]]


class PendingDispatch(TypedDict):
    executing: Sequence[Mapping[str, Any]]
    started: Sequence[TaskCallStart]
    refused: Sequence[Mapping[str, Any]]


def start_dispatched_calls(view: SessionView, pending: PendingDispatch) -> Transition:
    introduced_tasks = set(view["projection"]["view"]["tasks"].keys())
    calls = view["projection"]["view"]["calls"]
    return unchanged(
        view,
        [
            *(
                call_started(entry["callId"], cleared_by=entry.get("clearedBy", MISSING))
                for entry in pending["executing"]
            ),
            *(
                event
                for task in pending["started"]
                for event in start_task(view, task, introduced_tasks)["events"]
            ),
            *(
                call_settled_from(
                    refused["result"],
                    cause={"policy": refused["policy"]},
                    rejected=(calls.get(refused["result"]["callId"]) or {}).get("status")
                    != "running",
                )
                for refused in pending["refused"]
            ),
        ],
    )


def start_task(
    view: SessionView,
    task: Mapping[str, Any],
    introduced_tasks: set[str] | None = None,
) -> Transition:
    events: list[SessionEvent] = []
    tables = view["projection"]["view"]
    introduced = (
        task["taskId"] in introduced_tasks
        if introduced_tasks is not None
        else tables["tasks"].get(task["taskId"]) is not None
    )
    if not introduced:
        if introduced_tasks is not None:
            introduced_tasks.add(task["taskId"])
        events.append(
            {
                "type": "task.started",
                "data": {
                    "taskId": task["taskId"],
                    "kind": task["kind"],
                    "name": task["name"],
                    "startedBy": {"callId": task["callId"]},
                },
            }
        )
    if (tables["calls"].get(task["callId"]) or {}).get("status") != "running":
        events.append(
            {
                "type": "call.started",
                "data": defined(
                    {
                        "callId": task["callId"],
                        "taskId": task["taskId"],
                        "clearedBy": task.get("clearedBy", MISSING),
                    }
                ),
            }
        )
    return unchanged(view, events)


type TaskCallOutcome = Mapping[str, Any]
"""``{"status": "completed", "output"?}``, ``{"status": "failed", "error"}`` or
``{"status": "cancelled", "reason"?}``."""


def _task_error(outcome: TaskCallOutcome) -> Any:
    if outcome["status"] == "failed":
        return {"code": "TASK_FAILED", "message": outcome["error"]}
    return MISSING


def settle_task(
    view: SessionView,
    *,
    calls: Sequence[Mapping[str, Any]],
    outcome: TaskCallOutcome,
) -> Transition:
    output = outcome.get("output", MISSING) if outcome["status"] == "completed" else MISSING
    rows = view["projection"]["view"]["calls"]
    open = [
        entry for entry in calls if (rows.get(entry["callId"]) or {}).get("status") != "settled"
    ]
    first = calls[0]["callId"] if len(calls) > 0 else None
    settled = [
        fact(
            "call.settled",
            {
                "callId": entry["callId"],
                "error": _task_error(outcome),
                "outcome": "interrupted" if outcome["status"] == "cancelled" else outcome["status"],
                "output": output if entry["callId"] == first else MISSING,
                "outputOf": {"callId": first}
                if entry["callId"] != first and output is not MISSING and first is not None
                else MISSING,
                "reason": (
                    outcome["reason"] if outcome.get("reason") is not None else "task-cancelled"
                )
                if outcome["status"] == "cancelled"
                else MISSING,
            },
        )
        for entry in open
    ]
    return unchanged(view, settled)


def end_task(view: SessionView, *, task_id: str, outcome: TaskCallOutcome) -> Transition:
    tables = view["projection"]["view"]
    row = tables["tasks"].get(task_id)
    if row is None or row.get("status") == "ended":
        return unchanged(view, [])
    return unchanged(
        view,
        [
            fact(
                "task.ended",
                {
                    "error": _task_error(outcome),
                    "outcome": outcome["status"],
                    "reason": (
                        outcome["reason"] if outcome.get("reason") is not None else "task-ended"
                    )
                    if outcome["status"] == "cancelled"
                    else MISSING,
                    "taskId": task_id,
                },
            )
        ],
    )


def relay(
    view: SessionView,
    *,
    payload: Mapping[str, Any],
    calls_back: CallsBack | None = None,
    relays: Mapping[str, Relay] | None = None,
    run_id: str | None = None,
    workflow_ask: WorkflowAskRoute | None = None,
) -> Transition:
    """``payload`` is a ``SubagentInteractionHookPayload`` (``callId``, ``childSessionId``,
    ``events``, ``route``?)."""
    tables = view["projection"]["view"]
    route: Any = None
    if payload.get("route") is not None:
        route = {**payload["route"]}
        if workflow_ask is not None:
            route["workflowAsk"] = workflow_ask
        if run_id is not None:
            route["runId"] = run_id
    events: list[SessionEvent] = []
    upsert: dict[str, Relay] = {}
    subject_call_id = resolve_relay_subject_call_id(
        tables, {"callId": payload["callId"], "childSessionId": payload["childSessionId"]}
    )
    for event in payload["events"]:
        interaction_id = event["data"]["interactionId"]
        mirror = tables["interactions"].get(interaction_id)
        known = None if relays is None else relays.get(interaction_id)
        answers_route = known if known is not None else route
        type = event["type"]
        if type == "interaction.opened" and subject_call_id is None:
            continue
        if type != "interaction.opened" and relayed_mirror(tables, payload, interaction_id) is None:
            continue
        if type == "interaction.opened":
            if mirror is not None or subject_call_id is None:
                continue
            origin = event["data"].get("origin")
            events.append(
                {
                    "data": waiting_sign_in(
                        tables,
                        {
                            **event["data"],
                            "origin": origin
                            if origin is not None
                            else {
                                "interactionId": interaction_id,
                                "sessionId": payload["childSessionId"],
                            },
                            "subject": {"callId": subject_call_id},
                        },
                        calls_back,
                    ),
                    "type": "interaction.opened",
                }
            )
            if route is not None and event["data"]["request"]["kind"] != "sign-in":
                upsert[interaction_id] = route
        elif type == "interaction.settled":
            if mirror is None or mirror.get("status") != "open":
                continue
            events.extend(_mirror_settled(tables, event["data"], answers_route))
        elif type == "response.admitted":
            answer = (
                None
                if mirror is None
                else _forwarded_answer(
                    tables, interaction_id, event["data"].get("deliveryId"), answers_route
                )
            )
            if (
                answer is not None
                and (tables["responses"].get(answer) or {}).get("status") == "submitted"
            ):
                events.append(response_admitted(answer))
        elif type == "response.settled":
            answer = (
                None
                if mirror is None
                else _forwarded_answer(
                    tables, interaction_id, event["data"].get("deliveryId"), answers_route
                )
            )
            if answer is not None and event["data"]["outcome"] != "applied":
                events.append(
                    response_settled(answer, event["data"]["outcome"], event["data"].get("reason"))
                )
    if len(upsert) > 0:
        return {**unchanged(view, events), "relays": upsert}  # type: ignore[typeddict-item]
    return unchanged(view, events)


def relayed_mirror(
    tables: PublicView, payload: Mapping[str, Any], interaction_id: str
) -> dict[str, Any] | None:
    mirror = tables["interactions"].get(interaction_id)
    if mirror is None:
        return None
    return (
        mirror
        if matches_relayed_mirror(
            tables,
            mirror,
            {"callId": payload["callId"], "childSessionId": payload["childSessionId"]},
        )
        else None
    )


def _mirror_settled(
    tables: PublicView, settled: Mapping[str, Any], route: Mapping[str, Any] | None
) -> list[SessionEvent]:
    decided = settled["outcome"] in ("accepted", "declined", "invalid")
    given_cause = settled.get("cause")
    named = (
        given_cause["deliveryId"]
        if given_cause is not None and "deliveryId" in given_cause
        else None
    )
    decider = _forwarded_answer(tables, settled["interactionId"], named, route) if decided else None
    events: list[SessionEvent] = (
        [] if decider is None else [response_settled(decider, "applied", settled.get("reason"))]
    )
    cause = (
        {"responseId": decider}
        if decider is not None
        else given_cause
        if given_cause is not None and ("policy" in given_cause or "hook" in given_cause)
        else MISSING
    )
    events.append(fact("interaction.settled", {**settled, "cause": cause}))
    return events


def _forwarded_answer(
    tables: PublicView,
    interaction_id: str,
    delivery_id: str | None,
    route: Mapping[str, Any] | None,
) -> str | None:
    open = [
        row
        for row in tables["responses"].values()
        if row["interactionId"] == interaction_id and row.get("status") != "settled"
    ]
    if delivery_id is None:
        return open[0]["responseId"] if len(open) == 1 else None
    if route is not None and route.get("remote") is not None:
        receipts = route.get("receipts") or {}
        ours = receipts[delivery_id] if delivery_id in receipts else None
        found = next((row for row in open if row.get("deliveryId") == ours), None)
        return None if found is None else str(found["responseId"])
    source = forwarded_from(delivery_id)
    found = next((row for row in open if row.get("deliveryId") == delivery_id), None)
    if found is None:
        found = next((row for row in open if row.get("deliveryId") == source), None)
    return None if found is None else str(found["responseId"])


def route_answer(
    view: SessionView,
    *,
    deliveries: Sequence[Mapping[str, Any]],
    forwarded: Sequence[Mapping[str, Any]],
    decided: Sequence[Mapping[str, Any]],
    relays: Mapping[str, Relay] | None = None,
    withdrawn: Sequence[str] | None = None,
) -> Transition:
    """``deliveries`` entries: ``deliveryId``, ``principal``?, ``source``?, ``consumed``?
    (``turnId``, ``parts``), ``continues``?, ``refused``? (``reason``). ``decided`` entries:
    ``answer``, ``outcome``."""
    tables = view["projection"]["view"]
    events: list[SessionEvent] = []
    admitted: set[str] = set()
    for delivery in deliveries:
        delivery_id = delivery["deliveryId"]
        if tables["deliveries"].get(delivery_id) is not None or delivery_id in admitted:
            continue
        admitted.add(delivery_id)
        events.append(
            fact(
                "delivery.admitted",
                {
                    "deliveryId": delivery_id,
                    "principal": delivery.get("principal", MISSING),
                    "source": delivery.get("source", MISSING),
                },
            )
        )
        if delivery.get("consumed") is not None:
            events.append(
                consumed(
                    {"deliveryId": delivery_id, "parts": delivery["consumed"]["parts"]},
                    delivery["consumed"]["turnId"],
                )
            )

    def known(delivery_id: str) -> bool:
        return delivery_id in admitted or tables["deliveries"].get(delivery_id) is not None

    submitted: dict[str, Mapping[str, Any]] = {}
    for binding in forwarded:
        if tables["responses"].get(binding["responseId"]) is not None:
            continue
        if (tables["interactions"].get(binding["interactionId"]) or {}).get("status") != "open":
            continue
        if not known(binding["deliveryId"]):
            continue
        submitted[binding["responseId"]] = binding
        events.append(response_submitted(binding))
    settled: set[str] = set()
    for entry in decided:
        answer = entry["answer"]
        row = tables["interactions"].get(answer["interactionId"])
        if row is None or row.get("status") != "open" or row["interactionId"] in settled:
            continue
        settled.add(row["interactionId"])
        answers = [
            *(
                response["responseId"]
                for response in tables["responses"].values()
                if response["interactionId"] == row["interactionId"]
                and response.get("status") != "settled"
            ),
            *(
                binding["responseId"]
                for binding in submitted.values()
                if binding["interactionId"] == row["interactionId"]
            ),
        ]
        decider = answers[-1] if len(answers) > 0 else None
        if decider is not None:
            events.append(response_settled(decider, "applied"))
        events.append(
            interaction_settled(
                row["interactionId"],
                entry["outcome"],
                cause=MISSING if decider is None else {"responseId": decider},
                response=answer,
            )
        )
    for interaction_id in withdrawn or []:
        if (tables["interactions"].get(interaction_id) or {}).get(
            "status"
        ) != "open" or interaction_id in settled:
            continue
        settled.add(interaction_id)
        events.append(withdraw_interaction(interaction_id, "asker-ended"))
    for delivery in deliveries:
        if (
            delivery.get("consumed") is not None
            or delivery.get("continues") is True
            or delivery["deliveryId"] not in admitted
        ):
            continue
        refused = delivery.get("refused")
        events.append(
            delivery_applied(delivery["deliveryId"])
            if refused is None
            else fact(
                "delivery.settled",
                {
                    "deliveryId": delivery["deliveryId"],
                    "outcome": "refused",
                    "reason": refused["reason"],
                },
            )
        )
    if relays is None:
        return unchanged(view, events)
    return {**unchanged(view, events), "relays": relays}  # type: ignore[typeddict-item]


def match_sign_ins(view: SessionView, *, attempt_ids: Sequence[str]) -> Transition:
    matched = set(attempt_ids)
    kept: Any = [
        challenge for challenge in view["signIns"] if sign_in_attempt_key(challenge) not in matched
    ]
    return {
        **unchanged(view, []),
        "signIns": kept,
    }


def stop_interrupted_steps(
    view: SessionView,
    *,
    calls: Mapping[str, InterruptedCall],
    settled_interactions: Set[str],
    continuations: Sequence[ContinuationTransitionHooks] | None = None,
) -> Transition:
    """The transition carries ``stopped``: the stopped batches and their orphaned children."""
    tables = view["projection"]["view"]
    stopped: list[Batch] = []
    kept: list[Batch] = []
    decisions: list[ApprovalDecisionRecord] = []

    for batch in view["turn"]["batches"]:
        asks = batch_approval_asks(batch)
        asks_by_call_id = {request["call"]["callId"]: request for request in asks}
        for request in asks:
            if request["interactionId"] not in settled_interactions:
                continue
            interaction = tables["interactions"].get(request["interactionId"])
            if interaction is None or interaction.get("outcome") not in ("accepted", "declined"):
                continue
            cause = interaction.get("cause")
            response_id = (
                cause["responseId"] if cause is not None and "responseId" in cause else None
            )
            at = (
                0
                if response_id is None
                else ((tables["responses"].get(response_id) or {}).get("introducedAt") or 0)
            )
            decisions.append({"at": at, "outcome": interaction["outcome"], "request": request})

        def inspect_call(
            call_id: str, asks_by_call_id: Mapping[str, Any] = asks_by_call_id
        ) -> dict[str, Any]:
            attempt = calls.get(call_id)
            ask = asks_by_call_id.get(call_id)
            interaction = None if ask is None else tables["interactions"].get(ask["interactionId"])
            facts: dict[str, Any] = {
                "hasAttemptOutcome": attempt is not None and attempt.get("outcome") is not None,
                "interactionAccepted": interaction is not None
                and interaction.get("status") == "settled"
                and interaction.get("outcome") == "accepted",
                "interactionSettled": ask is not None
                and ask["interactionId"] in settled_interactions,
                "started": attempt is not None and attempt.get("started") is True,
            }
            status = (tables["calls"].get(call_id) or {}).get("status")
            if status is not None:
                facts["projectionCallStatus"] = status
            return facts

        recovery = recover_interrupted_batch(batch["work"], inspect_call)
        if recovery["reason"] == "started_call":
            stopped.append(batch)
            continue
        if recovery["reason"] == "unchanged":
            kept.append(batch)
            continue
        next = batch
        for update in recovery["updates"]:
            action = update["action"]
            call_id = update["callId"]
            if action == "mark_ready":
                ask = asks_by_call_id[call_id]
                interaction = tables["interactions"].get(ask["interactionId"])
                cause = None if interaction is None else interaction.get("cause")
                responder = (
                    (view["responders"].get(cause["responseId"]) or {}).get("responder")
                    if cause is not None and "responseId" in cause
                    else None
                )
                clearing = {"interactionId": ask["interactionId"], "responder": responder}
                next = set_work_phase(
                    next,
                    call_id,
                    lambda work, clearing=clearing: reduce_work_phase(  # type: ignore[misc]
                        work["phase"], {"clearing": clearing, "type": "approve"}
                    ),
                )
            elif action == "settle_approval":
                ask = asks_by_call_id[call_id]
                part = _settled_request_result(tables, calls.get(call_id), ask)
                next = set_work_phase(
                    next,
                    call_id,
                    lambda work, part=part: reduce_work_phase(  # type: ignore[misc]
                        work["phase"], {"result": part["output"], "type": "settle"}
                    ),
                )
            else:
                work = next["work"][call_id]
                interaction_id = (
                    work["phase"].get("interactionId") if is_work_approved(work) else None
                )
                approved_ask: dict[str, Any] = {
                    "call": {
                        "callId": call_id,
                        "input": work["call"]["input"],
                        "toolName": work["call"]["toolName"],
                    }
                }
                if interaction_id is not None:
                    approved_ask["interactionId"] = interaction_id
                part = _settled_request_result(tables, calls.get(call_id), approved_ask)
                next = set_work_phase(
                    next,
                    call_id,
                    lambda current, part=part: reduce_work_phase(  # type: ignore[misc]
                        current["phase"], {"result": part["output"], "type": "settle"}
                    ),
                )
        if recovery["disposition"] == "keep":
            kept.append(next)
        else:
            stopped.append(next)

    remembered = remember_decisions(view["turn"]["remembered"], decisions)

    def approved(call_id: str) -> bool:
        return approved_clearance(tables, call_id) is not None

    orphaned = orphaned_child_batches(
        kept, [batch for batch in stopped if batch.get("owner") is None]
    )
    remaining: Any = {**view["turn"], "batches": kept, "remembered": remembered}
    committed = commit_batches(
        remaining,
        stopped,
        lambda call_id: interrupted_call_result(calls.get(call_id), approved=approved(call_id)),
        lambda call_id: {"approved": approved(call_id), "call": calls.get(call_id)},
        continuations,
    )
    recovered = _recover_continuations(committed["turn"], calls, continuations)
    return {  # type: ignore[typeddict-unknown-key]
        "events": [],
        "history": committed["history"],
        "stopped": [*stopped, *orphaned],
        "turn": recovered,
    }


def _settled_request_result(
    tables: PublicView,
    attempt: InterruptedCall | None,
    request: Mapping[str, Any],
) -> ToolResultPart:
    call = request["call"]
    interaction_id = request.get("interactionId")
    interaction = None if interaction_id is None else tables["interactions"].get(interaction_id)
    interaction_outcome = None if interaction is None else interaction.get("outcome")
    attempt_outcome = None if attempt is None else attempt.get("outcome")
    attempt_error = None if attempt is None else attempt.get("error")
    output: dict[str, Any]
    if interaction is not None and (
        interaction_outcome in ("declined", "invalid")
        or (interaction_outcome == "withdrawn" and attempt_outcome != "failed")
    ):
        output = {
            "reason": resolve_approval_outcome(interaction.get("response"))["reason"],
            "type": "execution-denied",
        }
    elif attempt_outcome == "rejected":
        output = {
            "reason": attempt_error if attempt_error is not None else TOOL_EXECUTION_DENIED_MESSAGE,
            "type": "execution-denied",
        }
    else:
        output = {
            "type": "error-text",
            "value": attempt_error
            if attempt_error is not None
            else interrupted_call_result(attempt),
        }
    return {
        "output": output,
        "toolCallId": call["callId"],
        "toolName": call["toolName"],
        "type": "tool-result",
    }


def _recover_continuations(
    turn: TurnState,
    calls: Mapping[str, InterruptedCall],
    hooks: Sequence[ContinuationTransitionHooks] | None,
) -> TurnState:
    if hooks is None:
        return turn
    by_kind = {hook.kind: hook for hook in hooks}
    changed = False
    batches: list[Batch] = []
    for batch in turn["batches"]:
        next = batch
        for call_id, work in batch["work"].items():
            if not in_work_phase(work, "running_driver"):
                continue
            driver = work["phase"]["driver"]
            hook = by_kind.get(driver["kind"])
            recover: Callable[..., Any] | None = None if hook is None else hook.recover_interrupted
            if recover is None:
                continue
            entry = {"callId": call_id, **driver}
            updated = recover(entry, calls)
            if updated is not entry:
                next_driver = {key: value for key, value in updated.items() if key != "callId"}
                next = set_work_phase(
                    next,
                    call_id,
                    lambda work, next_driver=next_driver: reduce_work_phase(  # type: ignore[misc]
                        work["phase"], {"driver": next_driver, "type": "start_driver"}
                    ),
                )
                changed = True
        batches.append(next)
    return {**turn, "batches": batches} if changed else turn
