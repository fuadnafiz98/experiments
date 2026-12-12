"""What the actor hands eve's core step, and what it keeps between slices.

Port of the host side of eve's fenced actor (``hosts/fenced/actor-shared.ts``:
``planActorSlice``, ``computeCommitTransition``, ``resolveCompletedSliceMeta``;
``hosts/fenced/session-record.ts``: ``fromPendingDelivery``,
``canAdmitDuringActiveTurn``) onto the SQL store's inbox rows.

The stored session (the ``state`` column) is::

    {"v": 2, "session": {continuationToken, compaction, state?, outputSchema?},
     "turnSteps": {turnId, steps}?, "runnable": true?}

History lives in its own table and the serialized context in the ``context`` column.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping, Sequence
from typing import Any, cast

from eve_python.harness.session_machine.view import stored_projection
from eve_python.kernel.admission import is_steering_delivery
from eve_python.kernel.principal import principal_of
from eve_python.protocol.projection import active_turn_id_of, latest_turn_id_of
from eve_python.protocol.projection.reader import open_requests
from eve_python.store.port import InboxRow

SCHEMA_VERSION = 2
DEFAULT_MAX_STEPS_PER_SLICE = 1
DEFAULT_MAX_STEPS_PER_TURN = 50

_SESSION_KEYS = ("compaction", "continuationToken", "outputSchema", "state")


def new_state(session_id: str) -> dict[str, Any]:
    """The stored state of a session that has run nothing yet."""
    return {
        "v": SCHEMA_VERSION,
        "session": {"compaction": {}, "continuationToken": f"fenced:{session_id}"},
    }


def harness_session(
    session_id: str, stored: Mapping[str, Any], history: Sequence[Any]
) -> dict[str, Any]:
    """The ``HarnessSession`` a core step takes, from the stored state and history."""
    session = dict(stored.get("session") or new_state(session_id)["session"])
    return {**session, "history": list(history), "sessionId": session_id}


def stored_state(
    session: Mapping[str, Any],
    *,
    turn_steps: Mapping[str, Any] | None,
    runnable: bool,
) -> dict[str, Any]:
    """The ``state`` column for a core step's session."""
    out: dict[str, Any] = {
        "v": SCHEMA_VERSION,
        "session": {k: session[k] for k in _SESSION_KEYS if k in session},
    }
    if turn_steps is not None:
        out["turnSteps"] = dict(turn_steps)
    if runnable:
        out["runnable"] = True
    return out


def projection_of(session: Mapping[str, Any]) -> Any:
    return stored_projection(session.get("state"))


def active_turn_id(session: Mapping[str, Any]) -> str | None:
    return active_turn_id_of(projection_of(session))


def latest_turn_id(session: Mapping[str, Any]) -> str | None:
    return latest_turn_id_of(projection_of(session))


def is_ended(session: Mapping[str, Any]) -> bool:
    return projection_of(session)["view"]["session"].get("status") == "ended"


# -- inbox rows as step input ----------------------------------------------------------------


def _text_parts(message: Any) -> list[dict[str, Any]]:
    if isinstance(message, str):
        return [{"kind": "text", "text": message}]
    if isinstance(message, Sequence):
        return [
            {"kind": "text", "text": part["text"]}
            for part in message
            if isinstance(part, Mapping) and part.get("type") == "text"
        ]
    if isinstance(message, Mapping) and isinstance(message.get("text"), str):
        return [{"kind": "text", "text": message["text"]}]
    return []


def step_input(row: InboxRow) -> dict[str, Any]:
    """A message or answers row as the core step's ``input`` (``fromPendingDelivery``)."""
    payload = row.payload
    if row.kind == "answers":
        return {
            "answers": [
                {
                    "deliveryId": row.delivery_id,
                    "responseId": answer.get("responseId") or f"{row.delivery_id}:{index}",
                    **{k: v for k, v in answer.items() if k != "responseId"},
                }
                for index, answer in enumerate(payload.get("answers") or [])
            ],
            "deliveries": [{"deliveryId": row.delivery_id, "parts": []}],
        }
    message = payload.get("message")
    out: dict[str, Any] = {
        "deliveries": [{"deliveryId": row.delivery_id, "parts": _text_parts(message)}],
        "message": message,
    }
    if row.turn_policy is not None:
        out["turnPolicy"] = row.turn_policy
    if payload.get("context") is not None:
        out["context"] = payload["context"]
    if row.auth is not None:
        out["auth"] = row.auth
    return out


