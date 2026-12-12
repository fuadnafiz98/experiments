"""Checking the session usage limit.

Port of ``harness/hitl/budget.ts`` (upstream-eve/packages/eve/src). A limit is a function of
``{"total", "window"}`` usage dicts returning whether the limit is reached.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.harness.hitl.budget_request import (
    LimitAsk,
    create_session_limit_continuation_request,
    to_json_usage,
)
from eve_python.harness.session_machine.view import stored_projection
from eve_python.shared.json import JsonObject
from eve_python.shared.token_usage_math import is_usage_reading, usage_since

type SessionUsageLimit = Callable[[dict[str, Any]], bool]


def DEFAULT_SESSION_USAGE_LIMIT(usage: Mapping[str, Any]) -> bool:
    window = usage["window"]
    return bool(window["inputTokens"] - window["cacheReadTokens"] >= 40_000_000)


class SessionUsageLimitCheck(TypedDict):
    """``{"kind": "within"}``, ``{"kind": "ask", "ask"}`` or
    ``{"kind": "fail", "code", "details", "message"}``."""

    kind: Literal["within", "ask", "fail"]
    ask: NotRequired[LimitAsk]
    code: NotRequired[str]
    details: NotRequired[JsonObject]
    message: NotRequired[str]


def check_session_usage_limit(
    *,
    can_ask: bool,
    limit: SessionUsageLimit,
    session: Mapping[str, Any],
    turn_sequence: int,
    usage: Mapping[str, Any],
    window: Mapping[str, Any] | None = None,
) -> SessionUsageLimitCheck:
    total = usage
    started = (
        window if window is not None else stored_projection(session.get("state")).get("usageWindow")
    )
    counted = usage_since(total, None if started is None else started.get("start"))
    readable = all(count is None or is_usage_reading(count) for count in counted.values())
    if readable and (
        (
            counted["inputTokens"] == 0
            and counted["outputTokens"] == 0
            and not counted.get("costUsd")
        )
        or not limit({"total": {**total}, "window": {**counted}})
    ):
        return {"kind": "within"}
    if can_ask:
        return {
            "ask": create_session_limit_continuation_request(
                session_id=session["sessionId"],
                turn_sequence=turn_sequence,
                window_index=0 if started is None else started.get("index", 0),
            ),
            "kind": "ask",
        }
    return {
        "code": "SESSION_USAGE_LIMIT_REACHED",
        "details": {"total": to_json_usage(total), "window": to_json_usage(counted)},
        "kind": "fail",
        "message": "The session reached its usage limit.",
    }
