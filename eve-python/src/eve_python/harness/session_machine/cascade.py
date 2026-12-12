"""Closing what a terminal fact leaves open under it, and stamping each fact with its scope.

Port of ``harness/session-machine/cascade.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any, Literal

from eve_python.harness.types import Commit, SessionEvent
from eve_python.protocol.events.catalog import FACT_CATALOG, is_fact_type, is_terminal_type
from eve_python.protocol.projection.fold import copy_view, fold_received_event
from eve_python.protocol.projection.tables import SessionView
from eve_python.protocol.projection.tree import (
    Family,
    Ref,
    is_open,
    open_under,
    ref_of,
    row_of,
    scope_of,
)

_TREE_FAMILY: dict[str, Family] = {
    "call": "call",
    "content": "part",
    "context": "change",
    "delivery": "delivery",
    "interaction": "interaction",
    "model": "run",
    "response": "response",
    "task": "task",
    "turn": "turn",
}

_ENDS_WITH: dict[str, dict[str, str]] = {
    "call": {"cut": "interrupted", "superseded": "abandoned"},
    "change": {"cut": "interrupted", "superseded": "interrupted"},
    "delivery": {"cut": "handled", "superseded": "handled"},
    "interaction": {"cut": "interrupted", "superseded": "abandoned"},
    "response": {"cut": "withdrawn", "superseded": "abandoned"},
    "run": {"cut": "interrupted", "superseded": "abandoned"},
    "task": {"cut": "cancelled", "superseded": "cancelled"},
    "turn": {"cut": "cancelled", "superseded": "cancelled"},
}

_Session = Literal["session"]


def _fold(view: SessionView, event: Mapping[str, Any]) -> None:
    fold_received_event(view, {**event, "meta": {"endOfLine": False}})


def cascade(view: SessionView, events: Sequence[SessionEvent]) -> list[SessionEvent]:
    if not any(is_fact_type(event.get("type")) for event in events):
        return list(events)
    scratch = copy_view(view)
    out: list[SessionEvent] = []

    def apply(event: SessionEvent) -> None:
        _fold(scratch, event)
        out.append(_stamped(scratch, event))

    explicit: set[str] = set()
    for event in events:
        ref = _ended_by(view, event, only_open=False)
        if ref is not None and ref != "session":
            explicit.add(f"{ref.family}:{ref.id}")

    def cascaded(refs: Sequence[Ref]) -> list[Ref]:
        return [ref for ref in refs if f"{ref.family}:{ref.id}" not in explicit]

    for event in events:
        owner = _ended_by(scratch, event)
        if owner is None:
            apply(event)
            continue
        data = event.get("data") or {}
        outcome = data.get("outcome")
        reason = data.get("reason")
        why = {"reason": _reason_for(owner, outcome, reason), "superseded": outcome == "abandoned"}
        probe = copy_view(scratch)
        _fold(probe, event)
        under = cascaded(open_under(probe, owner))

        def after(ref: Ref, owner: Ref | _Session = owner) -> bool:
            return ref.family == "delivery" and owner != "session"

        for ref in under:
            if not after(ref):
                apply(_closing(scratch, ref, why, owner == "session"))
        apply(event)
        for ref in under:
            if after(ref):
                apply(_closing(scratch, ref, why, False))
    return out


def _stamped(view: SessionView, event: SessionEvent) -> SessionEvent:
    type: Any = event.get("type")
    if not is_fact_type(type):
        return event
    descriptor = FACT_CATALOG[type]
    data = event.get("data") or {}
    family = _TREE_FAMILY.get(descriptor.family)
    id = data.get(descriptor.id_field) if descriptor.id_field else None
    about = (
        Ref(family, id)
        if family is not None and isinstance(id, str) and row_of(view, family, id) is not None
        else ref_of(data.get("owner"))
    )
    if about is None:
        return event
    scope = scope_of(view, about)
    return event if len(scope) == 0 else {**event, "scope": scope}


def close_under(view: SessionView, owner: Ref, reason: str) -> list[SessionEvent]:
    scratch = copy_view(view)
    facts: list[SessionEvent] = []
    for ref in open_under(scratch, owner):
        fact = _closing(scratch, ref, {"reason": reason, "superseded": False}, False)
        _fold(scratch, fact)
        facts.append(fact)
    return facts


def supersede(view: SessionView, which: Callable[[Ref], bool], reason: str) -> Commit:
    scratch = copy_view(view)
    facts: list[SessionEvent] = []
    for ref in open_under(scratch, "session"):
        if not is_open(scratch, ref) or not which(ref):
            continue
        fact = _closing(scratch, ref, {"reason": reason, "superseded": True}, False)
        _fold(scratch, fact)
        facts.append(fact)
    return facts


def _reason_for(owner: Ref | _Session, outcome: Any = None, reason: Any = None) -> str:
    if owner == "session":
        return "session-ended"
    assert isinstance(owner, Ref)
    family = owner.family
    if family == "turn":
        return "turn-ended" if outcome == "completed" else f"turn-{_js(outcome)}"
    if family == "run":
        return "model-call-retried" if outcome == "abandoned" else "steered"
    if family == "task":
        return reason if reason is not None else "task-ended"
    if family == "interaction":
        if reason is not None:
            return str(reason)
        return f"interaction-{outcome if outcome is not None else 'ended'}"
    if family == "change":
        return "context-change-failed"
    return f"{family}-{outcome if outcome is not None else 'ended'}"


def _js(value: Any) -> str:
    """A template literal's ``${value}`` for the outcome strings (``undefined`` when absent)."""
    return "undefined" if value is None else str(value)


