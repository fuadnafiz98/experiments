"""The session machine's transitions: receiving input, settling calls, finishing, failing,
cancelling and clearing a turn, and the human-in-the-loop steps around parked work.

Port of ``harness/session-machine/transitions.ts`` (upstream-eve/packages/eve/src). Each
transition returns a ``Transition`` dict (see ``commit.py``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence, Set
from typing import Any, Literal, NotRequired, Protocol, TypedDict

from eve_python.harness.authorization import AuthorizationChallenge
from eve_python.harness.call_facts import call_settled_from
from eve_python.harness.facts import (
    context_started,
    control_admitted,
    delegated_usage_fact,
    delivery_applied,
    error_info_of,
    fact,
    run_settled_facts,
    session_ended_facts,
    turn_settled,
)
from eve_python.harness.hitl.sign_ins import SIGN_IN_DECLINED, sign_in_attempt_key
from eve_python.harness.interaction_facts import (
    interaction_opened_from,
    interaction_settled,
    response_settled,
    response_submitted,
    sign_in_interaction_id,
)
from eve_python.harness.interrupted_attempt import (
    InterruptedCall,
    interrupted_attempt_note,
    interrupted_call_result,
)
from eve_python.harness.session_machine.cascade import close_under
from eve_python.harness.session_machine.commit import Transition, commit_of
from eve_python.harness.session_machine.history import HistoryChange
from eve_python.harness.session_machine.state import (
    ApprovedCall,
    Batch,
    StepCoordinates,
    TurnState,
    Work,
)
from eve_python.harness.session_machine.suspended_steps import (
    ToolResultPart,
    add_batch,
    batch_approval_asks,
    create_batch,
    is_batch_complete,
    render_batch_transcript,
    set_work_phase,
    update_batch_work,
    work_sign_ins,
)
from eve_python.harness.session_machine.view import SessionView, active_turn_id, turn_position
from eve_python.harness.types import Commit, ControlDelivery, ModelMessage, SessionEvent
from eve_python.kernel.work_phase import (
    in_work_phase,
    is_work_approved,
    reduce_work_phase,
    should_stop_batch_on_cancel,
    should_stop_batch_on_failure,
)
from eve_python.protocol.projection import (
    SessionProjection,
    active_turn_id_of,
    next_change_id,
    open_run_of,
)
from eve_python.protocol.projection.selectors import active_turn, interaction_owner
from eve_python.protocol.projection.tables import SessionView as PublicView
from eve_python.protocol.projection.tree import Ref, is_open
from eve_python.shared.client_context import omit_client_context
from eve_python.shared.missing import MISSING


class StoppedBatchCall(TypedDict, total=False):
    approved: bool
    call: InterruptedCall | None
    message: str


class ContinuationTransitionHooks(Protocol):
    """Hooks a continuation driver gives the transitions. ``resume_batch`` and
    ``recover_interrupted`` may be ``None``; each returns its continuation itself when nothing
    changed."""

    @property
    def kind(self) -> str: ...

    @property
    def resume_batch(
        self,
    ) -> (
        Callable[[dict[str, Any], Batch, Callable[[str], StoppedBatchCall] | None], dict[str, Any]]
        | None
    ): ...

    @property
    def recover_interrupted(
        self,
    ) -> Callable[[dict[str, Any], Mapping[str, InterruptedCall]], dict[str, Any]] | None: ...


def unchanged(view: SessionView, events: Sequence[SessionEvent]) -> Transition:
    return {"events": list(events), "turn": view["turn"]}


class ConsumedDelivery(TypedDict):
    deliveryId: str
    parts: list[dict[str, Any]]
    history: NotRequired[list[dict[str, Any]]]


def _followed_turn(projection: SessionProjection) -> str | None:
    view: Any = projection["view"]
    selection = view.get("selection", MISSING)
    if selection is None:
        return None
    turn_id = None if selection is MISSING else selection.get("turnId")
    if turn_id is not None:
        return str(turn_id)
    latest: str | None = view["session"].get("latestTurnId")
    return latest


def _waiting_deliveries(
    projection: SessionProjection, deliveries: Sequence[ConsumedDelivery]
) -> list[ConsumedDelivery]:
    rows = projection["view"]["deliveries"]
    return [
        delivery
        for delivery in deliveries
        if (rows.get(delivery["deliveryId"]) or {}).get("status") == "admitted"
    ]


def consumed(delivery: Mapping[str, Any], turn_id: str) -> SessionEvent:
    history = delivery.get("history")
    return fact(
        "delivery.consumed",
        {
            "deliveryId": delivery["deliveryId"],
            "history": history if history is not None and len(history) > 0 else MISSING,
            "parts": delivery["parts"],
            "turnId": turn_id,
        },
    )


def receive(
    view: SessionView,
    *,
    deliveries: Sequence[ConsumedDelivery] | None = None,
    cause: Mapping[str, Any] | None = None,
    parent: Any = MISSING,
    predecessor: Any = MISSING,
    runtime: Any = MISSING,
    trace: Any = MISSING,
) -> Transition:
    projection = view["projection"]
    position = turn_position(projection)
    turn_id = active_turn_id(position)
    waiting = _waiting_deliveries(projection, deliveries or [])
    first = waiting[0] if waiting else None
    started_cause = (
        (cause if cause is not None else {"policy": "system"})
        if first is None
        else {"deliveryId": first["deliveryId"]}
    )
    events: list[SessionEvent] = []
    if not position["sessionStarted"]:
        events.append(
            fact(
                "session.started",
                {"parent": parent, "predecessor": predecessor, "runtime": runtime, "trace": trace},
            )
        )
    if position["turnId"] == "":
        events.append(
            fact(
                "turn.started",
                {
                    "cause": started_cause,
                    "follows": _followed_turn(projection),
                    "trace": trace,
                    "turnId": turn_id,
                },
            )
        )
    events.extend(consumed(delivery, turn_id) for delivery in waiting)
    return unchanged(view, events)


def join(view: SessionView, *, deliveries: Sequence[ConsumedDelivery]) -> Transition:
    projection = view["projection"]
    open = _waiting_deliveries(projection, deliveries)
    turn_id = active_turn_id_of(projection)
    return unchanged(
        view,
        [delivery_applied(delivery["deliveryId"]) for delivery in open]
        if turn_id is None
        else [consumed(delivery, turn_id) for delivery in open],
    )


def clear_queued_client_context(view: SessionView) -> Transition:
    return {"events": [], "turn": _without_queued_client_context(view["turn"])}


def _without_queued_client_context(turn: TurnState) -> TurnState:
    queued = turn.get("queued")
    if queued is None:
        return turn
    rest = omit_client_context(queued)
    if rest is queued:
        return turn
    without_queued: Any = {key: value for key, value in turn.items() if key != "queued"}
    if (
        rest.get("message") is not None
        or rest.get("outputSchema") is not None
        or len(rest.get("answers") or []) > 0
        or len(rest.get("context") or []) > 0
        or len(rest.get("history") or []) > 0
        or len(rest.get("deliveries") or []) > 0
        or len(rest.get("runtimeActionResults") or []) > 0
    ):
        with_queued: Any = {**without_queued, "queued": rest}
        return with_queued  # type: ignore[no-any-return]
    return without_queued  # type: ignore[no-any-return]


def _with_batches(view: SessionView, batches: list[Batch]) -> Any:
    return {**view["turn"], "batches": batches}


def _without(turn: Mapping[str, Any], *keys: str) -> Any:
    return {key: value for key, value in turn.items() if key not in keys}


def complete(view: SessionView) -> Transition:
    turn = _without(_without_queued_client_context(view["turn"]), "next")
    return {
        "events": turn_settled(view["projection"], {"outcome": "completed"}),
        "turn": turn,
    }


def set_next_state(view: SessionView, next: Mapping[str, Any]) -> Transition:
    return {"events": [], "turn": {**view["turn"], "next": next}}  # type: ignore[typeddict-item]


def fail(
    view: SessionView,
    *,
    code: str,
    message: str,
    details: Mapping[str, Any] | None = None,
    terminal: bool | None = None,
    usage: Mapping[str, Any] | None = None,
) -> Transition:
    stopped = [batch for batch in view["turn"]["batches"] if should_stop_batch_on_failure(batch)]
    failure: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        failure["details"] = details
    error = error_info_of(failure)
    projection = view["projection"]
    turn_id = active_turn_id_of(projection)
    run_id = None if turn_id is None else open_run_of(projection, turn_id)
    events = [
        *(
            []
            if run_id is None
            else run_settled_facts(
                {
                    "runId": run_id,
                    "outcome": "failed",
                    "error": error,
                    "usage": MISSING if usage is None else usage,
                }
            )
        ),
        *(
            turn_settled(projection, {"error": error, "outcome": "failed"})
            if terminal is not True
            else session_ended_facts(
                projection,
                cause=MISSING if turn_id is None else {"turnId": turn_id},
                error=error,
                outcome="failed",
            )
        ),
    ]
    turn = _without(_without_queued_client_context(view["turn"]), "next")
    return {
        **commit_batches(turn, stopped, lambda _call_id: CANCELLED_CALL_RESULT),  # type: ignore[typeddict-item]
        "events": events,
    }


class CallReceipt(TypedDict):
    part: ToolResultPart
    result: NotRequired[dict[str, Any]]
    usage: NotRequired[dict[str, Any]]


def _receipt_of(part: ToolResultPart) -> dict[str, Any]:
    output = part["output"]
    receipt: dict[str, Any] = {"callId": part["toolCallId"]}
    if output["type"].startswith("error") or output["type"] == "execution-denied":
        receipt["isError"] = True
    receipt["kind"] = "tool-result"
    receipt["output"] = (
        output["value"]
        if "value" in output
        else (output["reason"] if output.get("reason") is not None else None)
    )
    receipt["toolName"] = part["toolName"]
    return receipt


def settle(
    view: SessionView,
    *,
    results: Sequence[CallReceipt],
    continuations: Sequence[ContinuationTransitionHooks] | None = None,
) -> Transition:
    events: list[SessionEvent] = []
    batches = list(view["turn"]["batches"])
    calls = view["projection"]["view"]["calls"]
    for receipt in results:
        part = receipt["part"]
        result = receipt["result"] if receipt.get("result") is not None else _receipt_of(part)
        usage = receipt.get("usage")
        index = next(
            (i for i, batch in enumerate(batches) if part["toolCallId"] in batch["work"]), -1
        )
        if index < 0:
            continue
        batch = batches[index]
        settling = {"result": part["output"], "skillLoad": part.get("skillLoad", MISSING)}
        batches[index] = set_work_phase(
            batch,
            part["toolCallId"],
            lambda work, settling=settling: reduce_work_phase(  # type: ignore[misc]
                work["phase"], {**settling, "type": "settle"}
            ),
        )
        recorded = calls.get(result["callId"])
        if (
            recorded is not None
            and recorded.get("taskId") is None
            and recorded.get("status") != "settled"
        ):
            events.append(call_settled_from(result))
            if usage is not None:
                events.append(delegated_usage_fact(result["callId"], usage))
    completed = [batch for batch in batches if is_batch_complete(batch)]
    return {
        **commit_batches(  # type: ignore[typeddict-item]
            _with_batches(view, batches),
            completed,
            None,
            None,
            continuations,
        ),
        "events": events,
    }


def interrupt_started_calls(
    view: SessionView,
    continuations: Sequence[ContinuationTransitionHooks] | None = None,
) -> Transition | None:
    tables = view["projection"]["view"]
    work: dict[str, Work] = {
        call_id: entry
        for batch in view["turn"]["batches"]
        for call_id, entry in batch["work"].items()
    }

    def provider_cleared(row: Mapping[str, Any]) -> bool:
        cleared_by = row.get("clearedBy")
        return (
            cleared_by is not None and "policy" in cleared_by and cleared_by["policy"] == "provider"
        )

    calls = [
        row
        for row in tables["calls"].values()
        if row.get("status") == "running"
        and row.get("taskId") is None
        and "callId" not in row["owner"]
        and not provider_cleared(row)
        and not in_work_phase(
            work.get(row["callId"]), "awaiting_sign_in", "running_driver", "running_task"
        )
    ]
    if len(calls) == 0:
        return None

    def attempt_of(row: Mapping[str, Any]) -> InterruptedCall:
        attempt: dict[str, Any] = {"name": row["capability"]["name"], "started": True}
        if "input" in row:
            attempt = {"input": row["input"], **attempt}
        return attempt  # type: ignore[return-value]

    results: list[CallReceipt] = [
        {
            "part": {
                "output": {"type": "error-text", "value": interrupted_call_result(attempt_of(row))},
                "toolCallId": row["callId"],
                "toolName": row["capability"]["name"],
                "type": "tool-result",
            }
        }
        for row in calls
        if row["callId"] in work
    ]
    settled = (
        unchanged(view, [])
        if len(results) == 0
        else settle(view, results=results, continuations=continuations)
    )
    note = interrupted_attempt_note(
        {row["callId"]: attempt_of(row) for row in calls if row["callId"] not in work}
    )
    history = settled.get("history")
    appended = [
        *(history["append"] if history is not None and "append" in history else []),
        *([] if note is None else [note]),
    ]
    runs: dict[str, None] = {}
    for row in calls:
        owner = row["owner"]
        if (
            "runId" in owner
            and (tables["runs"].get(owner["runId"]) or {}).get("status") != "settled"
        ):
            runs[owner["runId"]] = None
    out: dict[str, Any] = {
        **settled,
        "events": [
            *(
                fact(
                    "call.settled",
                    {
                        "callId": row["callId"],
                        "outcome": "interrupted",
                        "reason": "step-interrupted",
                    },
                )
                for row in calls
            ),
            *(
                event
                for run_id in runs
                for event in run_settled_facts({"outcome": "interrupted", "runId": run_id})
            ),
        ],
    }
    if len(appended) > 0:
        out["history"] = {"append": appended}
    return out  # type: ignore[return-value]


def discard_attempt(
    view: SessionView,
    *,
    run_id: str,
    ending: Literal["retried", "steered"],
    usage: Mapping[str, Any] | None = None,
) -> Transition:
    tables = view["projection"]["view"]
    ref = Ref("run", run_id)
    work = close_under(tables, ref, "steered") if ending == "steered" else []
    if not is_open(tables, ref):
        return unchanged(view, work)
    spent = MISSING if usage is None else usage
    run = (
        {"outcome": "abandoned", "runId": run_id, "usage": spent}
        if ending == "retried"
        else {"finishReason": "other", "outcome": "completed", "runId": run_id, "usage": spent}
    )
    return unchanged(view, [*work, *run_settled_facts(run)])


def save_continuations(view: SessionView, continuations: Sequence[Mapping[str, Any]]) -> Transition:
    by_call_id = {
        entry["callId"]: {key: value for key, value in entry.items() if key != "callId"}
        for entry in continuations
    }
    batches = []
    for batch in view["turn"]["batches"]:
        next = batch
        for call_id, driver in by_call_id.items():
            if call_id not in next["work"]:
                continue
            next = set_work_phase(
                next,
                call_id,
                lambda work, driver=driver: reduce_work_phase(  # type: ignore[misc]
                    work["phase"], {"driver": driver, "type": "start_driver"}
                ),
            )
        batches.append(next)
    return {"events": [], "turn": _with_batches(view, batches)}


def end_continuation(view: SessionView, call_id: str) -> Transition:
    batches = [
        set_work_phase(
            batch,
            call_id,
            lambda work: reduce_work_phase(work["phase"], {"type": "end_driver"}),
        )
        if call_id in batch["work"]
        else batch
        for batch in view["turn"]["batches"]
        if batch.get("owner") != call_id
    ]
    return {"events": [], "turn": _with_batches(view, batches)}


def suspend_step(
    view: SessionView,
    *,
    event: StepCoordinates,
    messages: Sequence[ModelMessage],
    tasks: Sequence[Mapping[str, Any]],
    ends_turn: bool | None = None,
    excluded_tools: Sequence[str] | None = None,
    program: Mapping[str, Any] | None = None,
) -> Transition:
    return {
        "events": [],
        "turn": add_batch(
            view["turn"],
            create_batch(
                ends_turn=ends_turn,
                event=event,
                excluded_tools=excluded_tools,
                messages=messages,
                owner=None if program is None else program["callId"],
                tasks=tasks,
            ),
        ),
    }


def runnable_calls(view: SessionView, batch: Batch) -> list[ApprovedCall]:
    waiting = {sign_in_attempt_key(challenge) for challenge in view["signIns"]}
    calls: list[ApprovedCall] = []
    for call_id, work in batch["work"].items():
        if not is_work_approved(work):
            continue
        sign_ins = work_sign_ins(work)
        if any(sign_in_attempt_key(challenge) in waiting for challenge in sign_ins):
            continue
        interaction_id = work["phase"].get("interactionId")
        responder = work["phase"].get("responder")
        call: dict[str, Any] = {
            "callId": call_id,
            "input": work["call"]["input"],
            "toolName": work["call"]["toolName"],
        }
        if work["call"].get("version") is not None:
            call["version"] = work["call"]["version"]
        approved: dict[str, Any] = {"call": call}
        if interaction_id is not None:
            approved["interactionId"] = interaction_id
        if responder is not None:
            approved["responder"] = responder
        if len(sign_ins) > 0:
            approved["signIns"] = sign_ins
        calls.append(approved)  # type: ignore[arg-type]
    return calls


def finish_run(
    view: SessionView,
    *,
    reason: str | None = None,
    task_id: str | None = None,
    request_ids: Iterable[str] | None = None,
) -> Transition:
    ids = set(request_ids or [])
    tables = view["projection"]["view"]
    withdrawn = [
        row
        for row in tables["interactions"].values()
        if row.get("status") == "open"
        and (
            row["interactionId"] in ids
            or (task_id is not None and interaction_owner(tables, row).get("taskId") == task_id)
        )
    ]
    return unchanged(
        view,
        [
            withdraw_interaction(
                row["interactionId"], reason if reason is not None else "asker-ended"
            )
            for row in withdrawn
        ],
    )


def withdraw_interaction(
    interaction_id: str,
    reason: str,
    outcome: Literal["withdrawn", "interrupted"] = "withdrawn",
) -> SessionEvent:
    return interaction_settled(interaction_id, outcome, reason=reason)


def ask_interactions(view: SessionView, asks: Sequence[Mapping[str, Any]]) -> Transition:
    return unchanged(view, [interaction_opened_from(ask) for ask in asks])


def accept_answers(view: SessionView, answers: Sequence[Mapping[str, Any]]) -> Transition:
    events: list[SessionEvent] = []
    for answer in answers:
        events.append(response_settled(answer["responseId"], "applied"))
        events.append(
            interaction_settled(
                answer["interactionId"],
                "accepted",
                cause={"responseId": answer["responseId"]},
                response=answer.get("value"),
            )
        )
    return unchanged(view, events)


def refuse_answers(
    view: SessionView, answers: Sequence[Mapping[str, Any]], reason: str
) -> Transition:
    delivery_ids = dict.fromkeys(answer["deliveryId"] for answer in answers)
    return unchanged(
        view,
        [
            *(response_settled(answer["responseId"], "refused", reason) for answer in answers),
            *(
                fact(
                    "delivery.settled",
                    {"deliveryId": delivery_id, "outcome": "refused", "reason": reason},
                )
                for delivery_id in delivery_ids
            ),
        ],
    )


def withdraw_interactions(
    view: SessionView, interaction_ids: Sequence[str], reason: str
) -> Transition:
    return unchanged(view, [withdraw_interaction(id, reason) for id in interaction_ids])


def call_sign_ins(turn: TurnState) -> list[AuthorizationChallenge]:
    return [
        challenge  # type: ignore[misc]
        for batch in turn["batches"]
        for work in batch["work"].values()
        for challenge in work_sign_ins(work)
    ]


def await_sign_ins(
    batch: Batch,
    *,
    stopped: Sequence[Mapping[str, Any]],
    challenges: Sequence[AuthorizationChallenge],
    requester: Any = MISSING,
) -> Batch:
    """``stopped`` holds ``StoppedCall``s (``call``, ``connections``, ``approval``)."""
    held = [entry for entry in stopped if entry["call"]["callId"] in batch["work"]]
    if len(held) == 0:
        return batch
    next: Batch = (
        {**batch, "requester": requester}
        if "requester" not in batch and requester is not MISSING
        else batch
    )
    for entry in held:
        call = entry["call"]
        connections = entry["connections"]
        approval = entry.get("approval")

        def update(
            earlier: Work,
            call: Mapping[str, Any] = call,
            connections: Any = connections,
            approval: Any = approval,
        ) -> Work:
            work_call: dict[str, Any] = {"input": call["input"], "toolName": call["toolName"]}
            if call.get("version") is not None:
                work_call["version"] = call["version"]
            event: dict[str, Any] = {
                "signIns": [c for c in challenges if c["name"] in connections],
                "type": "require_sign_in",
            }
            if approval is not None:
                event["clearing"] = approval
            return {
                "call": work_call,  # type: ignore[typeddict-item]
                "phase": reduce_work_phase(earlier["phase"], event),  # type: ignore[arg-type]
            }

        next = update_batch_work(next, call["callId"], update)
    return next


def _sign_in_callback_facts(
    tables: PublicView,
    challenge: Mapping[str, Any],
    *,
    outcome: Literal["accepted", "declined", "failed"],
    reason: str | None = None,
    retryable: bool | None = None,
) -> list[SessionEvent]:
    interaction_id = sign_in_interaction_id(challenge)
    row = tables["interactions"].get(interaction_id)
    if row is None or row.get("status") != "open":
        return []
    delivery_id = f"callback_{interaction_id}"
    response_id = f"response_{delivery_id}"
    ended = interaction_settled(
        interaction_id,
        outcome,
        cause={"responseId": response_id},
        reason=MISSING if reason is None else reason,
    )
    return [
        {
            "data": {"deliveryId": delivery_id, "source": {"callback": "authorization"}},
            "type": "delivery.admitted",
        },
        response_submitted(
            {"deliveryId": delivery_id, "interactionId": interaction_id, "responseId": response_id}
        ),
        response_settled(response_id, "applied"),
        {**ended, "data": {**ended["data"], "response": {"retryable": False}}}
        if retryable is False
        else ended,
        delivery_applied(delivery_id),
    ]


def call_sign_ins_settled_commit(
    view: Mapping[str, Any],
    call: Mapping[str, Any],
    failure: Mapping[str, Any] | None = None,
) -> Commit | None:
    tables = view["projection"]["view"]
    if failure is None:
        settled: dict[str, Any] = {"outcome": "accepted"}
    else:
        settled = {
            "reason": failure.get("reason"),
            "retryable": failure.get("retryable"),
            "outcome": "declined" if failure.get("reason") == SIGN_IN_DECLINED else "failed",
        }
    events = [
        event
        for challenge in call.get("signIns") or []
        for event in _sign_in_callback_facts(tables, challenge, **settled)
    ]
    return None if len(events) == 0 else commit_of(events)


def complete_sign_in(
    view: SessionView,
    *,
    completions: Sequence[AuthorizationChallenge],
    declined: Set[str],
) -> Transition:
    tables = view["projection"]["view"]
    reported_by_calls = {sign_in_attempt_key(c) for c in call_sign_ins(view["turn"])}
    events: list[SessionEvent] = []
    for challenge in completions:
        attempt_id = challenge.get("attemptId")
        is_declined = attempt_id is not None and attempt_id in declined
        if not is_declined and sign_in_attempt_key(challenge) in reported_by_calls:
            continue
        events.extend(
            _sign_in_callback_facts(
                tables, challenge, outcome="declined", reason=SIGN_IN_DECLINED, retryable=False
            )
            if is_declined
            else _sign_in_callback_facts(tables, challenge, outcome="accepted")
        )
    return unchanged(view, events)


def control_delivery_for(
    view: SessionView, given: ControlDelivery | None = None
) -> ControlDelivery:
    if given is not None:
        return given
    return {"deliveryId": f"control_{view['projection']['view']['position']}"}


def controlled(
    delivery: ControlDelivery | None,
    control: str,
    build: Callable[[dict[str, Any] | None], Transition],
) -> Transition:
    if delivery is None:
        return build(None)
    built = build({"deliveryId": delivery["deliveryId"]})
    return {
        **built,
        "events": [
            control_admitted(delivery, control),
            *built["events"],
            delivery_applied(delivery["deliveryId"]),
        ],
    }


CANCELLED_CALL_RESULT = "The turn was cancelled before this call finished."


def cancel(view: SessionView, *, cause: Mapping[str, Any] | None = None) -> Transition:
    projection = view["projection"]
    turn_id = active_turn_id_of(projection)
    stopped = [
        batch
        for batch in view["turn"]["batches"]
        if should_stop_batch_on_cancel(
            {"turnId": batch["key"]["turnId"], "work": batch["work"]}, turn_id
        )
    ]
    stopped_request_ids = {
        ask["interactionId"] for batch in stopped for ask in batch_approval_asks(batch)
    }
    tables = projection["view"]
    events: list[SessionEvent] = [
        withdraw_interaction(row["interactionId"], "Cancelled.", "interrupted")
        for row in tables["interactions"].values()
        if row.get("status") == "open"
        and (
            row["interactionId"] in view["relayedRequestIds"]
            or row["interactionId"] in stopped_request_ids
            or row["request"]["kind"] == "budget"
        )
    ]
    active = active_turn(tables)
    events.extend(
        turn_settled(
            projection,
            {"cause": MISSING if cause is None else cause, "outcome": "cancelled"},
            active["turnId"] if active is not None else turn_id,
        )
    )
    events.extend(_unread_settled(view))
    turn = _without(view["turn"], "next", "queued")
    return {
        **commit_batches(turn, stopped, lambda _call_id: CANCELLED_CALL_RESULT),  # type: ignore[typeddict-item]
        "events": events,
        "signIns": [],
    }


def _unread_settled(view: SessionView) -> list[SessionEvent]:
    tables = view["projection"]["view"]
    queued = view["turn"].get("queued") or {}
    return [
        fact("delivery.settled", {"deliveryId": delivery["deliveryId"], "outcome": "ignored"})
        for delivery in queued.get("deliveries") or []
        if (tables["deliveries"].get(delivery["deliveryId"]) or {}).get("status") == "admitted"
    ]


def _contains(batches: Sequence[Batch], batch: Batch) -> bool:
    return any(entry is batch for entry in batches)


def orphaned_child_batches(
    batches: Sequence[Batch], removed_parents: Sequence[Batch]
) -> list[Batch]:
    """Compares batches by identity, as eve's ``Set`` of batch objects does."""
    removed = list(removed_parents)
    dropped_owners = {key for batch in removed_parents for key in batch["work"]}
    orphaned: list[Batch] = []
    grew = len(dropped_owners) > 0
    while grew:
        grew = False
        for batch in batches:
            if _contains(removed, batch):
                continue
            owner = batch.get("owner")
            if owner is not None and owner in dropped_owners:
                removed.append(batch)
                orphaned.append(batch)
                for key in batch["work"]:
                    if key not in dropped_owners:
                        dropped_owners.add(key)
                        grew = True
    return orphaned


