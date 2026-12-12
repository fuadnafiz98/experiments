"""Port of ``upstream-eve/packages/eve/src/protocol/session-events/checker.test.ts``."""

from typing import Any

from eve_python.protocol.events import create_stream_checker, schema_violation
from eve_python.protocol.projection import empty_session_view, fold_lines

AT = "2026-10-09T00:00:00.000Z"
TURN = {"turnId": "turn_0"}
RUN = {"runId": "run_0", "turnId": "turn_0"}


def commits(*lines: list[Any]) -> list[dict[str, Any]]:
    return [{"at": AT, "facts": facts} for facts in lines]


def replied_turn() -> list[dict[str, Any]]:
    return commits(
        [
            {"data": {}, "type": "session.started"},
            {"data": {"deliveryId": "d_0"}, "type": "delivery.admitted"},
        ],
        [
            {
                "data": {"cause": {"deliveryId": "d_0"}, "follows": None, "turnId": "turn_0"},
                "scope": TURN,
                "type": "turn.started",
            },
            {
                "data": {"deliveryId": "d_0", "parts": [], "turnId": "turn_0"},
                "scope": TURN,
                "type": "delivery.consumed",
            },
        ],
        [{"data": {"owner": TURN, "runId": "run_0"}, "scope": RUN, "type": "model.requested"}],
        [
            {
                "data": {"attempt": 0, "modelId": "m", "runId": "run_0"},
                "scope": RUN,
                "type": "model.started",
            }
        ],
        [
            {
                "data": {
                    "kind": "text",
                    "partId": "p_0",
                    "phase": "reply",
                    "runId": "run_0",
                    "value": "Hi.",
                },
                "scope": RUN,
                "type": "content.completed",
            },
            {
                "data": {"outcome": "completed", "runId": "run_0"},
                "scope": RUN,
                "type": "model.settled",
            },
        ],
        [
            {
                "data": {"outcome": "completed", "reply": ["p_0"], "turnId": "turn_0"},
                "scope": TURN,
                "type": "turn.settled",
            },
            {
                "data": {"deliveryId": "d_0", "outcome": "handled", "turnId": "turn_0"},
                "type": "delivery.settled",
            },
        ],
    )


def rules_of(
    lines: list[dict[str, Any]], seed_from: list[dict[str, Any]] | None = None
) -> list[str]:
    seed = None
    if seed_from is not None:
        seed = empty_session_view()
        fold_lines(seed, seed_from, 0, retention="operational")
    # The TS checker test passes no validator; eve's own payload schemas run only where the
    # stream hook wires them, so the rules here are the structural ones (plus content placement).
    checker = create_stream_checker(seed=seed)
    offset = len(seed_from) if seed_from is not None else 0
    return [v.rule for index, line in enumerate(lines) for v in checker.check(line, offset + index)]


def test_accepts_a_turn_that_introduces_and_settles_everything_it_names() -> None:
    assert rules_of(replied_turn()) == []


def test_accepts_the_replied_turn_with_payload_validation_too() -> None:
    checker = create_stream_checker(validate=schema_violation)
    assert [v for i, line in enumerate(replied_turn()) for v in checker.check(line, i)] == []


def test_refuses_a_fact_that_names_what_was_never_introduced() -> None:
    lines = replied_turn()
    del lines[2]
    assert "introduce-before-reference" in rules_of(lines)


def test_refuses_an_entity_introduced_twice() -> None:
    lines = [
        *replied_turn()[:3],
        *commits(
            [{"data": {"owner": TURN, "runId": "run_0"}, "scope": RUN, "type": "model.requested"}]
        ),
    ]
    assert rules_of(lines) == ["introduced-twice"]


def test_refuses_a_second_terminal() -> None:
    lines = [
        *replied_turn()[:5],
        *commits(
            [
                {
                    "data": {"outcome": "failed", "runId": "run_0"},
                    "scope": RUN,
                    "type": "model.settled",
                }
            ]
        ),
    ]
    assert rules_of(lines) == ["one-terminal"]


