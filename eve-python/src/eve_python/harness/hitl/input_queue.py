"""Queueing turn input that arrives while a step waits on a person.

Port of ``harness/hitl/input-queue.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.harness.hitl.delivery import is_empty_input
from eve_python.harness.messages import coalesce_turn_inputs
from eve_python.harness.session_machine.commit import Transition, transition


def clear_queued_input(view: Mapping[str, Any]) -> Transition:
    turn = {key: value for key, value in view["turn"].items() if key != "queued"}
    return transition(events=[], turn=turn)


def queue_input(view: Mapping[str, Any], input: Mapping[str, Any] | None) -> Transition:
    return transition(events=[], turn=with_queued(view["turn"], input))


def with_queued(turn: Any, queued: Mapping[str, Any] | None) -> Any:
    if queued is None or is_empty_input(queued):
        return turn
    current = turn.get("queued")
    return {
        **turn,
        "queued": queued if current is None else coalesce_turn_inputs(current, queued),
    }
