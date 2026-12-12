"""Port of ``upstream-eve/packages/eve/src/kernel/relay.test.ts``."""

from typing import Any

from eve_python.kernel.relay import (
    has_deliverable_parent_content,
    is_stale_relayed_or_budget_answer,
    matches_relayed_mirror,
    resolve_relay_subject_call_id,
    stale_relayed_answer_reason,
)
from eve_python.protocol.events.checker import create_stream_checker
from eve_python.protocol.projection.fold import empty_session_view, fold_lines
from eve_python.protocol.projection.tables import SessionView

AT = "2026-01-01T00:00:00.000Z"


def call_row(**overrides: Any) -> dict[str, Any]:
    return {
        "capability": {"kind": "agent", "name": "helper"},
        "introducedAt": 1,
        "owner": {"runId": "run_0"},
        "startedAt": AT,
        **overrides,
    }


def task_row(**overrides: Any) -> dict[str, Any]:
    return {"introducedAt": 2, "kind": "agent", "name": "helper", "startedAt": AT, **overrides}


def child_row(**overrides: Any) -> dict[str, Any]:
    return {
        "introducedAt": 2,
        "name": "helper",
        "startedAt": AT,
        "stream": f"/s/{overrides['sessionId']}",
        **overrides,
    }


def tables(**overrides: Any) -> SessionView:
    out: Any = {**empty_session_view(), **overrides}
    return out  # type: ignore[no-any-return]


# describe("resolveRelaySubjectCallId")


def test_returns_the_payload_call_id_when_that_call_is_still_running() -> None:
    view = tables(calls={"call_one": call_row(callId="call_one", status="running")})
    assert (
        resolve_relay_subject_call_id(view, {"callId": "call_one", "childSessionId": "child-1"})
        == "call_one"
    )


def test_rebinds_a_stale_call_id_to_the_newer_call_that_resumed_the_child_in_a_later_turn_7247() -> (  # noqa: E501
    None
):
    view = tables(
        calls={
            "call_two": call_row(
                callId="call_two",
                introducedAt=10,
                owner={"runId": "run_1"},
                status="running",
                taskId="task-1",
            )
        },
        children={
            "child-1": child_row(
                deliveries=[{"callId": "call_two", "deliveryId": "del_2"}],
                owner={"taskId": "task-1"},
                sessionId="child-1",
            )
        },
        tasks={
            "task-1": task_row(startedBy={"callId": "call_one"}, status="running", taskId="task-1")
        },
    )
    assert (
        resolve_relay_subject_call_id(view, {"callId": "call_one", "childSessionId": "child-1"})
        == "call_two"
    )


def test_rebinds_via_task_id_even_when_child_deliveries_is_absent() -> None:
    view = tables(
        calls={
            "call_one": call_row(
                callId="call_one", introducedAt=1, status="settled", taskId="task-1"
            ),
            "call_two": call_row(
                callId="call_two",
                introducedAt=10,
                owner={"runId": "run_1"},
                status="settled",
                taskId="task-1",
            ),
        },
        tasks={
            "task-1": task_row(startedBy={"callId": "call_one"}, status="running", taskId="task-1")
        },
    )
    assert (
        resolve_relay_subject_call_id(view, {"callId": "call_one", "childSessionId": "child-1"})
        == "call_two"
    )


def test_returns_undefined_once_the_call_is_settled_and_no_task_is_running() -> None:
    view = tables(calls={"call_one": call_row(callId="call_one", status="settled")})
    assert (
        resolve_relay_subject_call_id(view, {"callId": "call_one", "childSessionId": "child-1"})
        is None
    )


