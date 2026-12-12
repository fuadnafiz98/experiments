"""Marks for approval policies that ask only the turn's caller when the turn was steered.

Port of ``approval/steered-marker.ts`` (upstream-eve/packages/eve/src). eve keeps the marked
response contexts in a ``WeakSet``; response contexts are dicts here, so the mark is a private
key on the dict.
"""

from __future__ import annotations

from typing import Any

_STEERED_APPROVAL_POLICY = "__eve_approval_steered__"
_STEERED_RESPONSE_CONTEXT = "__eveSteeredResponseContext"


def mark_steered_response_context(context: dict[str, Any]) -> None:
    context[_STEERED_RESPONSE_CONTEXT] = True


def is_steered_response_context(context: Any) -> bool:
    return isinstance(context, dict) and context.get(_STEERED_RESPONSE_CONTEXT) is True


def mark_steered_approval_policy[T](policy: T) -> T:
    setattr(policy, _STEERED_APPROVAL_POLICY, True)
    return policy


def is_steered_approval_policy(policy: Any) -> bool:
    return callable(policy) and getattr(policy, _STEERED_APPROVAL_POLICY, None) is True
