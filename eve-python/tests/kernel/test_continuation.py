"""Port of ``upstream-eve/packages/eve/src/kernel/continuation.test.ts``."""

from eve_python.kernel.continuation import (
    ContinuationSummary,
    earliest_wake_at,
    has_runnable_continuation,
    next_continuation_for_step,
)

code_mode: ContinuationSummary = {
    "callId": "c-code",
    "kind": "code-mode",
    "onSteer": "cancel",
    "version": 1,
}

waiting_tool: ContinuationSummary = {
    "callId": "c-wait",
    "kind": "portable-tool",
    "onSteer": "keep",
    "version": 1,
    "waiting": {"hookTokens": ["tok-1"]},
}

earlier_wait: ContinuationSummary = {
    "callId": "c-early",
    "kind": "portable-tool",
    "onSteer": "keep",
    "version": 1,
    "waiting": {"wakeAt": 1_000},
}


def test_picks_cancellable_continuations_when_steered_and_ignores_on_steer_keep() -> None:
    assert next_continuation_for_step([waiting_tool, code_mode], steered=True) == {
        "action": "cancel",
        "continuation": code_mode,
    }
    assert next_continuation_for_step([waiting_tool], steered=True) is None


def test_resumes_only_runnable_continuations_without_waiting_when_not_steered() -> None:
    assert next_continuation_for_step([waiting_tool], steered=False) is None
    assert next_continuation_for_step([waiting_tool, code_mode], steered=False) == {
        "action": "resume",
        "continuation": code_mode,
    }
    assert has_runnable_continuation([waiting_tool]) is False
    assert has_runnable_continuation([waiting_tool, code_mode]) is True


def test_returns_the_earliest_wake_at_across_waiting_continuations() -> None:
    later_wait = {**earlier_wait, "callId": "c-late", "waiting": {"wakeAt": 2_000}}
    assert earliest_wake_at([code_mode]) is None
    assert earliest_wake_at([waiting_tool, later_wait, earlier_wait, code_mode]) == 1_000
