"""Opening and withdrawing sign-in interactions.

Port of ``harness/hitl/sign-in-requests.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, cast

from eve_python.harness.approval_outcome import failed_call
from eve_python.harness.hitl.input_queue import with_queued
from eve_python.harness.hitl.sign_ins import (
    SignInWaiter,
    sign_in_attempt_key,
    superseded_challenges,
    with_sign_ins,
)
from eve_python.harness.interaction_facts import (
    interaction_settled,
    sign_in_interaction_id,
    sign_in_opened,
)
from eve_python.harness.session_machine.commit import Transition, transition
from eve_python.harness.session_machine.suspended_steps import work_sign_ins
from eve_python.harness.session_machine.transitions import await_sign_ins, runnable_calls, settle
from eve_python.harness.session_machine.view import turn_position
from eve_python.harness.types import SessionEvent
from eve_python.kernel.work_phase import is_work_approved
from eve_python.shared.missing import MISSING


def withdraw_sign_ins(
    view: Mapping[str, Any], reason: str, continuations: Sequence[Any] | None = None
) -> Transition:
    tables = view["projection"]["view"]
    waiting: list[dict[str, Any]] = []
    for batch in view["turn"]["batches"]:
        runnable_ids = {entry["call"]["callId"] for entry in runnable_calls(view, batch)}  # type: ignore[arg-type]
        for call_id, work in batch["work"].items():
            if is_work_approved(work) and call_id not in runnable_ids:
                waiting.append(
                    {
                        "callId": call_id,
                        "signIns": work_sign_ins(work),
                        "toolName": work["call"]["toolName"],
                    }
                )
    withdrawn = [*view["signIns"], *(c for call in waiting for c in call["signIns"])]
    unique: dict[str, Any] = {}
    for challenge in withdrawn:
        unique[sign_in_attempt_key(challenge)] = challenge
    events: list[SessionEvent] = []
    for challenge in unique.values():
        interaction_id = sign_in_interaction_id(challenge)
        row = tables["interactions"].get(interaction_id)
        if row is not None and row.get("status") == "open":
            events.append(interaction_settled(interaction_id, "withdrawn", reason=reason))
    settled = settle(
        view,  # type: ignore[arg-type]
        results=[
            cast(
                Any, failed_call(call_id=call["callId"], message=reason, tool_name=call["toolName"])
            )
            for call in waiting
        ],
        continuations=continuations,
    )
    return transition(**{**settled, "events": [*events, *settled["events"]], "signIns": []})


def require_sign_in(
    view: Mapping[str, Any],
    *,
    challenges: Sequence[Mapping[str, Any]],
    calls: Sequence[Mapping[str, Any]] | None = None,
    wait_on: SignInWaiter | None = None,
    queued: Mapping[str, Any] | None = None,
    requester: Any = MISSING,
) -> Transition:
    turn_id = turn_position(view["projection"])["turnId"]
    tables = view["projection"]["view"]
    opening = [
        challenge
        for challenge in challenges
        if sign_in_interaction_id(challenge) not in tables["interactions"]
    ]
    superseded: dict[str, None] = {}
    for challenge in superseded_challenges(view["signIns"], challenges):  # type: ignore[arg-type]
        interaction_id = sign_in_interaction_id(challenge)
        row = tables["interactions"].get(interaction_id)
        if row is not None and row.get("status") == "open":
            superseded[interaction_id] = None
    superseded_ids = set(superseded)
    events: list[SessionEvent] = [
        interaction_settled(
            interaction_id, "abandoned", reason="Superseded by a newer authorization attempt."
        )
        for interaction_id in superseded
    ]
    for asked in opening:
        candidate_id = asked.get("candidateId")
        opened = sign_in_opened(
            asked,
            subject={"responseId": candidate_id}
            if candidate_id is not None and candidate_id in tables["responses"]
            else {"turnId": turn_id},
        )
        waited = None if wait_on is None else wait_on(tables, opened["data"], superseded_ids)
        events.append({**opened, "data": waited if waited is not None else opened["data"]})
    turn = with_queued(view["turn"], queued)
    sign_ins = with_sign_ins(view["signIns"], challenges)  # type: ignore[arg-type]
    batches = (
        turn["batches"]
        if calls is None
        else [
            await_sign_ins(batch, challenges=challenges, requester=requester, stopped=calls)  # type: ignore[arg-type]
            for batch in turn["batches"]
        ]
    )
    return transition(events=events, signIns=sign_ins, turn={**turn, "batches": batches})
