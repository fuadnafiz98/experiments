"""Builders for the facts the harness commits.

Port of ``harness/facts.ts`` (upstream-eve/packages/eve/src). ``defined`` drops ``MISSING``
(TS ``undefined``) fields and keeps ``None`` (TS ``null``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.harness.types import ControlDelivery, SessionEvent
from eve_python.protocol.projection.selectors import active_turn
from eve_python.shared.missing import MISSING
from eve_python.shared.token_usage_math import is_usage_reading


def defined[T: Mapping[str, Any]](value: T) -> T:
    out: Any = {key: field for key, field in value.items() if field is not MISSING}
    return out  # type: ignore[no-any-return]


def fact(type: str, data: Mapping[str, Any]) -> SessionEvent:
    return {"data": defined(dict(data)), "type": type}


def usage_of(counts: Mapping[str, Any]) -> dict[str, Any]:
    def tokens(count: Any) -> Any:
        return count if is_usage_reading(count) else 0

    cost = counts.get("costUsd")
    return defined(
        {
            "cacheReadTokens": tokens(counts.get("cacheReadTokens")),
            "cacheWriteTokens": tokens(counts.get("cacheWriteTokens")),
            "costUsd": cost if is_usage_reading(cost) else MISSING,
            "inputTokens": tokens(counts.get("inputTokens")),
            "outputTokens": tokens(counts.get("outputTokens")),
        }
    )


def error_info_of(failure: Mapping[str, Any]) -> dict[str, Any]:
    details = failure.get("details") or {}
    error_id = details.get("errorId")
    hint = details.get("hint")
    return defined(
        {
            "code": failure["code"],
            "hint": hint.strip() if isinstance(hint, str) and len(hint.strip()) > 0 else MISSING,
            "id": error_id if isinstance(error_id, str) else MISSING,
            "message": failure["message"],
        }
    )


class ControlSettlement(TypedDict):
    control: ControlDelivery
    source: str
    outcome: Literal["ignored", "applied", "failed"]
    reason: NotRequired[str]


def session_ended_facts(
    projection: Mapping[str, Any] | None,
    *,
    outcome: Literal["completed", "failed"],
    cause: Any = MISSING,
    control: ControlDelivery | None = None,
    settles: Sequence[ControlSettlement] | None = None,
    error: Any = MISSING,
) -> list[SessionEvent]:
    facts: list[SessionEvent] = []
    if projection is not None and projection["view"]["session"]["status"] == "new":
        facts.append(fact("session.started", {}))
    for settlement in settles or []:
        facts.extend(control_settled(settlement))
    if control is not None:
        facts.extend([control_admitted(control, "reset"), delivery_applied(control["deliveryId"])])
    ended_cause = cause if control is None else {"deliveryId": control["deliveryId"]}
    facts.append(fact("session.ended", {"cause": ended_cause, "error": error, "outcome": outcome}))
    return facts


def turn_settled(
    projection: Mapping[str, Any],
    ending: Mapping[str, Any],
    turn_id: Any = MISSING,
) -> list[SessionEvent]:
    """``ending`` holds ``outcome`` and optionally ``cause`` and ``error`` (absent or
    ``MISSING`` when not given). ``turn_id`` defaults to the active turn."""
    if turn_id is MISSING or turn_id is None:
        row = active_turn(projection["view"])
        turn_id = None if row is None else row["turnId"]
    if turn_id is None:
        return []
    turn = projection["view"]["turns"].get(turn_id)
    reply = None if turn is None else turn.get("reply")
    return [
        fact(
            "turn.settled",
            {
                **ending,
                "reply": reply if reply is not None and len(reply) > 0 else MISSING,
                "turnId": turn_id,
            },
        )
    ]


def run_requested(owner: Mapping[str, Any], run_id: str) -> SessionEvent:
    return fact("model.requested", {"owner": owner, "runId": run_id})


def run_started(*, run_id: str, model_id: str, attempt: int) -> SessionEvent:
    return fact("model.started", {"attempt": attempt, "modelId": model_id, "runId": run_id})


class RunSettlement(TypedDict):
    runId: str
    outcome: str
    finishReason: NotRequired[str]
    generationId: NotRequired[str]
    error: NotRequired[dict[str, Any]]
    usage: NotRequired[dict[str, Any]]


def run_settled_facts(input: Mapping[str, Any]) -> list[SessionEvent]:
    """``input`` is a ``RunSettlement``; fields holding ``MISSING`` count as absent."""
    settled = {key: value for key, value in input.items() if key != "usage"}
    facts: list[SessionEvent] = [fact("model.settled", settled)]
    usage = input.get("usage", MISSING)
    if usage is not MISSING and usage is not None:
        facts.append(run_usage_recorded(input["runId"], usage))
    return facts


def run_usage_recorded(run_id: str, usage: Mapping[str, Any]) -> SessionEvent:
    return fact("usage.recorded", {"kind": "model", "owner": {"runId": run_id}, "usage": usage})


def delegated_usage_fact(call_id: str | None, usage: Mapping[str, Any]) -> SessionEvent:
    recorded = usage_of(usage)
    if call_id is None:
        return fact("usage.recorded", {"kind": "delegated-late", "usage": recorded})
    return fact(
        "usage.recorded", {"kind": "model", "owner": {"callId": call_id}, "usage": recorded}
    )


def context_started(data: Mapping[str, Any]) -> SessionEvent:
    return fact("context.started", data)


def control_admitted(delivery: ControlDelivery, control: str) -> SessionEvent:
    data: dict[str, Any] = {
        "deliveryId": delivery["deliveryId"],
        "principal": delivery.get("principal", MISSING),
        "source": {"control": control},
    }
    return fact("delivery.admitted", data)


def control_settled(settlement: ControlSettlement) -> list[SessionEvent]:
    control = settlement["control"]
    data: dict[str, Any] = {"deliveryId": control["deliveryId"], "outcome": settlement["outcome"]}
    if settlement.get("reason") is not None:
        data["reason"] = settlement["reason"]
    return [control_admitted(control, settlement["source"]), fact("delivery.settled", data)]


def delivery_applied(delivery_id: str) -> SessionEvent:
    return fact("delivery.settled", {"deliveryId": delivery_id, "outcome": "applied"})
