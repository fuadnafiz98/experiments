"""Turn cancellation errors.

Port of ``harness/turn-cancellation.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from typing import Any

from eve_python.shared.abort import AbortSignal

_TURN_CANCELLED_ERROR_NAME = "TurnCancelledError"


class TurnCancelledError(Exception):
    def __init__(self, message: str = "The turn was cancelled.") -> None:
        super().__init__(message)
        self.name = _TURN_CANCELLED_ERROR_NAME


class SessionLimitDeclinedError(TurnCancelledError):
    def __init__(self) -> None:
        super().__init__("The user declined a fresh session token budget.")


def is_turn_cancellation(error: Any) -> bool:
    current: Any = error
    seen: set[int] = set()
    while current is not None and not isinstance(current, (str, int, float, bool)):
        if id(current) in seen:
            return False
        seen.add(id(current))
        name = current.get("name") if isinstance(current, dict) else getattr(current, "name", None)
        if name == _TURN_CANCELLED_ERROR_NAME:
            return True
        current = (
            current.get("cause")
            if isinstance(current, dict)
            else getattr(current, "cause", None) or getattr(current, "__cause__", None)
        )
    return False


def throw_if_turn_aborted(abort_signal: AbortSignal | None) -> None:
    if abort_signal is None or abort_signal.aborted is not True:
        return
    if is_turn_cancellation(abort_signal.reason):
        raise abort_signal.reason
    raise TurnCancelledError()
