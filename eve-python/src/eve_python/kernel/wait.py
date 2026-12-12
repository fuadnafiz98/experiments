"""What a session waits on between steps: a continuation, a person, or tasks.

Port of ``kernel/wait.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.kernel.continuation import (
    continuation_wake_at,
    earliest_wake_at,
    is_runnable_continuation,
)
from eve_python.protocol.projection.tables import SessionView


class WaitFacts(TypedDict):
    """``activeTurnId`` is absent (or ``None``) between turns."""

    activeTurnId: NotRequired[str | None]
    hasQueuedTurnInput: bool
    hasOtherPersonWait: bool
    ownOpenRequestIds: Collection[str]
    taskCallIds: Sequence[str]
    tables: SessionView


type WaitReason = Literal["continuation", "person", "tasks"]


class RunnableWait(TypedDict):
    kind: Literal["runnable"]
    continuation: NotRequired[Mapping[str, Any]]


class WaitingWait(TypedDict):
    kind: Literal["waiting"]
    reasons: list[WaitReason]
    wakeAt: NotRequired[int | float]


class IdleWait(TypedDict):
    kind: Literal["idle"]


type SessionWait = RunnableWait | WaitingWait | IdleWait


def due_continuations(
    continuations: Sequence[Mapping[str, Any]], now: int | float
) -> list[Mapping[str, Any]]:
    """A continuation whose ``wakeAt`` has come loses its ``waiting``; the others are returned
    as they are."""
    out: list[Mapping[str, Any]] = []
    for continuation in continuations:
        wake_at = continuation_wake_at(continuation)
        # ``not (wake_at > now)``, not ``wake_at <= now``: a NaN wake time is due.
        if wake_at is not None and not (wake_at > now):
            out.append({k: v for k, v in continuation.items() if k != "waiting"})
        else:
            out.append(continuation)
    return out


def _holds_messages(tables: SessionView, own_open_request_ids: Collection[str]) -> bool:
    for interaction_id in own_open_request_ids:
        row = tables["interactions"].get(interaction_id)
        if row is not None and row["request"]["kind"] == "budget":
            return True
    return False


def session_wait(
    facts: Mapping[str, Any],
    now: int | float,
    continuations: Sequence[Mapping[str, Any]],
) -> SessionWait:
    due = due_continuations(continuations, now)
    continuation = next((c for c in due if is_runnable_continuation(c)), None)
    if continuation is not None:
        return {"kind": "runnable", "continuation": continuation}
    reasons: list[WaitReason] = []
    if len(due) > 0:
        reasons.append("continuation")
    if len(facts["ownOpenRequestIds"]) > 0 or facts["hasOtherPersonWait"]:
        reasons.append("person")
    if len(facts["taskCallIds"]) > 0:
        reasons.append("tasks")
    steers = (
        facts["hasQueuedTurnInput"]
        and all(entry["onSteer"] == "cancel" for entry in due)
        and not _holds_messages(facts["tables"], facts["ownOpenRequestIds"])
    )
    if len(reasons) > 0 and not steers:
        wake_at = earliest_wake_at(due)
        if wake_at is None:
            return {"kind": "waiting", "reasons": reasons}
        return {"kind": "waiting", "reasons": reasons, "wakeAt": wake_at}
    if facts.get("activeTurnId") is None and not facts["hasQueuedTurnInput"]:
        return {"kind": "idle"}
    return {"kind": "runnable"}