def test_satisfies_create_stream_checker_introduce_before_reference_across_a_resumed_multi_turn_task() -> (  # noqa: E501
    None
):
    history: list[dict[str, Any]] = [
        {
            "at": AT,
            "facts": [
                {"data": {}, "type": "session.started"},
                {"data": {"deliveryId": "d_0"}, "type": "delivery.admitted"},
            ],
        },
        {
            "at": AT,
            "facts": [
                {
                    "data": {"cause": {"deliveryId": "d_0"}, "follows": None, "turnId": "turn_0"},
                    "scope": {"turnId": "turn_0"},
                    "type": "turn.started",
                },
                {
                    "data": {"owner": {"turnId": "turn_0"}, "runId": "run_0"},
                    "scope": {"runId": "run_0", "turnId": "turn_0"},
                    "type": "model.requested",
                },
                {
                    "data": {"attempt": 1, "modelId": "test", "runId": "run_0"},
                    "scope": {"runId": "run_0", "turnId": "turn_0"},
                    "type": "model.started",
                },
                {
                    "data": {
                        "callId": "call_one",
                        "capability": {"kind": "agent", "name": "helper"},
                        "owner": {"runId": "run_0"},
                    },
                    "scope": {"runId": "run_0", "turnId": "turn_0"},
                    "type": "call.requested",
                },
                {
                    "data": {
                        "kind": "agent",
                        "name": "helper",
                        "startedBy": {"callId": "call_one"},
                        "taskId": "task_1",
                    },
                    "scope": {"turnId": "turn_0"},
                    "type": "task.started",
                },
                {
                    "data": {"callId": "call_one", "taskId": "task_1"},
                    "scope": {"turnId": "turn_0"},
                    "type": "call.started",
                },
                {
                    "data": {
                        "name": "helper",
                        "owner": {"taskId": "task_1"},
                        "sessionId": "child-1",
                        "stream": "/s/child-1",
                    },
                    "scope": {"turnId": "turn_0"},
                    "type": "child.opened",
                },
                {
                    "data": {"callId": "call_one", "outcome": "completed", "output": {}},
                    "scope": {"turnId": "turn_0"},
                    "type": "call.settled",
                },
                {
                    "data": {"outcome": "completed", "runId": "run_0"},
                    "scope": {"runId": "run_0", "turnId": "turn_0"},
                    "type": "model.settled",
                },
                {
                    "data": {"outcome": "completed", "turnId": "turn_0"},
                    "scope": {"turnId": "turn_0"},
                    "type": "turn.settled",
                },
            ],
        },
        {
            "at": AT,
            "facts": [
                {"data": {"deliveryId": "d_1"}, "type": "delivery.admitted"},
                {
                    "data": {
                        "cause": {"deliveryId": "d_1"},
                        "follows": "turn_0",
                        "turnId": "turn_1",
                    },
                    "scope": {"turnId": "turn_1"},
                    "type": "turn.started",
                },
                {
                    "data": {"owner": {"turnId": "turn_1"}, "runId": "run_1"},
                    "scope": {"runId": "run_1", "turnId": "turn_1"},
                    "type": "model.requested",
                },
                {
                    "data": {"attempt": 1, "modelId": "test", "runId": "run_1"},
                    "scope": {"runId": "run_1", "turnId": "turn_1"},
                    "type": "model.started",
                },
                {
                    "data": {
                        "callId": "call_two",
                        "capability": {"kind": "agent", "name": "helper"},
                        "owner": {"runId": "run_1"},
                    },
                    "scope": {"runId": "run_1", "turnId": "turn_1"},
                    "type": "call.requested",
                },
                {
                    "data": {"callId": "call_two", "taskId": "task_1"},
                    "scope": {"turnId": "turn_1"},
                    "type": "call.started",
                },
                {
                    "data": {
                        "callId": "call_two",
                        "childDeliveryId": "cd_2",
                        "sessionId": "child-1",
                    },
                    "scope": {"turnId": "turn_1"},
                    "type": "child.sent",
                },
            ],
        },
    ]

    folded = empty_session_view()
    fold_lines(folded, history, 0, retention="operational")
    subject_call_id = resolve_relay_subject_call_id(
        folded, {"callId": "call_one", "childSessionId": "child-1"}
    )
    assert subject_call_id == "call_two"

    assert (
        resolve_relay_subject_call_id(
            folded, {"callId": "call_unrelated", "childSessionId": "child-1"}
        )
        is None
    )

    relayed_line: dict[str, Any] = {
        "at": AT,
        "facts": [
            {
                "data": {
                    "interactionId": "budget_1",
                    "origin": {"interactionId": "budget_1", "sessionId": "child-1"},
                    "request": {"kind": "budget", "prompt": "Continue?"},
                    "subject": {"callId": subject_call_id},
                },
                "scope": {"turnId": "turn_1"},
                "type": "interaction.opened",
            }
        ],
    }

    checker = create_stream_checker()
    violations = [
        v for i, line in enumerate([*history, relayed_line]) for v in checker.check(line, i)
    ]
    assert violations == []

    fold_lines(folded, [relayed_line], len(history), retention="operational")
    mirror = folded["interactions"]["budget_1"]
    assert (
        matches_relayed_mirror(folded, mirror, {"callId": "call_one", "childSessionId": "child-1"})
        is True
    )

    fold_lines(
        folded,
        [
            {
                "at": AT,
                "facts": [
                    {
                        "data": {
                            "callId": "call_three",
                            "capability": {"kind": "agent", "name": "helper"},
                            "owner": {"runId": "run_1"},
                        },
                        "scope": {"runId": "run_1", "turnId": "turn_1"},
                        "type": "call.requested",
                    },
                    {
                        "data": {"callId": "call_three", "taskId": "task_1"},
                        "scope": {"turnId": "turn_1"},
                        "type": "call.started",
                    },
                    {
                        "data": {
                            "callId": "call_three",
                            "childDeliveryId": "cd_3",
                            "sessionId": "child-1",
                        },
                        "scope": {"turnId": "turn_1"},
                        "type": "child.sent",
                    },
                    {
                        "data": {"callId": "call_two", "outcome": "completed"},
                        "scope": {"turnId": "turn_1"},
                        "type": "call.settled",
                    },
                    {
                        "data": {"outcome": "completed", "taskId": "task_1"},
                        "scope": {"turnId": "turn_1"},
                        "type": "task.ended",
                    },
                ],
            }
        ],
        len(history) + 1,
        retention="operational",
    )
    assert (
        matches_relayed_mirror(folded, mirror, {"callId": "call_one", "childSessionId": "child-1"})
        is True
    )
    assert (
        matches_relayed_mirror(
            folded, mirror, {"callId": "call_unrelated", "childSessionId": "child-1"}
        )
        is False
    )


