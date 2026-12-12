"""Port of ``harness/session-machine/commit.test.ts``."""

from collections.abc import Sequence
from typing import Any

from eve_python.harness.hitl.requests import read_hitl_state, write_hitl_state
from eve_python.harness.session_machine.commit import drop_closed_records, session_view
from eve_python.protocol.projection import SessionProjection
from eve_python.protocol.projection.fold import empty_session_view, fold_lines

challenge: Any = {
    "attemptId": "attempt-1",
    "challenge": {"instructions": "Sign in to GitHub."},
    "hookUrl": "https://example.com/attempt-1",
    "name": "github",
    "principal": {"id": "alice", "type": "user"},
}


def test_waits_on_no_sign_in_whose_interaction_closed_as_when_its_call_settled_without_it() -> None:
    scope = {"runId": "run_0", "turnId": "turn_0"}
    opened: list[dict[str, Any]] = [
        {"data": {}, "type": "session.started"},
        {"data": {"deliveryId": "d_0"}, "type": "delivery.admitted"},
        {
            "data": {"cause": {"deliveryId": "d_0"}, "follows": None, "turnId": "turn_0"},
            "scope": scope,
            "type": "turn.started",
        },
        {
            "data": {"owner": {"turnId": "turn_0"}, "runId": "run_0"},
            "scope": scope,
            "type": "model.requested",
        },
        {
            "data": {
                "callId": "call_1",
                "capability": {"kind": "tool", "name": "gate"},
                "input": {},
                "owner": {"runId": "run_0"},
            },
            "scope": scope,
            "type": "call.requested",
        },
        {
            "data": {
                "interactionId": "attempt-1",
                "request": {"kind": "sign-in", "prompt": "Sign in.", "signIn": {"name": "github"}},
                "subject": {"callId": "call_1"},
            },
            "type": "interaction.opened",
        },
    ]
    state = write_hitl_state({"state": None}, {"signIns": [challenge]})["state"]

    def projection(lines: Sequence[Sequence[dict[str, Any]]]) -> SessionProjection:
        view = empty_session_view()
        stored = [{"at": "2026-10-10T00:00:00.000Z", "facts": list(facts)} for facts in lines]
        fold_lines(view, stored, 0)
        return {"counters": {"changes": 0, "runs": 1}, "view": view}

    open = projection([opened])
    assert [entry["attemptId"] for entry in session_view(open, state)["signIns"]] == ["attempt-1"]

    closed = projection(
        [
            opened,
            [
                {
                    "data": {"interactionId": "attempt-1", "outcome": "interrupted"},
                    "type": "interaction.settled",
                }
            ],
        ]
    )
    assert session_view(closed, state)["signIns"] == []


def test_keeps_a_relay_answerable_until_its_asker_settles_the_interaction() -> None:
    view = empty_session_view()
    at = "2026-10-10T00:00:00.000Z"
    fold_lines(
        view,
        [
            {
                "at": at,
                "facts": [
                    {"type": "session.started", "data": {}},
                    {"type": "delivery.admitted", "data": {"deliveryId": "initial"}},
                    {
                        "type": "turn.started",
                        "data": {
                            "turnId": "turn_0",
                            "follows": None,
                            "cause": {"deliveryId": "initial"},
                        },
                    },
                    {
                        "type": "interaction.opened",
                        "data": {
                            "interactionId": "approval",
                            "subject": {"turnId": "turn_0"},
                            "origin": {"sessionId": "child", "interactionId": "approval"},
                            "request": {"kind": "approval", "prompt": "Continue?"},
                        },
                    },
                    {"type": "delivery.admitted", "data": {"deliveryId": "answer"}},
                    {
                        "type": "response.submitted",
                        "data": {
                            "deliveryId": "answer",
                            "interactionId": "approval",
                            "responseId": "response",
                            "value": {"optionId": "approve"},
                        },
                    },
                    {"type": "response.admitted", "data": {"responseId": "response"}},
                ],
            }
        ],
        0,
    )
    session = write_hitl_state(
        {
            "compaction": {},
            "continuationToken": "parent",
            "sessionId": "session-1",
            "state": None,
        },
        {"relays": {"approval": {"childContinuationToken": "child"}}},
    )
    projection: SessionProjection = {"counters": {"changes": 0, "runs": 0}, "view": view}
    pending = drop_closed_records(session, projection)
    assert read_hitl_state(pending.get("state"))["relays"].get("approval") == {
        "childContinuationToken": "child"
    }
    fold_lines(
        view,
        [
            {
                "at": at,
                "facts": [
                    {
                        "type": "interaction.settled",
                        "data": {"interactionId": "approval", "outcome": "accepted"},
                    }
                ],
            }
        ],
        1,
    )
    assert (
        len(read_hitl_state(drop_closed_records(pending, projection).get("state"))["relays"]) == 0
    )
