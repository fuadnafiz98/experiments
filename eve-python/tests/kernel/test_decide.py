"""Port of ``upstream-eve/packages/eve/src/kernel/decide.test.ts``."""

from typing import Any

from eve_python.kernel.decide import (
    KernelSnapshot,
    decide_next,
    parks_before_turn,
    queue_turn_input_first,
)

idle: KernelSnapshot = {
    "activeTurnId": "turn-1",
    "awaitsProviderToolResult": False,
    "blocked": False,
    "continuations": [],
    "endingStepCommitted": False,
    "hasQueuedClientContext": False,
    "hasQueuedTurnInput": False,
    "queuedMessagePresent": False,
    "workingTaskIds": [],
}
step = {"hasTurnMessages": True, "runtimeEndsTurn": False}
sleeping: dict[str, Any] = {
    "callId": "c1",
    "kind": "builtin-durable",
    "onSteer": "keep",
    "version": 1,
}


def test_parks_before_the_turn_with_the_earliest_wake_at_when_blocked_and_nothing_is_runnable() -> (
    None
):
    blocked = {
        **idle,
        "blocked": True,
        "continuations": [
            {**sleeping, "waiting": {"wakeAt": 9_000}},
            {**sleeping, "callId": "c2", "waiting": {"wakeAt": 5_000}},
        ],
    }
    assert parks_before_turn(blocked, 0) is True
    assert parks_before_turn(blocked, 1) is False
    assert decide_next(blocked, {**step, "hasTurnMessages": False}) == {
        "kind": "park",
        "wakeAt": 5_000,
    }
    assert queue_turn_input_first(idle, {"approvedCount": 1, "settledApprovals": False}) is True
    assert (
        queue_turn_input_first(
            {**idle, "awaitsProviderToolResult": True},
            {"approvedCount": 0, "settledApprovals": False},
        )
        is True
    )


def test_resumes_a_runnable_continuation_unless_steered_and_cancels_cancelable_ones_when_steered() -> (  # noqa: E501
    None
):
    program = {"callId": "p1", "kind": "code-mode", "onSteer": "cancel", "version": 1}
    assert decide_next(
        {**idle, "continuations": [program]}, {**step, "hasTurnMessages": False}
    ) == {
        "callId": "p1",
        "continuationKind": "code-mode",
        "kind": "resume_continuation",
        "requeueTurnInput": False,
    }
    assert decide_next({**idle, "continuations": [program]}, step) == {
        "callId": "p1",
        "continuationKind": "code-mode",
        "kind": "cancel_continuation",
    }


def test_finishes_a_runnable_keep_continuation_before_a_steering_message_requeueing_the_message() -> (  # noqa: E501
    None
):
    assert decide_next({**idle, "continuations": [sleeping]}, step) == {
        "callId": "c1",
        "continuationKind": "builtin-durable",
        "kind": "resume_continuation",
        "requeueTurnInput": True,
    }


def test_holds_an_ending_turn_on_working_tasks_and_settles_once_they_finish() -> None:
    ending = {"hasTurnMessages": False, "runtimeEndsTurn": True}
    assert decide_next({**idle, "workingTaskIds": ["t1"]}, ending) == {
        "kind": "hold",
        "taskIds": ["t1"],
    }
    assert decide_next(idle, ending) == {"kind": "settle_turn"}
    assert decide_next({**idle, "endingStepCommitted": True}, ending) == {"kind": "settle_turn"}


def test_yields_queued_turn_input_unless_a_provider_tool_result_is_awaited() -> None:
    queued = {**idle, "hasQueuedClientContext": True, "hasQueuedTurnInput": True}
    assert decide_next(queued, step) == {"kind": "yield_queued"}
    assert decide_next({**queued, "awaitsProviderToolResult": True}, step) == {
        "kind": "call_model",
        "takeQueuedClientContext": False,
    }
    assert decide_next({**idle, "hasQueuedClientContext": True}, step) == {
        "kind": "call_model",
        "takeQueuedClientContext": True,
    }