def test_refuses_an_outcome_outside_the_terminals_closed_set() -> None:
    lines = replied_turn()
    lines[5] = {
        "at": AT,
        "facts": [
            {
                "data": {"outcome": "done", "reply": ["p_0"], "turnId": "turn_0"},
                "scope": TURN,
                "type": "turn.settled",
            },
            {
                "data": {"deliveryId": "d_0", "outcome": "handled", "turnId": "turn_0"},
                "type": "delivery.settled",
            },
        ],
    }
    assert rules_of(lines) == ["closed-outcome"]


def test_refuses_a_turn_that_ends_while_its_run_is_still_open() -> None:
    lines = [
        *replied_turn()[:4],
        *commits(
            [
                {
                    "data": {"outcome": "completed", "turnId": "turn_0"},
                    "scope": TURN,
                    "type": "turn.settled",
                },
                {
                    "data": {"deliveryId": "d_0", "outcome": "handled", "turnId": "turn_0"},
                    "type": "delivery.settled",
                },
            ]
        ),
    ]
    assert rules_of(lines) == ["closure"]


def test_accepts_a_call_and_reply_without_a_run_and_refuses_a_part_it_cant_place() -> None:
    def part(scope: dict[str, str] | None = None) -> dict[str, Any]:
        fact: dict[str, Any] = {
            "data": {"kind": "text", "partId": "p_own", "phase": "reply", "value": "Done."},
            "type": "content.completed",
        }
        if scope is not None:
            fact["scope"] = scope
        return fact

    def own_turn(*facts: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            *replied_turn()[:2],
            *commits(
                [
                    {
                        "data": {
                            "callId": "c_0",
                            "capability": {"kind": "tool", "name": "deploy"},
                            "owner": TURN,
                        },
                        "scope": TURN,
                        "type": "call.requested",
                    },
                    {"data": {"callId": "c_0"}, "scope": TURN, "type": "call.started"},
                    {
                        "data": {"callId": "c_0", "outcome": "completed"},
                        "scope": TURN,
                        "type": "call.settled",
                    },
                    *facts,
                ],
                [
                    {
                        "data": {"outcome": "completed", "turnId": "turn_0"},
                        "scope": TURN,
                        "type": "turn.settled",
                    },
                    {
                        "data": {"deliveryId": "d_0", "outcome": "handled", "turnId": "turn_0"},
                        "type": "delivery.settled",
                    },
                ],
            ),
        ]

    assert rules_of(own_turn(part(TURN))) == []
    assert rules_of(own_turn(part())) == ["schema"]
    assert rules_of(own_turn(part({"turnId": "turn_9"}))) == ["introduce-before-reference"]
    assert rules_of([*own_turn(), *commits([part(TURN)])]) == ["closure"]


def test_accepts_a_runs_attempts_in_order_and_refuses_one_out_of_order_or_after_settle() -> None:
    def started(attempt: int) -> dict[str, Any]:
        return {
            "data": {"attempt": attempt, "modelId": "m", "runId": "run_0"},
            "scope": RUN,
            "type": "model.started",
        }

    def retried(attempt: int) -> dict[str, Any]:
        return {
            "data": {
                "attempt": attempt,
                "error": {"code": "MODEL_CALL_FAILED", "message": "429"},
                "runId": "run_0",
            },
            "scope": RUN,
            "type": "model.retried",
        }

    lines = replied_turn()
    retried_turn = [
        *lines[:4],
        *commits([retried(0)], [started(1)], [retried(1)], [started(2)]),
        *lines[4:],
    ]
    assert rules_of(retried_turn) == []
    assert rules_of([*lines[:4], *commits([retried(1)])]) == ["attempts"]
    assert rules_of([*lines[:4], *commits([started(0)])]) == ["attempts"]
    assert rules_of([*lines[:5], *commits([retried(0)])]) == ["one-terminal"]


def test_refuses_a_second_open_turn_and_facts_after_the_session_ended() -> None:
    second = commits(
        [
            {
                "data": {"cause": {"hook": "h"}, "follows": None, "turnId": "turn_1"},
                "scope": {"turnId": "turn_1"},
                "type": "turn.started",
            }
        ]
    )
    assert "one-open-turn" in rules_of([*replied_turn()[:2], *second])

    ended = commits(
        [{"data": {"outcome": "completed"}, "type": "session.ended"}],
        [{"data": {"deliveryId": "d_9"}, "type": "delivery.admitted"}],
    )
    assert rules_of([*replied_turn(), *ended]) == ["after-session-end"]


