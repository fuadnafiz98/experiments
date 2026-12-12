"""What follows a model response: continue, hold on tasks, or settle the turn.

Port of ``kernel/after-model.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, NotRequired, TypedDict

type AfterModelRetry = Literal["length", "missing_final_output"]


class AfterModelDecisionInput(TypedDict):
    """The keyword arguments of ``decide_after_model``, as eve names them."""

    calledFinalOutput: bool
    endsTurn: bool
    finishReason: NotRequired[str]
    hasOutputSchema: NotRequired[bool]
    hasQueuedTurnInput: bool
    lastResponseRoleIsTool: bool
    outcomeEndsResponse: bool
    workingTaskIds: Sequence[str]


class ContinueDecision(TypedDict):
    kind: Literal["continue"]


class HoldTasksDecision(TypedDict):
    kind: Literal["hold_tasks"]
    taskIds: Sequence[str]


class SettleTurnDecision(TypedDict):
    deliverFinalOutput: bool
    kind: Literal["settle_turn"]
    retry: NotRequired[AfterModelRetry]


type AfterModelDecision = ContinueDecision | HoldTasksDecision | SettleTurnDecision


def decide_after_model(
    *,
    called_final_output: bool,
    ends_turn: bool,
    finish_reason: str | None,
    has_output_schema: bool | None = None,
    has_queued_turn_input: bool,
    last_response_role_is_tool: bool,
    outcome_ends_response: bool,
    working_task_ids: Sequence[str],
) -> AfterModelDecision:
    delivered = called_final_output and len(working_task_ids) == 0
    if not delivered and (
        (last_response_role_is_tool and not ends_turn)
        or outcome_ends_response
        or has_queued_turn_input
    ):
        return {"kind": "continue"}
    if len(working_task_ids) > 0:
        return {"kind": "hold_tasks", "taskIds": working_task_ids}
    retry: AfterModelRetry | None = (
        None
        if delivered or ends_turn
        else (
            "length"
            if finish_reason == "length"
            else "missing_final_output"
            if has_output_schema is True
            else None
        )
    )
    decision: SettleTurnDecision = {"deliverFinalOutput": delivered, "kind": "settle_turn"}
    if retry is not None:
        decision["retry"] = retry
    return decision