class CommittedBatches(TypedDict):
    history: HistoryChange
    turn: TurnState


def commit_batches(
    turn: TurnState,
    completed: Sequence[Batch],
    stopped_result_of: Callable[[str], str] | None = None,
    stopped_batch_call_of: Callable[[str], StoppedBatchCall] | None = None,
    continuations: Sequence[ContinuationTransitionHooks] | None = None,
) -> CommittedBatches:
    responses = [batch for batch in completed if batch.get("owner") is None]
    owned = [batch for batch in completed if batch.get("owner") is not None]
    removed = [*completed, *orphaned_child_batches(turn["batches"], responses)]
    remaining: TurnState = {
        **turn,
        "batches": [batch for batch in turn["batches"] if not _contains(removed, batch)],
    }
    stopped_call_of = stopped_batch_call_of
    if stopped_call_of is None and stopped_result_of is not None:
        result_of = stopped_result_of

        def stopped_call_of(call_id: str) -> StoppedBatchCall:
            return {"message": result_of(call_id)}

    resumed = _resume_continuation_batches(remaining, owned, stopped_call_of, continuations)
    return {
        "history": {
            "append": [
                message
                for batch in responses
                for message in render_batch_transcript(batch, stopped_result_of)
            ]
        },
        "turn": resumed,
    }


