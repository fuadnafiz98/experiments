"""The usage-limit continuation prompt.

Port of ``harness/hitl/budget-request.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, TypedDict

from eve_python.kernel.admission import is_session_limit_continuation_request_id
from eve_python.shared.input import APPROVE_OPTION_ID, DENY_OPTION_ID
from eve_python.shared.json import JsonObject

__all__ = [
    "LimitAsk",
    "create_session_limit_continuation_request",
    "is_session_limit_continuation_request_id",
    "limit_decision",
    "to_json_usage",
]


class LimitAsk(TypedDict):
    interactionId: str
    request: dict[str, Any]


def create_session_limit_continuation_request(
    *, session_id: str, turn_sequence: int, window_index: int
) -> LimitAsk:
    return {
        "interactionId": f"{session_id}:{turn_sequence}:limit:usage:{window_index}",
        "request": {
            "allowFreeform": False,
            "display": "confirmation",
            "kind": "budget",
            "options": [
                {
                    "description": "Start a new usage window",
                    "id": APPROVE_OPTION_ID,
                    "label": "Approve",
                    "style": "primary",
                },
                {
                    "description": "Stop now",
                    "id": DENY_OPTION_ID,
                    "label": "Stop",
                    "style": "danger",
                },
            ],
            "prompt": "This session has hit its usage limit. This is a guardrail against "
            "defective long-running sessions. If session activity looks fine, just approve to "
            "keep going.",
        },
    }


def to_json_usage(usage: Mapping[str, Any]) -> JsonObject:
    tokens = {key: value for key, value in usage.items() if key != "costUsd"}
    if usage.get("costUsd") is None:
        return tokens
    return {**tokens, "costUsd": usage["costUsd"]}


def limit_decision(answer: Mapping[str, Any]) -> dict[str, bool] | None:
    if answer.get("optionId") == APPROVE_OPTION_ID:
        return {"granted": True}
    if answer.get("optionId") == DENY_OPTION_ID:
        return {"granted": False}
    return None
