"""Normalizing what an approval policy returns into a decision.

Port of ``approval/status.ts`` (upstream-eve/packages/eve/src). A status is ``None`` (TS
``undefined``), a bool, a type string, or a dict ``{"type", "reason"?}``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NotRequired, TypedDict

from eve_python.shared.missing import MISSING

_TYPES = ("not-applicable", "approved", "denied", "user-approval")


def normalize_approval_status(value: Any) -> Any:
    if value is None or value is MISSING:
        return None
    if value is False:
        return "not-applicable"
    if value is True:
        return "user-approval"
    type = value.get("type", MISSING) if isinstance(value, Mapping) else value
    if type not in _TYPES:
        raise ValueError(
            "An approval policy must return an approval status, a boolean, or undefined."
        )
    if not isinstance(value, Mapping):
        return type
    reason = value.get("reason", MISSING)
    if reason is not MISSING and (
        not isinstance(reason, str) or type not in ("approved", "denied")
    ):
        raise ValueError("Only approved and denied approval statuses accept a string reason.")
    if type in ("approved", "denied"):
        return {"type": type} if reason is MISSING else {"type": type, "reason": reason}
    return {"type": type}


class ApprovalDecision(TypedDict):
    denied: bool
    callerOnly: NotRequired[bool]
    remember: NotRequired[dict[str, Any]]
    clearedBy: NotRequired[dict[str, Any]]
    awaitsPerson: NotRequired[bool]
    reason: NotRequired[str]


def approval_decision(value: Any) -> ApprovalDecision:
    status = normalize_approval_status(value)
    type = status["type"] if isinstance(status, dict) else status
    reason = status.get("reason") if isinstance(status, dict) else None
    if type == "user-approval":
        return {"denied": False, "awaitsPerson": True}
    if type == "denied":
        return {"denied": True} if reason is None else {"denied": True, "reason": reason}
    if type == "approved":
        return {"denied": False, "clearedBy": {"policy": "approval"}}
    return {"denied": False}
