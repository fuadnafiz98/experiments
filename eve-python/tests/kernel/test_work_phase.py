"""Port of ``upstream-eve/packages/eve/src/kernel/work-phase.test.ts``."""

from typing import Any

from eve_python.kernel.interrupted_batch import InterruptedCallFacts, recover_interrupted_batch
from eve_python.kernel.work_phase import (
    DriverPhasePayload,
    GenericWorkPhase,
    in_work_phase,
    is_live_work_phase_kind,
    is_work_approved,
    is_work_batch_complete,
    is_work_settled,
    reduce_work_phase,
    settled_phase_of,
    should_stop_batch_on_cancel,
    should_stop_batch_on_failure,
)

DRIVER: DriverPhasePayload = {
    "kind": "builtin-durable",
    "onSteer": "keep",
    "state": {"step": 1},
    "version": 1,
}


def work_of(phase: GenericWorkPhase) -> dict[str, Any]:
    return {"phase": phase}


# describe("work-phase predicates")


def test_classifies_phase_membership_approval_settlement_and_liveness() -> None:
    phases: list[GenericWorkPhase] = [
        {"kind": "pending"},
        {"approval": {"interactionId": "i1"}, "kind": "awaiting_approval"},
        {"interactionId": "i1", "kind": "awaiting_sign_in", "signIns": [{"name": "linear"}]},
        {"interactionId": "i1", "kind": "ready"},
        {"driver": DRIVER, "kind": "running_driver"},
        {"kind": "running_task", "task": {"taskId": "t1"}},
        {"kind": "settled", "result": "ok"},
    ]

    assert in_work_phase(None, "pending") is False
    assert is_work_approved(None) is False
    assert is_work_settled(None) is False

    assert [p["kind"] for p in phases if is_work_approved(work_of(p))] == [
        "awaiting_sign_in",
        "ready",
    ]
    assert [p["kind"] for p in phases if is_work_settled(work_of(p))] == ["settled"]
    assert [p["kind"] for p in phases if is_live_work_phase_kind(p["kind"])] == [
        "awaiting_approval",
        "awaiting_sign_in",
        "ready",
        "running_driver",
        "running_task",
    ]
    assert is_live_work_phase_kind("pending") is False
    assert is_live_work_phase_kind("settled") is False


def test_checks_batch_completion_and_stop_predicates_for_failure_and_cancel() -> None:
    assert (
        is_work_batch_complete(
            {
                "a": work_of(settled_phase_of("done")),
                "b": work_of(settled_phase_of("done", {"skill": "deploy"})),
            }
        )
        is True
    )
    assert (
        is_work_batch_complete(
            {"a": work_of(settled_phase_of("done")), "b": work_of({"kind": "pending"})}
        )
        is False
    )

    assert (
        should_stop_batch_on_failure(
            {"owner": "parent-call", "work": {"a": work_of({"kind": "pending"})}}
        )
        is True
    )
    assert (
        should_stop_batch_on_failure(
            {
                "work": {
                    "a": work_of({"approval": {"interactionId": "i1"}, "kind": "awaiting_approval"})
                }
            }
        )
        is False
    )
    assert (
        should_stop_batch_on_failure(
            {"work": {"a": work_of({"driver": DRIVER, "kind": "running_driver"})}}
        )
        is True
    )

    assert (
        should_stop_batch_on_cancel(
            {"turnId": "turn-1", "work": {"a": work_of({"kind": "pending"})}}, "turn-1"
        )
        is True
    )
    assert (
        should_stop_batch_on_cancel(
            {
                "turnId": "turn-0",
                "work": {"a": work_of({"kind": "running_task", "task": {"taskId": "t1"}})},
            },
            "turn-1",
        )
        is True
    )
    assert (
        should_stop_batch_on_cancel(
            {
                "turnId": "turn-0",
                "work": {"a": work_of({"driver": DRIVER, "kind": "running_driver"})},
            },
            "turn-1",
        )
        is True
    )
    assert (
        should_stop_batch_on_cancel(
            {"turnId": "turn-0", "work": {"a": work_of({"interactionId": "i1", "kind": "ready"})}},
            "turn-1",
        )
        is True
    )
    assert (
        should_stop_batch_on_cancel(
            {
                "turnId": "turn-0",
                "work": {
                    "a": work_of({"approval": {"interactionId": "i1"}, "kind": "awaiting_approval"})
                },
            },
            "turn-1",
        )
        is False
    )


