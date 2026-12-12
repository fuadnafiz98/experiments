"""Port of ``harness/hitl/budget-request.test.ts``."""

from __future__ import annotations

import pytest

from eve_python.harness.hitl.budget_request import (
    create_session_limit_continuation_request,
    is_session_limit_continuation_request_id,
    limit_decision,
)
from eve_python.testing.matchers import match_object


def test_keeps_the_prompt_stable_within_a_turn_and_window_but_changes_it_for_either_boundary() -> (
    None
):
    args = {"session_id": "alice", "turn_sequence": 2, "window_index": 3}
    ask = create_session_limit_continuation_request(**args)  # type: ignore[arg-type]
    assert ask == create_session_limit_continuation_request(**args)  # type: ignore[arg-type]
    assert ask["interactionId"] == "alice:2:limit:usage:3"
    match_object(
        ask["request"],
        {"kind": "budget", "allowFreeform": False, "options": [{"id": "approve"}, {"id": "deny"}]},
    )
    assert (
        create_session_limit_continuation_request(**{**args, "window_index": 4})["interactionId"]  # type: ignore[arg-type]
        != ask["interactionId"]
    )
    assert (
        create_session_limit_continuation_request(**{**args, "turn_sequence": 3})["interactionId"]  # type: ignore[arg-type]
        != ask["interactionId"]
    )


@pytest.mark.parametrize(
    ("id", "expected"),
    [
        ("alice:2:limit:usage:3", True),
        ("alice:2:limit:input:12", True),
        ("alice:2:limit:token-cost:1.5", True),
        ("alice:2:limit:usage:", False),
        ("approval-1", False),
    ],
)
def test_recognizes_the_budget_response_marker(id: str, expected: bool) -> None:
    assert is_session_limit_continuation_request_id(id) is expected


def test_grants_on_approve_declines_on_deny_and_leaves_other_responses_unanswered() -> None:
    assert limit_decision({"optionId": "approve"}) == {"granted": True}
    assert limit_decision({"optionId": "deny"}) == {"granted": False}
    assert limit_decision({"text": "sure"}) is None
