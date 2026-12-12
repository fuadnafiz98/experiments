"""The phase of one tool call's work, and the reducer that moves it between phases.

Port of ``kernel/work-phase.ts`` (upstream-eve/packages/eve/src).

Phases and events are dicts (``{"kind": ...}``, ``{"type": ...}``). A clearing's
``interactionId`` and ``responder`` and a settled phase's ``skillLoad`` are left out when
absent or ``None``: eve leaves them out when ``undefined``, and none of them is ever null.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.kernel.continuation import ContinuationSteerPolicy, ContinuationWait
from eve_python.protocol.events.json import JsonValue
from eve_python.shared.missing import MISSING


class WorkClearing(TypedDict, total=False):
    interactionId: str
    responder: Any


class DriverPhasePayload(TypedDict):
    """``ToolContinuation`` without its ``callId``."""

    kind: str
    version: int
    onSteer: ContinuationSteerPolicy
    waiting: NotRequired[ContinuationWait]
    state: JsonValue


type WorkPhaseKind = Literal[
    "pending",
    "awaiting_approval",
    "awaiting_sign_in",
    "ready",
    "running_driver",
    "running_task",
    "settled",
]

type GenericWorkPhase = dict[str, Any]
"""One of: ``{"kind": "pending"}``, ``{"kind": "awaiting_approval", "approval"}``,
``{"kind": "awaiting_sign_in", "signIns", ...clearing}``, ``{"kind": "ready", ...clearing}``,
``{"kind": "running_driver", "driver"}``, ``{"kind": "running_task", "task"}``,
``{"kind": "settled", "result", "skillLoad"?}``."""

type WorkPhaseEvent = Mapping[str, Any]
"""One of: ``request_approval`` (``approval``), ``approve`` (``clearing``),
``require_sign_in`` (``signIns``, ``clearing``?), ``start_driver`` (``driver``),
``end_driver``, ``start_task`` (``task``), ``settle`` (``result``, ``skillLoad``?)."""


class PhaseHolder(TypedDict):
    phase: GenericWorkPhase


def in_work_phase(work: Mapping[str, Any] | None, *kinds: WorkPhaseKind) -> bool:
    return work is not None and any(kind == work["phase"]["kind"] for kind in kinds)


def is_work_approved(work: Mapping[str, Any] | None) -> bool:
    return in_work_phase(work, "ready", "awaiting_sign_in")


def is_work_settled(work: Mapping[str, Any] | None) -> bool:
    return in_work_phase(work, "settled")


def is_live_work_phase_kind(kind: str) -> bool:
    return kind in (
        "awaiting_approval",
        "awaiting_sign_in",
        "ready",
        "running_driver",
        "running_task",
    )


def is_work_batch_complete(work_map: Mapping[str, Mapping[str, Any]]) -> bool:
    return all(is_work_settled(work) for work in work_map.values())


def should_stop_batch_on_failure(batch: Mapping[str, Any]) -> bool:
    """``batch`` carries ``work`` and maybe ``owner``."""
    return batch.get("owner") is not None or any(
        in_work_phase(work, "ready", "awaiting_sign_in", "running_driver")
        for work in batch["work"].values()
    )


def should_stop_batch_on_cancel(batch: Mapping[str, Any], active_turn_id: str | None) -> bool:
    """``batch`` carries ``turnId`` and ``work``."""
    return (active_turn_id is not None and batch["turnId"] == active_turn_id) or any(
        in_work_phase(work, "running_task", "running_driver", "ready", "awaiting_sign_in")
        for work in batch["work"].values()
    )


def ready_phase_of(clearing: Mapping[str, Any]) -> GenericWorkPhase:
    phase: GenericWorkPhase = {"kind": "ready"}
    if clearing.get("interactionId") is not None:
        phase["interactionId"] = clearing["interactionId"]
    if clearing.get("responder") is not None:
        phase["responder"] = clearing["responder"]
    return phase


def settled_phase_of(result: Any, skill_load: Any = MISSING) -> GenericWorkPhase:
    phase: GenericWorkPhase = {"kind": "settled", "result": result}
    if skill_load is not MISSING and skill_load is not None:
        phase["skillLoad"] = skill_load
    return phase


def _first_defined(*values: Any) -> Any:
    """``a ?? b``."""
    for value in values:
        if value is not None:
            return value
    return None


def reduce_work_phase(current: GenericWorkPhase, event: WorkPhaseEvent) -> GenericWorkPhase:
    """Returns ``current`` itself when the event does not change it."""
    if current["kind"] == "settled":
        return current
    type = event["type"]
    if type == "request_approval":
        return {"approval": event["approval"], "kind": "awaiting_approval"}
    if type == "approve":
        return ready_phase_of(event["clearing"])
    if type == "require_sign_in":
        prior = current if current["kind"] in ("ready", "awaiting_sign_in") else {}
        clearing = event.get("clearing") or {}
        ready = ready_phase_of(
            {
                "interactionId": _first_defined(
                    clearing.get("interactionId"), prior.get("interactionId")
                ),
                "responder": _first_defined(clearing.get("responder"), prior.get("responder")),
            }
        )
        existing: Sequence[Any] = (
            current["signIns"] if current["kind"] == "awaiting_sign_in" else []
        )
        sign_ins = [*existing, *event["signIns"]]
        return (
            {**ready, "kind": "awaiting_sign_in", "signIns": sign_ins}
            if len(sign_ins) > 0
            else ready
        )
    if type == "start_driver":
        return {"driver": event["driver"], "kind": "running_driver"}
    if type == "end_driver":
        return {"kind": "pending"} if current["kind"] == "running_driver" else current
    if type == "start_task":
        return {"kind": "running_task", "task": event["task"]}
    if type == "settle":
        return settled_phase_of(event["result"], event.get("skillLoad", MISSING))
    raise ValueError(f"Unknown work phase event: {type!r}")