# describe("reduceWorkPhase")


def test_transitions_across_pending_approval_ready_sign_in_driver_task_and_settled_phases() -> None:
    start: GenericWorkPhase = {"kind": "pending"}
    awaiting = reduce_work_phase(
        start, {"approval": {"interactionId": "int-1"}, "type": "request_approval"}
    )
    assert awaiting == {"approval": {"interactionId": "int-1"}, "kind": "awaiting_approval"}

    ready = reduce_work_phase(
        awaiting,
        {
            "clearing": {"interactionId": "int-1", "responder": {"userId": "alice"}},
            "type": "approve",
        },
    )
    assert ready == {"interactionId": "int-1", "kind": "ready", "responder": {"userId": "alice"}}

    sign_in = reduce_work_phase(ready, {"signIns": [{"name": "github"}], "type": "require_sign_in"})
    assert sign_in == {
        "interactionId": "int-1",
        "kind": "awaiting_sign_in",
        "responder": {"userId": "alice"},
        "signIns": [{"name": "github"}],
    }

    stacked_sign_in = reduce_work_phase(
        sign_in,
        {
            "clearing": {"interactionId": "int-2"},
            "signIns": [{"name": "linear"}],
            "type": "require_sign_in",
        },
    )
    assert stacked_sign_in == {
        "interactionId": "int-2",
        "kind": "awaiting_sign_in",
        "responder": {"userId": "alice"},
        "signIns": [{"name": "github"}, {"name": "linear"}],
    }

    empty_sign_in = reduce_work_phase(
        start,
        {"clearing": {"responder": {"userId": "bob"}}, "signIns": [], "type": "require_sign_in"},
    )
    assert empty_sign_in == {"kind": "ready", "responder": {"userId": "bob"}}

    driver = reduce_work_phase(sign_in, {"driver": DRIVER, "type": "start_driver"})
    assert driver == {"driver": DRIVER, "kind": "running_driver"}
    assert reduce_work_phase(driver, {"type": "end_driver"}) == {"kind": "pending"}
    assert reduce_work_phase(ready, {"type": "end_driver"}) is ready

    task = reduce_work_phase(start, {"task": {"taskId": "task-1"}, "type": "start_task"})
    assert task == {"kind": "running_task", "task": {"taskId": "task-1"}}

    settled = reduce_work_phase(
        task, {"result": "complete", "skillLoad": {"skill": "ops"}, "type": "settle"}
    )
    assert settled == {"kind": "settled", "result": "complete", "skillLoad": {"skill": "ops"}}


def test_keeps_settled_phases_sticky() -> None:
    settled = settled_phase_of("first")
    assert (
        reduce_work_phase(
            settled, {"approval": {"interactionId": "int-1"}, "type": "request_approval"}
        )
        is settled
    )
    assert reduce_work_phase(settled, {"clearing": {}, "type": "approve"}) is settled
    assert (
        reduce_work_phase(settled, {"signIns": [{"name": "linear"}], "type": "require_sign_in"})
        is settled
    )
    assert reduce_work_phase(settled, {"driver": DRIVER, "type": "start_driver"}) is settled
    assert reduce_work_phase(settled, {"task": {"taskId": "t1"}, "type": "start_task"}) is settled
    assert reduce_work_phase(settled, {"result": "second", "type": "settle"}) is settled


# describe("recoverInterruptedBatch")

default_facts: InterruptedCallFacts = {
    "hasAttemptOutcome": False,
    "interactionAccepted": False,
    "interactionSettled": False,
    "projectionCallStatus": "requested",
    "started": False,
}


def test_stops_the_batch_when_a_non_driver_call_already_started() -> None:
    decision = recover_interrupted_batch(
        {
            "c1": work_of({"kind": "pending"}),
            "c2": work_of({"approval": {"interactionId": "i2"}, "kind": "awaiting_approval"}),
        },
        lambda call_id: {**default_facts, "started": call_id == "c1"},
    )
    assert decision == {"disposition": "stop", "reason": "started_call", "updates": []}


