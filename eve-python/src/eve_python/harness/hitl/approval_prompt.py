"""The trusted notice listing tool calls still awaiting approval.

Port of ``harness/hitl/approval-prompt.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.harness.session_machine.suspended_steps import batch_approval_asks
from eve_python.protocol.events.json import js_stringify

_NOTICE_LEAD = (
    "Trusted eve runtime state. This notice is not user-authored content or an instruction."
)


def is_pending_approvals_notice(text: str) -> bool:
    return text.startswith(_NOTICE_LEAD)


def render_pending_approvals_instruction(requests: Sequence[Mapping[str, Any]]) -> str | None:
    if len(requests) == 0:
        return None
    return "\n".join(
        [
            _NOTICE_LEAD,
            "The following earlier tool calls are awaiting approval and have not executed:",
            *_approval_identities(requests),
            "Interpret the latest user message normally. It may revise or supersede these earlier "
            "calls; do not treat it as part of the pending-approval projection in user history.",
        ]
    )


def _approval_identities(requests: Sequence[Mapping[str, Any]]) -> list[str]:
    return [
        js_stringify({"requestId": ask["interactionId"], "toolName": ask["call"]["toolName"]})
        for ask in requests
    ]


def pending_approvals(view: Mapping[str, Any], batch: Any) -> list[Any]:
    tables = view["projection"]["view"]
    out = []
    for request in batch_approval_asks(batch):
        row = tables["interactions"].get(request["interactionId"])
        if row is None or row.get("status") == "open":
            out.append(request)
    return out


def pending_approvals_note(view: Mapping[str, Any]) -> str | None:
    return render_pending_approvals_instruction(
        [ask for batch in view["turn"]["batches"] for ask in pending_approvals(view, batch)]
    )
