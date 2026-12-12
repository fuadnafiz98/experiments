"""The error for a failed session stream write.

Port of ``harness/session-stream-write-error.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from typing import Any


class SessionStreamWriteError(Exception):
    def __init__(self, cause: Any) -> None:
        detail = str(cause) if isinstance(cause, BaseException) else _js_string(cause)
        super().__init__(f"A session stream write failed: {detail}")
        self.cause = cause
        if isinstance(cause, BaseException):
            self.__cause__ = cause
        cause_name = (
            getattr(cause, "name", type(cause).__name__)
            if isinstance(cause, BaseException)
            else None
        )
        self.name = "AbortError" if cause_name == "AbortError" else "SessionStreamWriteError"


def _js_string(value: Any) -> str:
    if value is None:
        return "undefined"
    if value is True:
        return "true"
    if value is False:
        return "false"
    return str(value)


def find_session_stream_write_error(error: Any) -> SessionStreamWriteError | None:
    seen: set[int] = set()
    current = error
    while isinstance(current, (BaseException, dict)):
        if isinstance(current, SessionStreamWriteError):
            return current
        if id(current) in seen:
            return None
        seen.add(id(current))
        current = (
            current.get("cause")
            if isinstance(current, dict)
            else getattr(current, "cause", None) or current.__cause__
        )
    return None


def throw_if_session_stream_dead(error: Any) -> None:
    dead = find_session_stream_write_error(error)
    if dead is not None:
        raise dead
