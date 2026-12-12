"""Token usage of a session and a turn, and what of it was already reported.

Port of ``harness/session-usage.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.harness.session_machine.view import stored_projection
from eve_python.kernel.session_state import SESSION_STATE_KEYS
from eve_python.shared.token_usage_math import add_token_usage, usage_since

_REPORTED_SESSION_USAGE_STATE_KEY = SESSION_STATE_KEYS["reportedSessionUsage"]

NO_USAGE: dict[str, Any] = {
    "cacheReadTokens": 0,
    "cacheWriteTokens": 0,
    "inputTokens": 0,
    "outputTokens": 0,
}


def session_usage(session: Mapping[str, Any]) -> dict[str, Any]:
    total: dict[str, Any] = stored_projection(session.get("state"))["view"]["usage"]["total"]
    return total


def turn_usage(view: Mapping[str, Any], turn_id: str) -> dict[str, Any]:
    total: dict[str, Any] = NO_USAGE
    for run in view["runs"].values():
        if run.get("usage") is None:
            continue
        owner = run["owner"]
        if "turnId" in owner:
            turn = owner["turnId"]
        else:
            change = view["changes"].get(owner["changeId"])
            turn = None if change is None else change.get("turnId")
        if turn == turn_id:
            total = add_token_usage(total, run["usage"])
    return total


def take_session_usage_delta[T: Mapping[str, Any]](session: T) -> dict[str, Any]:
    """``{"delta": ..., "session": ...}``."""
    total = session_usage(session)
    return {
        "delta": usage_since(total, _reported_usage(session.get("state"))),
        "session": _with_reported(session, total),
    }


def mark_usage_reported[T: Mapping[str, Any]](session: T, usage: Mapping[str, Any]) -> T:
    return _with_reported(session, add_token_usage(_reported_usage(session.get("state")), usage))


def with_model_usage(view: Mapping[str, Any], usage: Mapping[str, Any]) -> dict[str, Any]:
    return {**view, "usage": {"byKind": {"model": usage}, "total": usage}}


def _reported_usage(state: Mapping[str, Any] | None) -> Mapping[str, Any]:
    reported = None if state is None else state.get(_REPORTED_SESSION_USAGE_STATE_KEY)
    return NO_USAGE if reported is None else reported


def _with_reported[T: Mapping[str, Any]](session: T, usage: Mapping[str, Any]) -> T:
    out: Any = {
        **session,
        "state": {**(session.get("state") or {}), _REPORTED_SESSION_USAGE_STATE_KEY: usage},
    }
    return out  # type: ignore[no-any-return]