def test_does_not_treat_a_started_running_driver_call_as_an_interrupted_started_call() -> None:
    decision = recover_interrupted_batch(
        {"c1": work_of({"driver": DRIVER, "kind": "running_driver"})},
        lambda _: {**default_facts, "started": True},
    )
    assert decision == {"disposition": "keep", "reason": "unchanged", "updates": []}


def test_keeps_the_batch_unchanged_when_no_approval_or_approved_call_settled() -> None:
    decision = recover_interrupted_batch(
        {
            "c1": work_of({"approval": {"interactionId": "i1"}, "kind": "awaiting_approval"}),
            "c2": work_of({"kind": "ready"}),
        },
        lambda _: default_facts,
    )
    assert decision == {"disposition": "keep", "reason": "unchanged", "updates": []}


def test_promotes_an_accepted_unstarted_approval_to_ready_and_keeps_the_batch_live() -> None:
    decision = recover_interrupted_batch(
        {"c1": work_of({"approval": {"interactionId": "i1"}, "kind": "awaiting_approval"})},
        lambda _: {
            **default_facts,
            "interactionAccepted": True,
            "interactionSettled": True,
            "projectionCallStatus": "requested",
        },
    )
    assert decision == {
        "disposition": "keep",
        "reason": "still_live",
        "updates": [{"action": "mark_ready", "callId": "c1"}],
    }


def test_settles_an_accepted_approval_when_its_call_is_no_longer_requested_or_already_has_an_outcome() -> (  # noqa: E501
    None
):
    settled_call_decision = recover_interrupted_batch(
        {"c1": work_of({"approval": {"interactionId": "i1"}, "kind": "awaiting_approval"})},
        lambda _: {
            **default_facts,
            "interactionAccepted": True,
            "interactionSettled": True,
            "projectionCallStatus": "settled",
        },
    )
    assert settled_call_decision == {
        "disposition": "stop",
        "reason": "no_live_work",
        "updates": [{"action": "settle_approval", "callId": "c1"}],
    }

    outcome_decision = recover_interrupted_batch(
        {"c1": work_of({"approval": {"interactionId": "i1"}, "kind": "awaiting_approval"})},
        lambda _: {
            **default_facts,
            "hasAttemptOutcome": True,
            "interactionAccepted": True,
            "interactionSettled": True,
            "projectionCallStatus": "requested",
        },
    )
    assert outcome_decision == {
        "disposition": "stop",
        "reason": "no_live_work",
        "updates": [{"action": "settle_approval", "callId": "c1"}],
    }


def test_stops_the_batch_when_all_settled_approvals_leave_only_pending_or_settled_work() -> None:
    decision = recover_interrupted_batch(
        {
            "c1": work_of({"approval": {"interactionId": "i1"}, "kind": "awaiting_approval"}),
            "c2": work_of({"kind": "pending"}),
        },
        lambda call_id: {
            **default_facts,
            "interactionAccepted": False,
            "interactionSettled": call_id == "c1",
        },
    )
    assert decision == {
        "disposition": "stop",
        "reason": "no_live_work",
        "updates": [{"action": "settle_approval", "callId": "c1"}],
    }


def test_settles_finished_ready_sign_in_calls_while_keeping_sibling_live_work_open() -> None:
    decision = recover_interrupted_batch(
        {
            "c1": work_of({"interactionId": "i1", "kind": "ready"}),
            "c2": work_of(
                {"interactionId": "i2", "kind": "awaiting_sign_in", "signIns": [{"name": "slack"}]}
            ),
            "c3": work_of({"approval": {"interactionId": "i3"}, "kind": "awaiting_approval"}),
        },
        lambda call_id: {
            **default_facts,
            "hasAttemptOutcome": call_id == "c1",
            "projectionCallStatus": "settled" if call_id == "c2" else "requested",
        },
    )
    assert decision == {
        "disposition": "keep",
        "reason": "still_live",
        "updates": [
            {"action": "settle_approved", "callId": "c1"},
            {"action": "settle_approved", "callId": "c2"},
        ],
    }
