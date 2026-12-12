"""Opening, answering and settling approval interactions.

Port of ``harness/hitl/approvals.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from eve_python.approval.evaluation import (
    ApprovalDecisionRecord,
    ApprovalMemory,
    remember_decisions,
)
from eve_python.harness.approval_outcome import (
    TOOL_EXECUTION_DENIED_MESSAGE,
    failed_call,
    resolve_approval_outcome,
    unavailable_tool_message,
)
from eve_python.harness.call_facts import call_settled_from
from eve_python.harness.hitl.approval_prompt import pending_approvals
from eve_python.harness.hitl.interaction_ledger import (
    RunnableCall,
    response_ledger,
    response_of,
    settle_interaction,
    standing_answers,
)
from eve_python.harness.hitl.limits import open_limit, request_limit, settle_limit
from eve_python.harness.hitl.sign_in_requests import require_sign_in, withdraw_sign_ins
from eve_python.harness.interaction_facts import approval_opened, interaction_settled
from eve_python.harness.session_machine.commit import Transition, transition
from eve_python.harness.session_machine.suspended_steps import (
    add_batch,
    approval_hold,
    batch_approval_asks,
    batch_running_tasks,
    create_batch,
    ready_phase,
    set_work_phase,
    settled_phase,
)
from eve_python.harness.types import SessionEvent
from eve_python.protocol.projection.reader import SUPERSEDED_BY_MESSAGE
from eve_python.shared.missing import MISSING

__all__ = [
    "RunnableCall",
    "admit_answers",
    "approval_memory",
    "ask_approvals",
    "ask_rechecked_approvals",
    "dispatch",
    "open_deferred_approvals",
    "open_limit",
    "request_limit",
    "require_sign_in",
    "response_policy_request_ids",
    "settle_approvals",
    "settle_limit",
    "withdraw_sign_ins",
    "withdraw_unavailable",
]


def _phase(phase: Any) -> Callable[[Any], Any]:
    return lambda _work: phase


def ask_approvals(
    view: Mapping[str, Any],
    *,
    event: Mapping[str, Any],
    messages: Sequence[Mapping[str, Any]],
    requests: Sequence[Mapping[str, Any]],
    tasks: Sequence[Mapping[str, Any]],
    excluded_tools: Sequence[str] | None = None,
    ends_turn: bool | None = None,
    program: Mapping[str, Any] | None = None,
    response_auth_required_request_ids: Sequence[str] | None = None,
    requester: Any = MISSING,
) -> Transition:
    """``requester`` is ``MISSING`` when not given (TS ``undefined``)."""
    if isinstance(requester, Mapping) and requester.get("principalType") == "anonymous":
        requester = None
    pending_start = next(
        (index for index, message in enumerate(messages) if message["role"] != "tool"), -1
    )
    committed = list(messages) if pending_start == -1 else list(messages[:pending_start])
    turn = add_batch(
        view["turn"],
        create_batch(
            ends_turn=ends_turn,
            event=event,  # type: ignore[arg-type]
            excluded_tools=excluded_tools,
            messages=list(messages[len(committed) :]),  # type: ignore[arg-type]
            owner=None if program is None else program["callId"],
            requester=requester,
            requests=requests,  # type: ignore[arg-type]
            response_auth_required_request_ids=response_auth_required_request_ids,
            tasks=tasks,
        ),
    )
    return transition(
        history={"append": committed},
        events=[] if len(tasks) > 0 else [approval_opened(ask) for ask in requests],
        turn=turn,
    )


def ask_rechecked_approvals(
    view: Mapping[str, Any],
    *,
    requests: Sequence[Mapping[str, Any]],
    response_auth_required_request_ids: Sequence[str],
) -> Transition:
    events: list[SessionEvent] = []
    response_auth = set(response_auth_required_request_ids)
    batches = []
    for batch in view["turn"]["batches"]:
        asks = [ask for ask in requests if ask["call"]["callId"] in batch["work"]]
        if len(asks) == 0:
            batches.append(batch)
            continue
        if len(batch_running_tasks(batch)) == 0:
            events.extend(approval_opened(ask) for ask in asks)
        next = batch
        for ask in asks:
            call_id = ask["call"]["callId"]
            call = {key: value for key, value in ask["call"].items() if key != "callId"}
            rest = {key: value for key, value in next["work"].items() if key != call_id}
            next = {
                **next,
                "work": {
                    **rest,
                    call_id: {
                        "call": call,
                        "phase": approval_hold(ask, ask["interactionId"] in response_auth),
                    },
                },
            }
        batches.append(next)
    return transition(events=events, turn={**view["turn"], "batches": batches})


def response_policy_request_ids(tools: Any, requests: Sequence[Mapping[str, Any]]) -> list[str]:
    out = []
    for ask in requests:
        definition = tools.get(ask["call"]["toolName"])
        approval = None if definition is None else getattr(definition, "approval", None)
        if (
            approval is not None
            and not callable(approval)
            and getattr(approval, "response", None) is not None
        ):
            out.append(ask["interactionId"])
    return out


def open_deferred_approvals(view: Mapping[str, Any]) -> Transition:
    tables = view["projection"]["view"]
    events = [
        approval_opened(request)
        for batch in view["turn"]["batches"]
        if len(batch_running_tasks(batch)) == 0
        for request in batch_approval_asks(batch)
        if request["interactionId"] not in tables["interactions"]
    ]
    return transition(events=events, turn=view["turn"])


def dispatch(view: Mapping[str, Any], *, tasks: Sequence[Mapping[str, Any]]) -> Transition:
    batches = []
    for batch in view["turn"]["batches"]:
        mine = [task for task in tasks if task["callId"] in batch["work"]]
        next = batch
        for task in mine:
            next = set_work_phase(
                next,
                task["callId"],
                _phase({"kind": "running_task", "task": task}),
            )
        batches.append(next)
    return transition(events=[], turn={**view["turn"], "batches": batches})


def admit_answers(
    view: Mapping[str, Any],
    *,
    delivery: Mapping[str, Any] | None,
    check: Mapping[str, Any],
    ignored_delivery_ids: Sequence[str] | None = None,
    responder_context: Mapping[str, Sequence[str]] | None = None,
) -> Transition:
    """``check`` is a ``ResponderCheck`` (``{"admit", "refused", "weigh"}``)."""
    tables = view["projection"]["view"]
    responses = response_ledger(tables)
    answers = [] if delivery is None else delivery.get("answers") or []
    responses.submit(answers)
    for refused_entry in check["refused"]:
        if refused_entry.get("responseId") is not None:
            responses.settle(refused_entry["responseId"], "refused", refused_entry["reason"])
    for response_id in check["admit"]:
        responses.admit(response_id)
    refusal = "\n".join(entry["reason"] for entry in check["refused"])
    refused_ids = {entry.get("responseId") for entry in check["refused"]}
    carriers = [
        answer.get("deliveryId") for answer in answers if answer["responseId"] in refused_ids
    ]
    traced = len(carriers) == len(check["refused"]) and all(id is not None for id in carriers)
    refused_deliveries: dict[Any, None] = dict.fromkeys(
        carriers
        if traced
        else [
            d["deliveryId"] for d in ([] if delivery is None else delivery.get("deliveries") or [])
        ]
    )
    refused: list[SessionEvent] = [
        {
            "data": {"deliveryId": delivery_id, "outcome": "refused", "reason": refusal},
            "type": "delivery.settled",
        }
        for delivery_id in refused_deliveries
        if (tables["deliveries"].get(delivery_id) or {}).get("status") != "settled"
    ]
    ignored: list[SessionEvent] = [
        {"data": {"deliveryId": delivery_id, "outcome": "ignored"}, "type": "delivery.settled"}
        for delivery_id in dict.fromkeys(ignored_delivery_ids or [])
        if delivery_id not in refused_deliveries
        and (tables["deliveries"].get(delivery_id) or {}).get("status") == "admitted"
    ]
    return transition(
        events=[*responses.facts(), *refused, *ignored],
        responders=check["weigh"],
        responderContext=None if responder_context is None else dict(responder_context),
        turn=view["turn"],
    )


def settle_approvals(view: Mapping[str, Any], *, steer: bool) -> Transition:
    """The transition carries ``answered``."""
    tables = view["projection"]["view"]
    standing = standing_answers(tables)

    def answer_of(request: Mapping[str, Any]) -> dict[str, Any] | None:
        return response_of(request["interactionId"], standing.get(request["interactionId"]))

    responses = response_ledger(tables)
    answered = False
    events: list[SessionEvent] = []
    decisions: list[ApprovalDecisionRecord] = []

    def decide(request: Mapping[str, Any], outcome: str, reason: str | None = None) -> None:
        answer = None if outcome == "withdrawn" else standing.get(request["interactionId"])
        if answer is not None and outcome in ("accepted", "declined"):
            decisions.append(
                {"at": answer["introducedAt"], "outcome": outcome, "request": request}  # type: ignore[typeddict-item]
            )
        events.append(
            settle_interaction(
                responses,
                request["interactionId"],
                outcome,
                answer=answer,
                reason=reason,
                response=None if outcome == "withdrawn" else answer_of(request),
            )
        )

    batches = []
    for batch in view["turn"]["batches"]:
        pending = [
            request
            for request in pending_approvals(view, batch)
            if request["interactionId"] in tables["interactions"]
        ]
        if len(pending) == 0:
            batches.append(batch)
            continue
        complete = all(answer_of(request) is not None for request in pending)
        if not steer and not complete:
            batches.append(batch)
            continue
        answered = answered or complete
        next = batch
        for request in pending:
            call_id = request["call"]["callId"]
            tool_name = request["call"]["toolName"]
            outcome = resolve_approval_outcome(answer_of(request))
            reason, status = outcome["reason"], outcome["status"]
            if outcome["approved"]:
                answer = standing.get(request["interactionId"])
                responder = view["responders"].get("" if answer is None else answer["responseId"])
                clearing: dict[str, Any] = {"interactionId": request["interactionId"]}
                if responder is not None and responder.get("responder") is not None:
                    clearing["responder"] = responder["responder"]
                next = set_work_phase(next, call_id, _phase(ready_phase(clearing)))
                decide(request, "accepted")
                continue
            if status == "ignored":
                decide(request, "withdrawn", SUPERSEDED_BY_MESSAGE)
            else:
                decide(request, "invalid" if status == "invalid" else "declined")
            denied: dict[str, Any] = {"type": "execution-denied"}
            if reason is not None:
                denied = {"reason": reason, "type": "execution-denied"}
            next = set_work_phase(next, call_id, _phase(settled_phase(denied)))
            settled = call_settled_from(
                {
                    "callId": call_id,
                    "isError": True,
                    "kind": "tool-result",
                    "output": {
                        "approval": {"interactionId": request["interactionId"], "status": status},
                        "code": "TOOL_EXECUTION_DENIED",
                        "message": reason if reason is not None else TOOL_EXECUTION_DENIED_MESSAGE,
                        "tool": {"result": "not_run"},
                    },
                    "toolName": tool_name,
                },
                rejected=True,
            )
            events.append(
                {
                    **settled,
                    "data": {
                        **settled["data"],
                        "cause": {"interactionId": request["interactionId"]},
                    },
                }
            )
        batches.append(next)
    remembered = remember_decisions(view["turn"]["remembered"], decisions)
    return transition(
        answered=answered,
        events=[*responses.facts(), *events],
        turn={**view["turn"], "batches": batches, "remembered": remembered},
    )


def withdraw_unavailable(
    view: Mapping[str, Any], *, interaction_ids: Sequence[str], searchable: bool
) -> Transition:
    tables = view["projection"]["view"]
    responses = response_ledger(tables)
    gone = set(interaction_ids)
    events: list[SessionEvent] = []
    batches = []
    for batch in view["turn"]["batches"]:
        next = batch
        for request in pending_approvals(view, batch):
            if request["interactionId"] not in gone:
                continue
            call_id = request["call"]["callId"]
            tool_name = request["call"]["toolName"]
            message = unavailable_tool_message(tool_name, searchable)
            failed = failed_call(call_id=call_id, message=message, tool_name=tool_name)
            next = set_work_phase(next, call_id, _phase(settled_phase(failed["part"]["output"])))
            responses.close_others(request["interactionId"], None)
            events.append(
                interaction_settled(request["interactionId"], "withdrawn", reason=message)
            )
            events.append(call_settled_from(failed["result"]))
        batches.append(next)
    return transition(
        events=[*responses.facts(), *events], turn={**view["turn"], "batches": batches}
    )


def approval_memory(view: Mapping[str, Any]) -> ApprovalMemory:
    return {
        "pending": [
            request["remember"]["key"]
            for batch in view["turn"]["batches"]
            for request in pending_approvals(view, batch)
            if request.get("remember") is not None
        ],
        "remembered": view["turn"]["remembered"],
    }