def _ended_by(
    view: SessionView, event: Mapping[str, Any], *, only_open: bool = True
) -> Ref | _Session | None:
    type: Any = event.get("type")
    if not is_fact_type(type) or not is_terminal_type(type):
        return None
    if type == "session.ended":
        return "session"
    descriptor = FACT_CATALOG[type]
    family = _TREE_FAMILY.get(descriptor.family)
    id = (event.get("data") or {}).get(descriptor.id_field)
    if family is None or not isinstance(id, str):
        return None
    ref = Ref(family, id)
    return ref if not only_open or is_open(view, ref) else None


def _closing(
    view: SessionView, ref: Ref, why: Mapping[str, Any], session_ended: bool
) -> SessionEvent:
    reason = why["reason"]
    ends = _ENDS_WITH[ref.family]
    outcome = ends["superseded"] if why["superseded"] else ends["cut"]
    scope = scope_of(view, ref)
    family = ref.family
    if family == "interaction":
        return {
            "data": {"interactionId": ref.id, "outcome": outcome, "reason": reason},
            "scope": scope,
            "type": "interaction.settled",
        }
    if family == "response":
        return {
            "data": {"outcome": outcome, "reason": reason, "responseId": ref.id},
            "type": "response.settled",
        }
    if family == "call":
        return {
            "data": {"callId": ref.id, "outcome": outcome, "reason": reason},
            "scope": scope,
            "type": "call.settled",
        }
    if family == "run":
        return {
            "data": {"outcome": outcome, "runId": ref.id},
            "scope": scope,
            "type": "model.settled",
        }
    if family == "task":
        return {
            "data": {"outcome": outcome, "reason": reason, "taskId": ref.id},
            "scope": scope,
            "type": "task.ended",
        }
    if family == "change":
        change = row_of(view, "change", ref.id)
        assert change is not None
        return {
            "data": {"changeId": ref.id, "kind": change["kind"], "outcome": outcome},
            "scope": scope,
            "type": "context.settled",
        }
    if family == "delivery":
        delivery = row_of(view, "delivery", ref.id)
        turn_id = None if delivery is None else delivery.get("turnId")
        if session_ended or turn_id is None:
            return {
                "data": {"deliveryId": ref.id, "outcome": "failed", "reason": reason},
                "type": "delivery.settled",
            }
        return {
            "data": {"deliveryId": ref.id, "outcome": outcome, "turnId": turn_id},
            "type": "delivery.settled",
        }
    turn = row_of(view, "turn", ref.id)
    reply = None if turn is None else turn.get("reply")
    data: dict[str, Any] = {"outcome": outcome}
    if reply is not None and len(reply) > 0:
        data["reply"] = reply
    data["turnId"] = ref.id
    return {"data": data, "scope": scope, "type": "turn.settled"}
