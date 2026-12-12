"""Port of ``upstream-eve/packages/eve/src/kernel/wait.test.ts``."""

from eve_python.kernel.continuation import ContinuationSummary
from eve_python.kernel.wait import WaitFacts, due_continuations, session_wait
from eve_python.protocol.projection.fold import empty_session_view, fold_lines

facts: WaitFacts = {
    "activeTurnId": "turn_0",
    "hasQueuedTurnInput": False,
    "hasOtherPersonWait": False,
    "ownOpenRequestIds": set(),
    "taskCallIds": [],
    "tables": empty_session_view(),
}
nap: ContinuationSummary = {
    "callId": "nap",
    "kind": "builtin-durable",
    "onSteer": "keep",
    "version": 1,
    "waiting": {"wakeAt": 5_000},
}


def test_treats_a_sleep_whose_wake_at_has_passed_as_runnable_work() -> None:
    assert session_wait(facts, 5_000, [nap]) == {
        "continuation": {
            "callId": "nap",
            "kind": "builtin-durable",
            "onSteer": "keep",
            "version": 1,
        },
        "kind": "runnable",
    }
    assert due_continuations([nap], 4_999) == [nap]


def test_parks_a_hook_wait_without_scheduling_a_timer() -> None:
    hook: ContinuationSummary = {
        "callId": "workflow-call",
        "kind": "workflow-tool",
        "onSteer": "keep",
        "version": 1,
        "waiting": {"hookTokens": ["hook-1"]},
    }
    assert session_wait(facts, 5_000, [hook]) == {"kind": "waiting", "reasons": ["continuation"]}


def test_keeps_a_message_queued_behind_a_pending_keep_continuation_instead_of_spinning() -> None:
    assert session_wait({**facts, "hasQueuedTurnInput": True}, 1_000, [nap]) == {
        "kind": "waiting",
        "reasons": ["continuation"],
        "wakeAt": 5_000,
    }


def test_lets_a_queued_message_steer_past_a_cancelable_continuation_or_a_person_wait() -> None:
    program = {**nap, "onSteer": "cancel"}
    queued = {**facts, "hasQueuedTurnInput": True}
    assert session_wait(queued, 1_000, [program]) == {"kind": "runnable"}
    assert session_wait({**queued, "ownOpenRequestIds": {"ask-1"}}, 1_000, []) == {
        "kind": "runnable"
    }
    assert session_wait({**facts, "ownOpenRequestIds": {"ask-1"}}, 1_000, []) == {
        "kind": "waiting",
        "reasons": ["person"],
    }


def test_holds_a_message_while_a_budget_question_waits_for_its_answer() -> None:
    tables = empty_session_view()
    fold_lines(
        tables,
        [
            {
                "at": "2026-12-06T00:00:00Z",
                "facts": [
                    {
                        "data": {
                            "interactionId": "budget-1",
                            "request": {"kind": "budget", "options": [], "prompt": "Keep going?"},
                            "subject": {"turnId": "turn_0"},
                        },
                        "type": "interaction.opened",
                    }
                ],
            }
        ],
        0,
    )
    assert session_wait(
        {
            **facts,
            "hasQueuedTurnInput": True,
            "ownOpenRequestIds": {"budget-1"},
            "tables": tables,
        },
        1_000,
        [],
    ) == {"kind": "waiting", "reasons": ["person"]}


def test_reports_idle_only_between_turns_with_nothing_queued() -> None:
    assert session_wait({**facts, "activeTurnId": None}, 1_000, []) == {"kind": "idle"}
    assert session_wait(facts, 1_000, []) == {"kind": "runnable"}
    assert session_wait({**facts, "taskCallIds": ["task-1"]}, 1_000, []) == {
        "kind": "waiting",
        "reasons": ["tasks"],
    }
