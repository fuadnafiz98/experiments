"""Port of ``harness/hitl/index.ts`` (upstream-eve/packages/eve/src).

The exports load lazily (PEP 562 ``__getattr__``): the session machine imports
``harness.hitl.requests`` and friends while the approval modules import the session machine, so
loading them all with the package would be circular.
"""

from __future__ import annotations

import importlib
from collections.abc import Mapping
from typing import Any

_EXPORTS: dict[str, str] = {
    "RunnableCall": "approvals",
    "admit_answers": "approvals",
    "approval_memory": "approvals",
    "ask_approvals": "approvals",
    "ask_rechecked_approvals": "approvals",
    "dispatch": "approvals",
    "open_deferred_approvals": "approvals",
    "response_policy_request_ids": "approvals",
    "settle_approvals": "approvals",
    "withdraw_unavailable": "approvals",
    "clear_queued_input": "input_queue",
    "queue_input": "input_queue",
    "open_limit": "limits",
    "request_limit": "limits",
    "settle_limit": "limits",
    "require_sign_in": "sign_in_requests",
    "withdraw_sign_ins": "sign_in_requests",
    "DEFAULT_SESSION_USAGE_LIMIT": "budget",
    "SessionUsageLimitCheck": "budget",
    "check_session_usage_limit": "budget",
    "stale_answers_policy": "default_intake",
    "text_answers_policy": "default_intake",
    "ResolvedStepInput": "delivery",
    "compact_input": "delivery",
    "is_empty_input": "delivery",
    "resolve_text_input": "delivery",
    "resolve_typed_approval": "delivery",
    "turn_input_only": "delivery",
    "typed_response_id": "delivery",
    "without_history": "delivery",
    "without_responses": "delivery",
    "without_turn_input": "delivery",
    "read_hitl_state": "requests",
    "holds_hitl_requests": "requests",
    "PendingResponder": "responders",
    "check_responders": "responders",
    "weigh_responders": "responders",
}

__all__ = [*sorted(_EXPORTS), "take_deferred_message"]


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value


def take_deferred_message[T: Mapping[str, Any]](session: T) -> dict[str, Any]:
    """Returns ``{"session"}``, plus ``"message"`` when the queued input held one."""
    from eve_python.harness.hitl.delivery import is_empty_input
    from eve_python.harness.session_machine.commit import save_transition, transition
    from eve_python.harness.session_machine.state import read_turn_state

    full = read_turn_state(session.get("state"))
    queued = full.get("queued")
    turn = {key: value for key, value in full.items() if key != "queued"}
    if queued is None or queued.get("message") is None:
        return {"session": session}
    rest = {key: value for key, value in queued.items() if key != "message"}
    return {
        "message": queued["message"],
        "session": save_transition(
            session,
            transition(events=[], turn=turn if is_empty_input(rest) else {**turn, "queued": rest}),
        ),
    }
