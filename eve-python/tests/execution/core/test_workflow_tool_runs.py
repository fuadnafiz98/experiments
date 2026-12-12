"""Port of ``execution/core/workflow-tool-runs.test.ts``."""

from typing import Any, cast

import pytest

from eve_python.execution.core.workflow_tool_runs import (
    find_blocking_workflow_tool_run,
    get_blocking_workflow_tool_runs,
    is_inbox_tool_result_from_recorded_workflow_tool_run,
    register_workflow_tool_run,
    remove_blocking_workflow_tool_runs,
)

RECORD: Any = {
    "callId": "call_1",
    "toolName": "deploy",
    "origin": {"turnId": "turn-1", "stepIndex": 0},
    "address": {"runId": "wrun_1", "hookToken": "eve:workflow-tool-run:abc"},
}


def session(state: Any = None) -> Any:
    # ``{ state } as HarnessSession``: an undefined state is an absent key.
    return {} if state is None else {"state": state}


def test_records_finds_and_removes_runs_by_call_id() -> None:
    recorded = register_workflow_tool_run(session({"other": True}), RECORD)
    assert get_blocking_workflow_tool_runs(recorded.get("state")) == [RECORD]
    assert find_blocking_workflow_tool_run(recorded.get("state"), "call_1", "turn-1") == RECORD

    rerun: Any = {**RECORD, "address": {**RECORD["address"], "runId": "wrun_2"}}
    replaced = register_workflow_tool_run(recorded, rerun)
    assert get_blocking_workflow_tool_runs(replaced.get("state")) == [rerun]

    removed = remove_blocking_workflow_tool_runs(replaced, "turn-1", "call_1")
    assert get_blocking_workflow_tool_runs(removed.get("state")) == []
    assert removed.get("state") == {"other": True}
    assert remove_blocking_workflow_tool_runs(removed, "turn-1", "call_1") is removed


def test_drops_the_state_map_entirely_when_nothing_else_is_recorded() -> None:
    recorded = register_workflow_tool_run(session(), RECORD)
    assert remove_blocking_workflow_tool_runs(recorded, "turn-1").get("state") is None
    assert remove_blocking_workflow_tool_runs(session(), "turn-1") == session()


def test_binds_inbox_tool_results_to_the_recorded_run_by_call_id_and_tool_name() -> None:
    state = register_workflow_tool_run(
        session(
            {
                "eve.harness.emission": {
                    "turnId": "turn-1",
                    "sequence": 0,
                    "stepIndex": 0,
                    "sessionStarted": True,
                }
            }
        ),
        RECORD,
    ).get("state")
    result = {"callId": "call_1", "kind": "tool-result", "output": 1, "toolName": "deploy"}

    assert is_inbox_tool_result_from_recorded_workflow_tool_run(state, result) is True
    assert (
        is_inbox_tool_result_from_recorded_workflow_tool_run(state, {**result, "toolName": "other"})
        is False
    )
    assert (
        is_inbox_tool_result_from_recorded_workflow_tool_run(state, {**result, "callId": "call_2"})
        is False
    )
    assert is_inbox_tool_result_from_recorded_workflow_tool_run(None, result) is False


def test_finds_a_paused_call_after_authorization_has_ended_the_visible_turn() -> None:
    recorded = register_workflow_tool_run(session(), RECORD)
    assert find_blocking_workflow_tool_run(recorded.get("state"), RECORD["callId"]) == RECORD
    overlapping = register_workflow_tool_run(
        recorded, cast(Any, {**RECORD, "origin": {"turnId": "another-turn", "stepIndex": 0}})
    )
    assert find_blocking_workflow_tool_run(overlapping.get("state"), RECORD["callId"]) is None
    assert (
        find_blocking_workflow_tool_run(overlapping.get("state"), RECORD["callId"], "turn-1")
        == RECORD
    )


def test_rejects_malformed_state() -> None:
    with pytest.raises(Exception, match="Corrupt running-work record"):
        get_blocking_workflow_tool_runs({"eve.work": {"version": 1, "calls": {"not": "an array"}}})
