"""The kernel's next step: resume or cancel a continuation, call the model, park, or settle.

Port of ``kernel/decide.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.kernel.continuation import (
    ContinuationSummary,
    earliest_wake_at,
    has_runnable_continuation,
    next_continuation_for_step,
)


class KernelSnapshot(TypedDict):
    """``activeTurnId`` is absent (or ``None``) between turns."""

    activeTurnId: NotRequired[str | None]
    awaitsProviderToolResult: bool
    blocked: bool
    continuations: Sequence[ContinuationSummary]
    endingStepCommitted: bool
    hasQueuedClientContext: bool
    hasQueuedTurnInput: bool
    queuedMessagePresent: bool
    workingTaskIds: Sequence[str]


class KernelStep(TypedDict):
    hasTurnMessages: bool
    runtimeEndsTurn: bool


class CancelContinuationEffect(TypedDict):
    callId: str
    continuationKind: str
    kind: Literal["cancel_continuation"]


class ResumeContinuationEffect(TypedDict):
    callId: str
    continuationKind: str
    kind: Literal["resume_continuation"]
    requeueTurnInput: bool


class CallModelEffect(TypedDict):
    kind: Literal["call_model"]
    takeQueuedClientContext: bool


class SettleTurnEffect(TypedDict):
    kind: Literal["settle_turn"]


class ParkEffect(TypedDict):
    kind: Literal["park"]
    wakeAt: NotRequired[int | float]


class YieldQueuedEffect(TypedDict):
    kind: Literal["yield_queued"]


class HoldEffect(TypedDict):
    kind: Literal["hold"]
    taskIds: Sequence[str]


type NextEffect = (
    CancelContinuationEffect
    | ResumeContinuationEffect
    | CallModelEffect
    | SettleTurnEffect
    | ParkEffect
    | YieldQueuedEffect
    | HoldEffect
)


def queue_turn_input_first(snapshot: Mapping[str, Any], decided: Mapping[str, Any]) -> bool:
    """``decided`` carries ``approvedCount`` and ``settledApprovals``."""
    return (
        decided["approvedCount"] > 0
        or bool(decided["settledApprovals"])
        or (
            bool(snapshot["awaitsProviderToolResult"])
            and snapshot.get("activeTurnId") is not None
        )
    )


def parks_before_turn(snapshot: Mapping[str, Any], approved_count: int) -> bool:
    return (
        approved_count == 0
        and not has_runnable_continuation(snapshot["continuations"])
        and bool(snapshot["blocked"])
    )


def decide_next(snapshot: Mapping[str, Any], step: Mapping[str, Any]) -> NextEffect:
    steered = bool(step["hasTurnMessages"] or snapshot["queuedMessagePresent"])
    continuation_step = next_continuation_for_step(snapshot["continuations"], steered=steered)
    if continuation_step is not None:
        call_id = continuation_step["continuation"]["callId"]
        kind = continuation_step["continuation"]["kind"]
        if continuation_step["action"] == "cancel":
            return {"callId": call_id, "continuationKind": kind, "kind": "cancel_continuation"}
        return {
            "callId": call_id,
            "continuationKind": kind,
            "kind": "resume_continuation",
            "requeueTurnInput": step["hasTurnMessages"],
        }
    if snapshot["blocked"]:
        park: ParkEffect = {"kind": "park"}
        wake_at = earliest_wake_at(snapshot["continuations"])
        if wake_at is not None:
            park["wakeAt"] = wake_at
        return park
    if snapshot["hasQueuedTurnInput"] and not snapshot["awaitsProviderToolResult"]:
        return {"kind": "yield_queued"}
    ends_turn = step["runtimeEndsTurn"] or snapshot["endingStepCommitted"]
    if ends_turn and not step["hasTurnMessages"] and not snapshot["hasQueuedTurnInput"]:
        if len(snapshot["workingTaskIds"]) > 0:
            return {"kind": "hold", "taskIds": snapshot["workingTaskIds"]}
        return {"kind": "settle_turn"}
    return {
        "kind": "call_model",
        "takeQueuedClientContext": bool(
            snapshot["hasQueuedClientContext"]
            and not (snapshot["awaitsProviderToolResult"] and snapshot["hasQueuedTurnInput"])
        ),
    }