def _hooks_by_kind(
    hooks: Sequence[ContinuationTransitionHooks],
) -> dict[str, ContinuationTransitionHooks]:
    return {hook.kind: hook for hook in hooks}


def _resume_continuation_batches(
    turn: TurnState,
    batches: Sequence[Batch],
    stopped_call_of: Callable[[str], StoppedBatchCall] | None,
    hooks: Sequence[ContinuationTransitionHooks] | None,
) -> TurnState:
    if len(batches) == 0 or hooks is None:
        return turn
    by_kind = _hooks_by_kind(hooks)
    next_batches: list[Batch] | None = None
    for child in batches:
        owner_id = child.get("owner")
        if owner_id is None:
            continue
        current = next_batches if next_batches is not None else turn["batches"]
        index = next(
            (
                i
                for i, batch in enumerate(current)
                if in_work_phase(batch["work"].get(owner_id), "running_driver")
            ),
            -1,
        )
        if index < 0:
            continue
        parent = current[index]
        owner = parent["work"].get(owner_id)
        if not in_work_phase(owner, "running_driver"):
            continue
        assert owner is not None
        driver = owner["phase"]["driver"]
        hook = by_kind.get(driver["kind"])
        resume_batch = None if hook is None else hook.resume_batch
        if resume_batch is None:
            continue
        entry = {"callId": owner_id, **driver}
        updated = resume_batch(entry, child, stopped_call_of)
        if updated is not entry:
            next_driver = {key: value for key, value in updated.items() if key != "callId"}
            if next_batches is None:
                next_batches = list(turn["batches"])
            next_batches[index] = set_work_phase(
                parent,
                owner_id,
                lambda work, next_driver=next_driver: reduce_work_phase(  # type: ignore[misc]
                    work["phase"], {"driver": next_driver, "type": "start_driver"}
                ),
            )
    return {**turn, "batches": next_batches} if next_batches is not None else turn


def clear(view: SessionView, *, cause: Mapping[str, Any] | None = None) -> Transition:
    projection = view["projection"]
    change_id = next_change_id(projection)
    given = MISSING if cause is None else cause
    return {
        "history": {"rewrite": []},
        "signIns": [],
        "events": [
            *_cleared_interactions(view),
            *turn_settled(projection, {"cause": given, "outcome": "cancelled"}),
            *_unread_settled(view),
            context_started({"cause": given, "changeId": change_id, "kind": "clear"}),
            fact(
                "context.settled",
                {"changeId": change_id, "kind": "clear", "outcome": "completed", "selects": None},
            ),
        ],
        "turn": {"batches": [], "remembered": view["turn"]["remembered"]},
    }


def _cleared_interactions(view: SessionView) -> list[SessionEvent]:
    tables = view["projection"]["view"]
    return [
        withdraw_interaction(row["interactionId"], "The context was cleared.", "interrupted")
        for row in tables["interactions"].values()
        if row.get("status") == "open" and row["interactionId"] not in view["relayedRequestIds"]
    ]
