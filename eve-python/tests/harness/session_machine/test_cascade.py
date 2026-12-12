"""Port of ``harness/session-machine/cascade.test.ts``."""

from typing import Any

from eve_python.harness.session_machine.cascade import cascade
from eve_python.protocol.projection.fold import empty_session_view, fold_line
from eve_python.protocol.projection.tables import SessionView
from eve_python.testing.matchers import match_object

turn_id = "turn_0"
run_id = "run_0"


def view_of(*lines: list[dict[str, Any]]) -> SessionView:
    view = empty_session_view()
    for facts in lines:
        fold_line(view, {"at": "2026-01-01T00:00:00.000Z", "facts": facts}, view["position"])
    return view


open_: list[dict[str, Any]] = [
    {"data": {}, "type": "session.started"},
    {"data": {"deliveryId": "d_1"}, "type": "delivery.admitted"},
    {
        "data": {"cause": {"deliveryId": "d_1"}, "follows": None, "turnId": turn_id},
        "type": "turn.started",
    },
    {"data": {"deliveryId": "d_1", "parts": [], "turnId": turn_id}, "type": "delivery.consumed"},
    {"data": {"owner": {"turnId": turn_id}, "runId": run_id}, "type": "model.requested"},
    {
        "data": {
            "callId": "c_1",
            "capability": {"kind": "tool", "name": "deploy"},
            "owner": {"runId": run_id},
        },
        "type": "call.requested",
    },
    {
        "data": {
            "interactionId": "i_1",
            "request": {"kind": "approval", "prompt": "Deploy?"},
            "subject": {"callId": "c_1"},
        },
        "type": "interaction.opened",
    },
]


def outcomes(events: list[dict[str, Any]]) -> list[str]:
    return [f"{event['type']}:{event['data'].get('outcome') or ''}" for event in events]


def test_leaves_the_calls_a_completed_run_made_open_under_its_turn() -> None:
    events = cascade(
        view_of(open_),
        [{"data": {"outcome": "completed", "runId": run_id}, "type": "model.settled"}],
    )
    assert outcomes(events) == ["model.settled:completed"]


def test_abandons_what_a_retried_run_announced_leaves_first() -> None:
    events = cascade(
        view_of(open_),
        [{"data": {"outcome": "abandoned", "runId": run_id}, "type": "model.settled"}],
    )
    assert outcomes(events) == [
        "interaction.settled:abandoned",
        "call.settled:abandoned",
        "model.settled:abandoned",
    ]
    match_object(events[1], {"data": {"reason": "model-call-retried"}})


def test_closes_a_turn_s_work_before_it_and_settles_its_deliveries_after_it() -> None:
    events = cascade(
        view_of(open_),
        [{"data": {"outcome": "cancelled", "turnId": turn_id}, "type": "turn.settled"}],
    )
    assert outcomes(events) == [
        "interaction.settled:interrupted",
        "call.settled:interrupted",
        "model.settled:interrupted",
        "turn.settled:cancelled",
        "delivery.settled:handled",
    ]


def test_closes_a_question_about_a_call_when_the_call_ends() -> None:
    events = cascade(
        view_of(open_),
        [{"data": {"callId": "c_1", "outcome": "failed"}, "type": "call.settled"}],
    )
    assert outcomes(events) == ["interaction.settled:interrupted", "call.settled:failed"]


def test_leaves_what_the_commit_closes_itself_to_it() -> None:
    events = cascade(
        view_of(open_),
        [
            {"data": {"outcome": "cancelled", "turnId": turn_id}, "type": "turn.settled"},
            {"data": {"deliveryId": "d_1", "outcome": "applied"}, "type": "delivery.settled"},
        ],
    )
    assert [entry for entry in outcomes(events) if entry.startswith("delivery")] == [
        "delivery.settled:applied"
    ]


def test_withdraws_an_interaction_s_open_answers_with_its_reason() -> None:
    answered = {
        "data": {"deliveryId": "d_1", "interactionId": "i_1", "responseId": "r_1", "value": {}},
        "type": "response.submitted",
    }
    events = cascade(
        view_of(open_, [answered]),
        [
            {
                "data": {"interactionId": "i_1", "outcome": "withdrawn", "reason": "asker-ended"},
                "type": "interaction.settled",
            }
        ],
    )
    assert outcomes(events) == ["response.settled:withdrawn", "interaction.settled:withdrawn"]
    match_object(events[0], {"data": {"reason": "asker-ended", "responseId": "r_1"}})


def test_ends_a_turn_its_session_s_end_closes_with_the_reply_it_collected() -> None:
    reply = {
        "data": {
            "kind": "text",
            "partId": "p_1",
            "phase": "reply",
            "runId": run_id,
            "value": "Done.",
        },
        "type": "content.completed",
    }
    events = cascade(
        view_of(open_, [reply]), [{"data": {"outcome": "failed"}, "type": "session.ended"}]
    )
    match_object(
        next(event for event in events if event["type"] == "turn.settled"),
        {"data": {"outcome": "cancelled", "reply": ["p_1"], "turnId": turn_id}},
    )
    assert events[-1]["type"] == "session.ended"


def test_stamps_each_fact_with_the_owners_the_tree_gives_it() -> None:
    [requested] = cascade(view_of(open_[:5]), [open_[5]])
    assert requested.get("scope") == {"runId": run_id, "turnId": turn_id}
