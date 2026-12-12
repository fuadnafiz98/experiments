"""Port of ``upstream-eve/packages/eve/src/kernel/after-model.test.ts``."""

from typing import Any

from eve_python.kernel.after_model import AfterModelDecision, decide_after_model


def decide(**overrides: Any) -> AfterModelDecision:
    base: dict[str, Any] = {
        "called_final_output": False,
        "ends_turn": False,
        "finish_reason": "stop",
        "has_output_schema": False,
        "has_queued_turn_input": False,
        "last_response_role_is_tool": False,
        "outcome_ends_response": False,
        "working_task_ids": [],
    }
    return decide_after_model(**{**base, **overrides})


def test_continues_when_a_tool_result_arrived_without_ends_turn_or_queued_input_is_waiting() -> (
    None
):
    assert decide(last_response_role_is_tool=True) == {"kind": "continue"}
    assert decide(has_queued_turn_input=True) == {"kind": "continue"}
    assert decide(ends_turn=True, last_response_role_is_tool=True) == {
        "deliverFinalOutput": False,
        "kind": "settle_turn",
    }


def test_keeps_looping_past_premature_final_output_while_background_tasks_are_still_working() -> (
    None
):
    assert decide(
        called_final_output=True, last_response_role_is_tool=True, working_task_ids=["task-1"]
    ) == {"kind": "continue"}
    assert decide(working_task_ids=["task-1", "task-2"]) == {
        "kind": "hold_tasks",
        "taskIds": ["task-1", "task-2"],
    }


def test_hands_length_and_missing_final_output_retries_to_the_harness_when_the_turn_would_settle() -> (  # noqa: E501
    None
):
    assert decide(finish_reason="length") == {
        "deliverFinalOutput": False,
        "kind": "settle_turn",
        "retry": "length",
    }
    assert decide(has_output_schema=True) == {
        "deliverFinalOutput": False,
        "kind": "settle_turn",
        "retry": "missing_final_output",
    }
    assert decide(ends_turn=True, has_output_schema=True) == {
        "deliverFinalOutput": False,
        "kind": "settle_turn",
    }
    assert decide(called_final_output=True, has_output_schema=True) == {
        "deliverFinalOutput": True,
        "kind": "settle_turn",
    }
