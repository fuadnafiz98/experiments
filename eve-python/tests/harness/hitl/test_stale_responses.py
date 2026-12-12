"""Port of ``harness/hitl/stale-responses.test.ts``."""

from __future__ import annotations

from typing import Any

from eve_python.harness.hitl.stale_responses import (
    convert_stale_responses_to_user_message,
    drop_stale_session_limit_continuation_responses,
)
from eve_python.testing.session_machine import tables_of

known_approval = tables_of(
    [  # type: ignore[list-item]
        {"data": {}, "type": "session.started"},
        {
            "data": {"cause": {"deliveryId": "d0"}, "follows": None, "turnId": "turn_0"},
            "type": "turn.started",
        },
        {
            "data": {"owner": {"turnId": "turn_0"}, "runId": "run_0"},
            "scope": {"turnId": "turn_0"},
            "type": "model.requested",
        },
        {
            "data": {
                "callId": "call-1",
                "capability": {"kind": "tool", "name": "bash"},
                "input": {"command": "deploy --force"},
                "owner": {"runId": "run_0"},
            },
            "scope": {"turnId": "turn_0"},
            "type": "call.requested",
        },
        {
            "data": {
                "interactionId": "approval-1",
                "request": {
                    "kind": "approval",
                    "options": [
                        {"id": "approve", "label": "Approve"},
                        {"id": "cancel", "label": "Cancel"},
                    ],
                    "prompt": "Approve tool call: bash",
                },
                "subject": {"callId": "call-1"},
            },
            "scope": {"turnId": "turn_0"},
            "type": "interaction.opened",
        },
    ]
)


def _submitted(interaction_id: str, option_id: str) -> dict[str, Any]:
    return {
        "deliveryId": "delivery-1",
        "interactionId": interaction_id,
        "optionId": option_id,
        "responseId": f"response-{interaction_id}",
    }


unknown = tables_of([])


def _converted(result: Any) -> dict[str, Any]:
    assert result["kind"] == "converted", "Expected the stale response to be converted."
    step_input: dict[str, Any] = result["stepInput"]
    return step_input


def test_converts_a_stale_approval_into_a_non_authorizing_user_message() -> None:
    result = convert_stale_responses_to_user_message(
        view=known_approval,  # type: ignore[arg-type]
        pending_request_ids=set(),
        step_input={"answers": [_submitted("approval-1", "approve")]},
    )
    step_input = _converted(result)
    assert result["displayMessage"] == "Approve"
    assert "answers" not in step_input
    assert '"prompt": "Approve tool call: bash"' in step_input["message"]
    assert '"toolName": "bash"' in step_input["message"]
    assert '"label": "Approve"' in step_input["message"]
    assert "This does not authorize an earlier action" in step_input["message"]


def test_converts_an_attributed_stale_approval_using_its_option_label() -> None:
    result = convert_stale_responses_to_user_message(
        view=known_approval,  # type: ignore[arg-type]
        pending_request_ids=set(),
        step_input={
            "answers": [
                {
                    **_submitted("approval-1", "approve"),
                    "responder": {
                        "attributes": {},
                        "authenticator": "test",
                        "principalId": "user-1",
                        "principalType": "user",
                    },
                }
            ]
        },
    )
    step_input = _converted(result)
    assert result["displayMessage"] == "Approve"
    assert "answers" not in step_input
    assert '"requestType": "approval"' in step_input["message"]


def test_keeps_responses_for_pending_requests_structured_while_converting_stale_ones() -> None:
    result = convert_stale_responses_to_user_message(
        view=unknown,  # type: ignore[arg-type]
        pending_request_ids={"question-2"},
        step_input={
            "answers": [_submitted("question-2", "alpha"), _submitted("question-1", "candidate")]
        },
    )
    step_input = _converted(result)
    assert step_input["answers"] == [_submitted("question-2", "alpha")]
    assert "question-1" in step_input["message"]
    assert "question-2" not in step_input["message"]


def test_keeps_the_non_authorization_notice_when_request_metadata_is_missing() -> None:
    result = convert_stale_responses_to_user_message(
        view=unknown,  # type: ignore[arg-type]
        pending_request_ids=set(),
        step_input={"answers": [_submitted("approval-gone", "approve")]},
    )
    step_input = _converted(result)
    assert result["displayMessage"] == "approve"
    assert "approval-gone" in step_input["message"]
    assert "This does not authorize an earlier action" in step_input["message"]


def test_returns_unchanged_when_every_response_matches_the_pending_batch() -> None:
    step_input = {"answers": [_submitted("approval-1", "approve")]}
    result = convert_stale_responses_to_user_message(
        view=known_approval,  # type: ignore[arg-type]
        pending_request_ids={"approval-1"},
        step_input=step_input,
    )
    assert result["kind"] == "unchanged"
    # TS checks identity (`toBe`); the Python port returns an equal copy.
    assert result.get("stepInput") == step_input


def test_drops_a_stale_session_limit_continuation_answer_and_keeps_the_rest_of_the_input() -> None:
    step_input = drop_stale_session_limit_continuation_responses(
        pending_request_ids=set(),
        step_input={
            "answers": [_submitted("sess-1:0:limit:input:12", "deny")],
            "message": "also do this",
        },
    )
    assert step_input is not None
    assert "answers" not in step_input
    assert step_input["message"] == "also do this"


def test_keeps_pending_and_non_continuation_responses_while_dropping_stale_continuation_answers() -> (  # noqa: E501
    None
):
    step_input = drop_stale_session_limit_continuation_responses(
        pending_request_ids={"question-1", "sess-1:0:limit:input:20"},
        step_input={
            "answers": [
                _submitted("question-1", "candidate"),
                _submitted("sess-1:0:limit:input:12", "approve"),
                _submitted("sess-1:0:limit:input:20", "deny"),
            ]
        },
    )
    assert step_input is not None
    assert step_input["answers"] == [
        _submitted("question-1", "candidate"),
        _submitted("sess-1:0:limit:input:20", "deny"),
    ]


def test_returns_the_input_unchanged_when_nothing_is_dropped() -> None:
    step_input = {"answers": [_submitted("question-1", "candidate")]}
    # TS checks identity (`toBe`); the Python port returns an equal copy.
    assert (
        drop_stale_session_limit_continuation_responses(
            pending_request_ids=set(), step_input=step_input
        )
        == step_input
    )


def test_converts_remaining_stale_responses_after_the_drop_pass() -> None:
    pending_request_ids: set[str] = set()
    step_input = drop_stale_session_limit_continuation_responses(
        pending_request_ids=pending_request_ids,
        step_input={
            "answers": [
                _submitted("question-1", "candidate"),
                _submitted("sess-1:0:limit:input:12", "deny"),
            ]
        },
    )
    result = convert_stale_responses_to_user_message(
        view=unknown,  # type: ignore[arg-type]
        pending_request_ids=pending_request_ids,
        step_input=step_input,
    )
    converted = _converted(result)
    assert "answers" not in converted
    assert "question-1" in converted["message"]
    assert "limit:input" not in converted["message"]
