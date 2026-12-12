"""Approval definitions shared by authored tools and connections.

Port of ``approval/definition.ts`` (upstream-eve/packages/eve/src).

An approval is a policy function or an ``ApprovalConfiguration``. A policy receives an approval
context dict with eve's keys (``session``, ``getSandbox``, ``abortSignal``, ``callId``,
``toolInput``, ``toolName``, ``toolAnnotations``) and returns an ``ApprovalStatus`` (``None``, a
bool, a status string, or ``{"type", "reason"?}``), or an awaitable of one. A response policy
receives ``{"auth", "request", "response", "session"}`` and returns ``{"status": "allowed"}`` or
``{"status": "rejected", "reason"}``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Protocol

type ApprovalStatus = Any
type ApprovalContext = dict[str, Any]
type ApprovalPolicy = Callable[[ApprovalContext], ApprovalStatus | Awaitable[ApprovalStatus]]
type ApprovalPrompt = Callable[[dict[str, Any]], str]
type ApprovalResponseContext = dict[str, Any]
type ApprovalResponseDecision = dict[str, Any]
type ApprovalResponsePolicy = Callable[
    [ApprovalResponseContext], ApprovalResponseDecision | Awaitable[ApprovalResponseDecision]
]


class ApprovalResponseAuth(Protocol):
    async def get_token(self, provider: Any, options: Any = None) -> Any: ...
    def require_auth(self, provider: Any, options: Any = None) -> Any: ...


@dataclass(frozen=True)
class ApprovalConfiguration:
    """Approval definition with request- and response-time policy."""

    request: ApprovalPolicy
    prompt: ApprovalPrompt | None = None
    response: ApprovalResponsePolicy | None = None


type Approval = ApprovalPolicy | ApprovalConfiguration


def is_approval_configuration(approval: Any) -> bool:
    """``typeof approval !== "function"`` for a defined approval."""
    return isinstance(approval, ApprovalConfiguration)


def resolve_approval_policy(approval: Approval) -> ApprovalPolicy:
    return approval.request if isinstance(approval, ApprovalConfiguration) else approval
