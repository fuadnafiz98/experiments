"""Recovering a tool batch a crash interrupted: which calls settle, which run, which stop.

Port of ``kernel/interrupted-batch.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.kernel.work_phase import is_live_work_phase_kind, is_work_approved


class InterruptedCallFacts(TypedDict):
    started: bool
    hasAttemptOutcome: bool
    projectionCallStatus: NotRequired[Literal["requested", "running", "settled"]]
    interactionSettled: NotRequired[bool]
    interactionAccepted: NotRequired[bool]


type InterruptedWorkAction = Literal["mark_ready", "settle_approval", "settle_approved"]


class InterruptedWorkUpdate(TypedDict):
    action: InterruptedWorkAction
    callId: str


class InterruptedBatchDecision(TypedDict):
    """``disposition`` ``stop`` has reason ``started_call`` or ``no_live_work``;
    ``keep`` has ``unchanged`` or ``still_live``."""

    disposition: Literal["stop", "keep"]
    reason: Literal["started_call", "no_live_work", "unchanged", "still_live"]
    updates: list[InterruptedWorkUpdate]


def recover_interrupted_batch(
    work_map: Mapping[str, Mapping[str, Any]],
    inspect_call: Callable[[str], Mapping[str, Any]],
) -> InterruptedBatchDecision:
    entries = list(work_map.items())
    facts_by_call_id: dict[str, Mapping[str, Any]] = {}
    for call_id, work in entries:
        facts = inspect_call(call_id)
        facts_by_call_id[call_id] = facts
        if work["phase"]["kind"] != "running_driver" and facts["started"]:
            return {"disposition": "stop", "reason": "started_call", "updates": []}

    updates: list[InterruptedWorkUpdate] = []
    next_kinds: dict[str, str] = {}

    for call_id, work in entries:
        facts = facts_by_call_id[call_id]
        if work["phase"]["kind"] == "awaiting_approval" and facts.get("interactionSettled") is True:
            if (
                facts.get("interactionAccepted") is True
                and facts.get("projectionCallStatus") == "requested"
                and not facts["started"]
                and not facts["hasAttemptOutcome"]
            ):
                updates.append({"action": "mark_ready", "callId": call_id})
                next_kinds[call_id] = "ready"
            else:
                updates.append({"action": "settle_approval", "callId": call_id})
                next_kinds[call_id] = "settled"
            continue
        if is_work_approved(work) and (
            facts["hasAttemptOutcome"] or facts.get("projectionCallStatus") == "settled"
        ):
            updates.append({"action": "settle_approved", "callId": call_id})
            next_kinds[call_id] = "settled"
            continue
        next_kinds[call_id] = work["phase"]["kind"]

    if len(updates) == 0:
        return {"disposition": "keep", "reason": "unchanged", "updates": updates}

    for kind in next_kinds.values():
        if is_live_work_phase_kind(kind):
            return {"disposition": "keep", "reason": "still_live", "updates": updates}
    return {"disposition": "stop", "reason": "no_live_work", "updates": updates}