def test_keeps_mirroring_on_task_started_by_call_id_when_a_running_task_s_starting_call_was_pruned_under_operational_retention() -> (  # noqa: E501
    None
):
    view = tables(
        tasks={
            "task_1": {
                "introducedAt": 1,
                "kind": "agent",
                "name": "helper",
                "startedAt": AT,
                "startedBy": {"callId": "call_pruned"},
                "status": "running",
                "taskId": "task_1",
            }
        }
    )
    assert (
        resolve_relay_subject_call_id(view, {"callId": "call_pruned", "childSessionId": "child-1"})
        == "call_pruned"
    )


def test_identifies_stale_relayed_budget_answers_and_refuses_metadata_only_channel_payloads_like_slack_state() -> (  # noqa: E501
    None
):
    open_session = tables(
        interactions={
            "budget_settled": {
                "interactionId": "budget_settled",
                "introducedAt": 1,
                "request": {"kind": "budget", "prompt": "Continue?"},
                "startedAt": AT,
                "status": "settled",
                "subject": {"turnId": "turn_0"},
            },
            "relayed_open": {
                "interactionId": "relayed_open",
                "introducedAt": 2,
                "origin": {"interactionId": "child_1", "sessionId": "child"},
                "request": {"kind": "approval", "prompt": "Approve?"},
                "startedAt": AT,
                "status": "open",
                "subject": {"callId": "call_1"},
            },
            "relayed_settled": {
                "interactionId": "relayed_settled",
                "introducedAt": 3,
                "origin": {"interactionId": "child_2", "sessionId": "child"},
                "request": {"kind": "budget", "prompt": "Continue child?"},
                "startedAt": AT,
                "status": "settled",
                "subject": {"callId": "call_1"},
            },
            "workflow_question_settled": {
                "interactionId": "workflow_question_settled",
                "introducedAt": 4,
                "origin": {"interactionId": "ask_1", "sessionId": "wrun_1"},
                "request": {"kind": "question", "prompt": "Which day?"},
                "startedAt": AT,
                "status": "settled",
                "subject": {"callId": "call_2"},
            },
        },
        session={"status": "open", "turnCount": 1},
    )

    assert is_stale_relayed_or_budget_answer(open_session, "budget_settled") is True
    assert is_stale_relayed_or_budget_answer(open_session, "relayed_settled") is True
    assert is_stale_relayed_or_budget_answer(open_session, "workflow_question_settled") is False
    assert is_stale_relayed_or_budget_answer(open_session, "s1:limit:usage:1000") is True
    assert is_stale_relayed_or_budget_answer(open_session, "relayed_open") is False
    assert is_stale_relayed_or_budget_answer(tables(), "s1:limit:usage:1000") is False

    assert (
        stale_relayed_answer_reason(["budget_settled"], open_session)
        == 'Interaction "budget_settled" is already settled.'
    )
    assert (
        stale_relayed_answer_reason(["s1:limit:usage:1000"], open_session)
        == 'Interaction "s1:limit:usage:1000" is no longer open.'
    )

    assert has_deliverable_parent_content(None) is False
    assert has_deliverable_parent_content({"state": {"slackUser": "U1"}}) is False
    assert has_deliverable_parent_content({"message": "hello"}) is True
    assert has_deliverable_parent_content({"answers": [{}]}) is True
