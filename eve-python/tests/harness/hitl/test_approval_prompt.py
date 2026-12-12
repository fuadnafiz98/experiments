"""Port of ``harness/hitl/approval-prompt.test.ts``."""

from __future__ import annotations

from typing import Any

from eve_python.harness.hitl.approval_prompt import render_pending_approvals_instruction


def _request(interaction_id: str, tool_name: str, input: Any) -> dict[str, Any]:
    return {
        "call": {"callId": f"{interaction_id}-call", "input": input, "toolName": tool_name},
        "interactionId": interaction_id,
        "request": {"kind": "approval", "prompt": interaction_id},
    }


def test_projects_approval_identity_as_trusted_runtime_guidance_without_tool_input() -> None:
    content = render_pending_approvals_instruction(
        [_request("approval-1", "bash", {"secret": "do-not-project"})]
    )
    assert content is not None
    assert "Trusted eve runtime state" in content
    assert '{"requestId":"approval-1","toolName":"bash"}' in content
    assert "latest user message" in content
    assert "supersede" in content
    assert "do-not-project" not in content


def test_omits_the_notice_when_no_approval_is_pending() -> None:
    assert render_pending_approvals_instruction([]) is None
