"""Port of ``harness/hitl/delivery.test.ts``."""

from __future__ import annotations

from typing import Any

import pytest

from eve_python.harness.hitl.delivery import resolve_text_input
from eve_python.protocol.projection.fold import empty_session_view, fold_lines


@pytest.mark.parametrize(
    ("name", "first_option", "budget", "expected"),
    [
        ("only the oldest matching prompt", "approve", False, "first"),
        ("no later prompt when the shown prompt does not match", "blue", False, None),
        ("the budget prompt before older approvals", "approve", True, "budget"),
    ],
)
def test_typed_replies_answer(
    name: str, first_option: str, budget: bool, expected: str | None
) -> None:
    view = empty_session_view()

    def opened(interaction_id: str, kind: str, option_id: str) -> dict[str, Any]:
        return {
            "type": "interaction.opened",
            "data": {
                "interactionId": interaction_id,
                "subject": {"turnId": "turn_0"},
                "request": {
                    "kind": kind,
                    "prompt": "Choose an option",
                    "options": [{"id": option_id, "label": option_id}],
                },
            },
        }

    fold_lines(
        view,
        [
            {
                "at": "2026-10-15T00:00:00Z",
                "facts": [
                    opened("first", "approval", first_option),
                    opened("second", "approval", "approve"),
                    *([opened("budget", "budget", "approve")] if budget else []),
                ],
            }
        ],
        0,
    )
    input = {"message": "approve", "deliveries": [{"deliveryId": "incoming", "parts": []}]}
    result = resolve_text_input(view, input)  # type: ignore[arg-type]
    if expected is None:
        # TS checks identity (`toBe`); the Python port returns an equal copy.
        assert result == input
    else:
        assert result is not None
        assert result.get("answers") == [
            {
                "interactionId": expected,
                "optionId": "approve",
                "deliveryId": "incoming",
                "responseId": "response_incoming_typed_0",
            }
        ]
        assert "message" not in result


def test_drops_the_history_a_typed_answer_brought_from_its_input_and_its_deliveries() -> None:
    view = empty_session_view()
    fold_lines(
        view,
        [
            {
                "at": "2026-10-15T00:00:00Z",
                "facts": [
                    {
                        "type": "interaction.opened",
                        "data": {
                            "interactionId": "budget",
                            "subject": {"turnId": "turn_0"},
                            "request": {
                                "kind": "budget",
                                "prompt": "Keep going?",
                                "options": [{"id": "approve", "label": "approve"}],
                            },
                        },
                    }
                ],
            }
        ],
        0,
    )
    history = [{"role": "user", "text": "Alice asked for the weekly report."}]
    result = resolve_text_input(
        view,  # type: ignore[arg-type]
        {
            "deliveries": [
                {
                    "deliveryId": "incoming",
                    "history": history,
                    "parts": [{"kind": "text", "text": "approve"}],
                }
            ],
            "history": history,
            "message": "approve",
        },
    )
    assert result is not None
    assert result.get("messageConsumed") is True
    assert "history" not in result
    assert result.get("deliveries") == [
        {"deliveryId": "incoming", "parts": [{"kind": "text", "text": "approve"}]}
    ]


def test_without_settled_input_ignores_earlier_checkpointed_typed_responses_and_strips_coalesced_queued_approvals() -> (  # noqa: E501
    None
):
    pytest.skip(
        "withoutSettledInput is hosts/workflow/session/interrupted-step.ts, outside this layer "
        "(the workflow host is not ported)"
    )
