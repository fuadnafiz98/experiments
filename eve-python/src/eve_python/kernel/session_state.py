"""Typed slots in a session's free-form ``state`` map.

Port of ``kernel/session-state.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, NotRequired, TypedDict, TypeVar

from eve_python.shared.missing import MISSING, Missing

SESSION_STATE_KEYS: Final = {
    "nextTaskHold": "eve.harness.nextTaskHold",
    "hitlRequests": "eve.runtime.hitl.requests",
    "reportedSessionUsage": "eve.harness.reportedSessionUsage",
    "sessionProjection": "eve.harness.sessionProjection",
    "turnClientContext": "eve.harness.turnClientContext",
    "turnInterruptions": "eve.turn-interruptions",
    "turnState": "eve.harness.turnState",
}

type SessionStateKey = str
type StateMap = Mapping[str, Any]

S = TypeVar("S", bound=Mapping[str, Any])


class SessionStateSlot[V]:
    """One key of the session state map, read and written as a value of type ``V``.

    ``write`` with ``MISSING`` (TS ``undefined``) removes the key; ``None`` does too, since no
    slot holds a null value. A state left empty is ``None`` (TS ``undefined``).
    """

    __slots__ = ("key",)

    def __init__(self, key: SessionStateKey) -> None:
        self.key = key

    def read(self, state: StateMap | None) -> V | None:
        if state is None:
            return None
        value: V | None = state.get(self.key)
        return value

    def write(self, state: S | None, value: V | Missing | None) -> S | None:
        next: dict[str, Any] = {} if state is None else dict(state)
        if value is MISSING or value is None:
            next.pop(self.key, None)
        else:
            next[self.key] = value
        if len(next) == 0:
            return None
        out: Any = next
        return out


def session_state_slot(key: SessionStateKey) -> SessionStateSlot[Any]:
    return SessionStateSlot(key)


class NextTaskHold(TypedDict):
    turnId: str
    taskIds: list[str]
    woke: NotRequired[bool]


next_task_hold: Final[SessionStateSlot[NextTaskHold]] = SessionStateSlot(
    SESSION_STATE_KEYS["nextTaskHold"]
)

MAX_TURN_INTERRUPTIONS: Final = 3


class _TurnInterruptions(TypedDict):
    turnId: str
    count: int


_TURN_INTERRUPTIONS: Final[SessionStateSlot[_TurnInterruptions]] = SessionStateSlot(
    SESSION_STATE_KEYS["turnInterruptions"]
)


def turn_interruptions(state: StateMap | None, turn_id: str) -> int:
    stored = _TURN_INTERRUPTIONS.read(state)
    return stored["count"] if stored is not None and stored.get("turnId") == turn_id else 0


def with_turn_interruptions[S: Mapping[str, Any]](session: S, turn_id: str, count: int) -> S:
    state = _TURN_INTERRUPTIONS.write(session.get("state"), {"count": count, "turnId": turn_id})
    out: Any = {**session, "state": state}
    return out