def can_admit_during_active_turn(session: Mapping[str, Any], row: InboxRow) -> bool:
    """``canAdmitDuringActiveTurn``: answers always; a message only if it steers."""
    if row.kind == "answers":
        return True
    if row.kind != "message":
        return False
    paused = len(open_requests(projection_of(session)["view"])) > 0
    delivery: dict[str, Any] = {"payloads": [{"message": row.payload.get("message")}]}
    if row.auth is not None:
        delivery["auth"] = row.auth
    if row.turn_policy is not None:
        delivery["turnPolicy"] = row.turn_policy
    return is_steering_delivery(
        delivery,
        {"callerCallId": None, "principal": principal_of(cast(Any, row.auth))},
        paused=paused,
    )


# -- the plan of one slice -------------------------------------------------------------------


@dataclasses.dataclass
class SlicePlan:
    turn_id: str | None
    steps: int
    stop: Any = None
    control: Any = None
    taken: InboxRow | None = None
    #: Inbox rows the slice's first commit marks consumed.
    consumed: list[str] = dataclasses.field(default_factory=list)


def plan_slice(
    session: Mapping[str, Any],
    stored: Mapping[str, Any],
    rows: Sequence[InboxRow],
    *,
    max_steps_per_turn: int,
) -> SlicePlan:
    """``planActorSlice``: which inbox row, stop or control this slice runs."""
    turn_id = active_turn_id(session)
    counted = stored.get("turnSteps")
    steps = counted["steps"] if counted and counted.get("turnId") == turn_id else 0
    plan = SlicePlan(turn_id=turn_id, steps=steps)

    controls = [r for r in rows if r.kind == "control"]
    cancels = [r for r in rows if r.kind == "cancel"]
    if controls:
        row = controls[0]
        plan.control = row.payload.get("control")
        plan.consumed.append(row.delivery_id)
        return plan
    if cancels:
        plan.consumed.extend(r.delivery_id for r in cancels)
        wanted = [r.payload.get("turnId") for r in cancels]
        if turn_id is not None and any(t is None or t == turn_id for t in wanted):
            plan.stop = "cancel"
            return plan
    if turn_id is not None and stored.get("runnable") and steps >= max_steps_per_turn:
        plan.stop = {
            "code": "TURN_STEP_LIMIT",
            "message": f"The turn ran {steps} steps without settling.",
        }
        return plan
    inputs = [r for r in rows if r.kind in ("message", "answers")]
    if turn_id is None:
        plan.taken = inputs[0] if inputs else None
    else:
        plan.taken = next((r for r in inputs if can_admit_during_active_turn(session, r)), None)
    if plan.taken is not None:
        plan.consumed.append(plan.taken.delivery_id)
    return plan


def turn_steps_after(
    plan: SlicePlan, session: Mapping[str, Any], steps_run: int
) -> dict[str, Any] | None:
    """``resolveCompletedSliceMeta``: the steps the active turn has run so far."""
    after = active_turn_id(session)
    if after is None:
        return None
    return {"steps": (plan.steps if after == plan.turn_id else 0) + steps_run, "turnId": after}


def history_change(
    before: Sequence[Any], after: Sequence[Any]
) -> tuple[list[Any], list[Any] | None]:
    """``(append, new_epoch)``: what the store writes to turn ``before`` into ``after``."""
    if len(after) >= len(before) and list(after[: len(before)]) == list(before):
        return list(after[len(before) :]), None
    return [], list(after)


__all__ = [
    "DEFAULT_MAX_STEPS_PER_SLICE",
    "DEFAULT_MAX_STEPS_PER_TURN",
    "SCHEMA_VERSION",
    "SlicePlan",
    "active_turn_id",
    "can_admit_during_active_turn",
    "harness_session",
    "history_change",
    "is_ended",
    "latest_turn_id",
    "new_state",
    "plan_slice",
    "projection_of",
    "step_input",
    "stored_state",
    "turn_steps_after",
]