def test_refuses_an_empty_commit_and_passes_facts_it_doesnt_know() -> None:
    assert rules_of([*replied_turn(), {"at": AT, "facts": []}]) == ["envelope"]
    assert rules_of([*replied_turn(), *commits([{"data": {}, "type": "future.thing"}])]) == []


def test_refuses_a_delta_for_a_completed_part_or_one_announced_outside_a_run() -> None:
    late = {
        "progress": {"data": {"delta": "x", "partId": "p_0"}, "scope": RUN, "type": "content.delta"}
    }
    assert rules_of([*replied_turn(), late]) == ["progress"]

    stray = {
        "progress": {
            "data": {"delta": "x", "kind": "text", "partId": "p_9"},
            "scope": RUN,
            "type": "content.delta",
        }
    }
    assert rules_of([*replied_turn(), stray]) == ["progress"]


def test_refuses_a_pause_on_someone_the_turn_doesnt_wait_on() -> None:
    lines = replied_turn()[:4]
    lines.extend(
        commits(
            [
                {
                    "data": {"awaiting": [{"interactionId": "i_0"}], "turnId": "turn_0"},
                    "scope": TURN,
                    "type": "turn.paused",
                }
            ]
        )
    )
    assert rules_of(lines) == ["paused-on-person", "paused-on-person"]


def test_refuses_a_call_served_by_a_task_that_ended() -> None:
    lines = replied_turn()[:4]
    lines.extend(
        commits(
            [
                {
                    "data": {
                        "callId": "c_0",
                        "capability": {"kind": "agent", "name": "a"},
                        "owner": {"runId": "run_0"},
                    },
                    "scope": RUN,
                    "type": "call.requested",
                },
                {
                    "data": {
                        "kind": "agent",
                        "name": "a",
                        "startedBy": {"callId": "c_0"},
                        "taskId": "t_0",
                    },
                    "type": "task.started",
                },
                {"data": {"outcome": "completed", "taskId": "t_0"}, "type": "task.ended"},
            ],
            [{"data": {"callId": "c_0", "taskId": "t_0"}, "type": "call.started"}],
        )
    )
    assert rules_of(lines) == ["serves-running-task"]


def test_refuses_an_approval_decided_apart_from_the_rest_of_its_batch() -> None:
    def approval(call_id: str, interaction_id: str) -> list[dict[str, Any]]:
        return [
            {
                "data": {
                    "callId": call_id,
                    "capability": {"kind": "tool", "name": "deploy"},
                    "owner": {"runId": "run_0"},
                },
                "scope": RUN,
                "type": "call.requested",
            },
            {
                "data": {
                    "interactionId": interaction_id,
                    "request": {"kind": "approval", "prompt": "Deploy?"},
                    "subject": {"callId": call_id},
                },
                "type": "interaction.opened",
            },
        ]

    lines = replied_turn()[:4]
    lines.extend(
        commits(
            [*approval("c_0", "i_0"), *approval("c_1", "i_1")],
            [
                {
                    "data": {"interactionId": "i_0", "outcome": "accepted"},
                    "type": "interaction.settled",
                }
            ],
        )
    )
    assert rules_of(lines) == ["batch-settles-together"]


# -- a call a person was asked about ------------------------------------------------------


def _requested(call_id: str) -> dict[str, Any]:
    return {
        "data": {
            "callId": call_id,
            "capability": {"kind": "tool", "name": "deploy"},
            "owner": {"runId": "run_0"},
        },
        "scope": RUN,
        "type": "call.requested",
    }


def _asked(
    call_id: str, interaction_id: str, origin: dict[str, str] | None = None
) -> dict[str, Any]:
    data: dict[str, Any] = {"interactionId": interaction_id}
    if origin is not None:
        data["origin"] = origin
    data["request"] = {"kind": "approval", "prompt": "Deploy?"}
    data["subject"] = {"callId": call_id}
    return {"data": data, "type": "interaction.opened"}


