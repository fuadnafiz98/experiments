"""Opening and settling the usage-limit prompt.

Port of ``harness/hitl/limits.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.harness.hitl.budget_request import LimitAsk, limit_decision
from eve_python.harness.hitl.interaction_ledger import (
    response_ledger,
    response_of,
    settle_interaction,
    standing_answers,
)
from eve_python.harness.interaction_facts import interaction_opened
from eve_python.harness.session_machine.commit import Transition, transition
from eve_python.harness.session_machine.view import own_open_request_ids, turn_position
from eve_python.protocol.projection.reader import open_requests
from eve_python.protocol.projection.selectors import interaction_owner

_INVALID_BUDGET_ANSWER = "The budget prompt takes Continue or Stop."


def open_limit(view: Mapping[str, Any]) -> dict[str, Any] | None:
    own = own_open_request_ids(view)
    tables = view["projection"]["view"]
    row = next(
        (
            open
            for open in open_requests(tables)
            if open["request"]["kind"] == "budget" and open["interactionId"] in own
        ),
        None,
    )
    if row is None:
        return None
    found: dict[str, Any] = {"row": row}
    turn_id = interaction_owner(tables, row).get("turnId")
    if turn_id is not None:
        found["turnId"] = turn_id
    return found


def request_limit(view: Mapping[str, Any], ask: LimitAsk) -> Transition:
    turn_id = turn_position(view["projection"])["turnId"]
    return transition(
        events=[
            interaction_opened(
                interaction_id=ask["interactionId"],
                request=ask["request"],
                subject={"turnId": turn_id},
            )
        ],
        turn=view["turn"],
    )


def settle_limit(view: Mapping[str, Any]) -> Transition:
    """The transition carries ``limit`` (``{"granted"}``) when the prompt was answered."""
    open = open_limit(view)
    tables = view["projection"]["view"]
    interaction_id = None if open is None else open["row"]["interactionId"]
    answer = None if interaction_id is None else standing_answers(tables).get(interaction_id)
    response = None if interaction_id is None else response_of(interaction_id, answer)
    if open is None or interaction_id is None or answer is None or response is None:
        return transition(events=[], turn=view["turn"])
    responses = response_ledger(tables)
    granted = limit_decision(response)
    if granted is None:
        responses.settle(answer["responseId"], "refused", _INVALID_BUDGET_ANSWER)
        return transition(events=responses.facts(), turn=view["turn"])
    settled = settle_interaction(
        responses,
        interaction_id,
        "accepted" if granted["granted"] else "declined",
        answer=answer,
        response=response,
    )
    return transition(events=[*responses.facts(), settled], limit=granted, turn=view["turn"])
