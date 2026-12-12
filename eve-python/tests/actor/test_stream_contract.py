"""Every stream the engine writes passes eve's stream contract checker."""

import json

import pytest

from eve_python.protocol.events.checker import create_stream_checker
from tests.actor import test_turns as T


async def check_stream(store, sid="s1"):
    checker = create_stream_checker()
    problems = []
    for seq, line in await store.read_lines(sid, 0, 100_000):
        for v in checker.check(json.loads(line), seq):
            problems.append(f"line {seq}: {v}")
    return problems


SCENARIOS = [
    "test_text_turn",
    "test_tool_turn_and_second_turn_keeps_history",
    "test_approval_parks_and_resumes",
    "test_approval_declined",
    "test_cancel_keeps_partial_text",
    "test_steer_before_output_restarts_model",
    "test_queued_message_runs_next_turn",
    "test_unknown_tool_and_bad_input_are_results",
]


@pytest.mark.parametrize("scenario", SCENARIOS)
async def test_scenario_stream_passes_checker(scenario, store, make_actor):
    await getattr(T, scenario)(store, make_actor)
    assert await check_stream(store) == []