def _settled(interaction_id: str, outcome: str) -> dict[str, Any]:
    return {
        "data": {"interactionId": interaction_id, "outcome": outcome},
        "type": "interaction.settled",
    }


def _started(call_id: str, cleared_by: dict[str, str] | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {"callId": call_id}
    if cleared_by is not None:
        data["clearedBy"] = cleared_by
    return {"data": data, "type": "call.started"}


def _rules(*lines: list[Any]) -> list[str]:
    return rules_of([*replied_turn()[:4], *commits(*lines)])


class TestACallAPersonWasAskedAbout:
    def test_starts_once_its_approval_is_accepted_cleared_by_it(self) -> None:
        assert (
            _rules(
                [_requested("c_0"), _asked("c_0", "i_0")],
                [_settled("i_0", "accepted"), _started("c_0", {"interactionId": "i_0"})],
            )
            == []
        )

    def test_doesnt_start_while_its_approval_is_open(self) -> None:
        assert _rules(
            [_requested("c_0"), _asked("c_0", "i_0")],
            [_started("c_0", {"interactionId": "i_0"})],
        ) == ["cleared-before-start"]

    def test_doesnt_start_after_a_person_declined_it(self) -> None:
        assert _rules(
            [_requested("c_0"), _asked("c_0", "i_0")],
            [_settled("i_0", "declined"), _started("c_0", {"interactionId": "i_0"})],
        ) == ["cleared-before-start"]

    def test_names_its_own_approval_not_another_calls(self) -> None:
        assert _rules(
            [_requested("c_0"), _requested("c_1"), _asked("c_0", "i_0"), _asked("c_1", "i_1")],
            [
                _settled("i_0", "accepted"),
                _settled("i_1", "accepted"),
                _started("c_0", {"interactionId": "i_1"}),
            ],
        ) == ["cleared-before-start"]
        assert _rules(
            [_requested("c_0"), _requested("c_1"), _asked("c_1", "i_1")],
            [_settled("i_1", "accepted"), _started("c_0", {"interactionId": "i_1"})],
        ) == ["cleared-before-start"]

    def test_isnt_cleared_by_a_policy_once_a_person_was_asked(self) -> None:
        assert _rules(
            [_requested("c_0"), _asked("c_0", "i_0")],
            [_settled("i_0", "accepted"), _started("c_0", {"policy": "approval"})],
        ) == ["cleared-before-start"]

    def test_starts_through_a_policy_when_nobody_was_asked(self) -> None:
        assert _rules([_requested("c_0")], [_started("c_0", {"policy": "approval"})]) == []
        assert _rules([_requested("c_0")], [_started("c_0")]) == []

    def test_answers_to_its_latest_approval_when_it_was_asked_again(self) -> None:
        assert (
            _rules(
                [_requested("c_0"), _asked("c_0", "i_0")],
                [_settled("i_0", "interrupted")],
                [_asked("c_0", "i_1")],
                [_settled("i_1", "accepted"), _started("c_0", {"interactionId": "i_1"})],
            )
            == []
        )

    def test_leaves_a_relayed_approval_to_the_child_that_asked(self) -> None:
        origin = {"interactionId": "child_i", "sessionId": "child"}
        assert _rules([_requested("c_0"), _asked("c_0", "i_0", origin)], [_started("c_0")]) == []


def test_skips_a_line_at_a_position_it_already_checked() -> None:
    checker = create_stream_checker()
    lines = replied_turn()
    for index, line in enumerate(lines):
        checker.check(line, index)
    assert checker.check(lines[0], 0) == []


def test_checks_on_from_a_checkpoints_view_knowing_what_it_holds_open() -> None:
    lines = replied_turn()
    assert rules_of(lines[3:], lines[:3]) == []
    again = commits(
        [{"data": {"owner": TURN, "runId": "run_0"}, "scope": RUN, "type": "model.requested"}]
    )
    assert rules_of(again, lines[:3]) == ["introduced-twice"]
