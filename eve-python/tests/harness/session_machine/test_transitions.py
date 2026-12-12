"""Port of ``harness/session-machine/transitions.test.ts``.

Cases that use ``harness/hitl/approvals.py`` or ``harness/hitl/responders.py`` run once those
modules exist and skip until then. Cases built on ``execution/``, ``hosts/workflow`` or
``backcompat/v26`` code, which is not ported yet, skip.
"""

from collections.abc import Callable, Mapping, Sequence
from types import ModuleType
from typing import Any

import pytest

from eve_python.harness.facts import session_ended_facts
from eve_python.harness.hitl.requests import read_hitl_state
from eve_python.harness.session_machine.cascade import cascade
from eve_python.harness.session_machine.commit import (
    drop_closed_records,
    save_transition,
    session_view,
)
from eve_python.harness.session_machine.host_transitions import (
    forwarded_share_id,
    match_sign_ins,
    relay,
    route_answer,
    stop_interrupted_steps,
)
from eve_python.harness.session_machine.state import Batch
from eve_python.harness.session_machine.suspended_steps import create_batch
from eve_python.harness.session_machine.transitions import (
    CANCELLED_CALL_RESULT,
    await_sign_ins,
    call_sign_ins_settled_commit,
    cancel,
    clear,
    clear_queued_client_context,
    complete_sign_in,
    controlled,
    discard_attempt,
    fail,
    runnable_calls,
    settle,
)
from eve_python.harness.session_machine.view import SessionView, stored_projection
from eve_python.protocol.events.checker import create_stream_checker
from eve_python.protocol.events.json import js_stringify
from eve_python.protocol.projection import initial_session_projection
from eve_python.shared.client_context import attach_client_context, read_client_context
from eve_python.testing.matchers import match_object
from eve_python.testing.session_machine import with_open_turn, with_published, with_queued_input

BASE: dict[str, Any] = {
    "compaction": {},
    "continuationToken": "test",
    "history": [],
    "sessionId": "session-1",
}
turn_id = "turn_0"
run_id = f"test_{turn_id}_0"

UNPORTED_EXECUTION = "uses execution/, hosts/workflow and backcompat/v26 code not ported yet"


def approvals() -> ModuleType:
    return pytest.importorskip(
        "eve_python.harness.hitl.approvals", reason="harness/hitl/approvals.py is not ported yet"
    )


def responders() -> ModuleType:
    return pytest.importorskip(
        "eve_python.harness.hitl.responders", reason="harness/hitl/responders.py is not ported yet"
    )


def view_of(session: Mapping[str, Any]) -> SessionView:
    return session_view(stored_projection(session.get("state")), session.get("state"))


def running_call() -> dict[str, Any]:
    return with_published(
        with_open_turn(BASE, {"sequence": 0, "stepIndex": 0, "turnId": turn_id}),
        [
            {
                "data": {
                    "callId": "probe",
                    "capability": {"kind": "tool", "name": "auth-probe"},
                    "owner": {"runId": run_id},
                },
                "scope": {"runId": run_id, "turnId": turn_id},
                "type": "call.requested",
            },
            {"data": {"callId": "probe"}, "scope": {"turnId": turn_id}, "type": "call.started"},
        ],
    )


class TestTheBudgetPrompt:
    def test_refuses_an_answer_that_is_neither_continue_nor_stop_and_keeps_asking(self) -> None:
        settle_limit = approvals().settle_limit
        interaction_id = "budget-1"
        asked = with_published(
            with_open_turn(BASE, {"sequence": 0, "stepIndex": 0, "turnId": turn_id}),
            [
                {
                    "data": {
                        "interactionId": interaction_id,
                        "request": {
                            "kind": "budget",
                            "options": [{"id": "continue", "label": "Continue"}],
                            "prompt": "?",
                        },
                        "subject": {"turnId": turn_id},
                    },
                    "scope": {"turnId": turn_id},
                    "type": "interaction.opened",
                }
            ],
        )
        answered = with_published(
            asked,
            [
                {"data": {"deliveryId": "d_1"}, "type": "delivery.admitted"},
                {
                    "data": {
                        "deliveryId": "d_1",
                        "interactionId": interaction_id,
                        "responseId": "r_1",
                        "value": {"optionId": "maybe"},
                    },
                    "type": "response.submitted",
                },
                {"data": {"responseId": "r_1"}, "type": "response.admitted"},
            ],
        )
        settled = settle_limit(view_of(answered))

        assert settled.get("limit") is None
        assert len(settled["events"]) == 1
        match_object(
            settled["events"][0],
            {"data": {"outcome": "refused", "responseId": "r_1"}, "type": "response.settled"},
        )


class TestRequireSignIn:
    def test_keeps_a_sign_in_call_open_and_binds_its_rechecked_approval_to_the_original_requester(
        self,
    ) -> None:
        hitl = approvals()
        check_responders = responders().check_responders
        session = running_call()
        base = view_of(session)
        view: Any = {
            **base,
            "turn": {
                **base["turn"],
                "batches": [
                    create_batch(
                        event={"sequence": 0, "stepIndex": 0, "turnId": turn_id},
                        messages=[
                            {
                                "content": [
                                    {
                                        "input": {},
                                        "toolCallId": "probe",
                                        "toolName": "auth-probe",
                                        "type": "tool-call",
                                    }
                                ],
                                "role": "assistant",
                            }
                        ],
                    )
                ],
            },
        }
        challenge = {
            "attemptId": "attempt-1",
            "challenge": {"url": "https://example.test/sign-in"},
            "hookUrl": "https://example.test/callback",
            "name": "auth-probe",
        }
        call = {"callId": "probe", "input": {}, "toolName": "auth-probe"}
        requester = {
            "attributes": {},
            "authenticator": "test-idp",
            "principalId": "user-1",
            "principalType": "user",
        }
        required = hitl.require_sign_in(
            view,
            calls=[{"call": call, "connections": ["auth-probe"]}],
            challenges=[challenge],
            requester=requester,
        )
        events, turn = required["events"], required["turn"]

        assert [event["type"] for event in events] == ["interaction.opened"]
        match_object(
            turn["batches"][0]["work"][call["callId"]],
            {
                "call": {"input": call["input"], "toolName": call["toolName"]},
                "phase": {"kind": "awaiting_sign_in", "signIns": [challenge]},
            },
        )
        assert accepted(session, events) == []

        rechecked = hitl.ask_rechecked_approvals(
            {**view, "turn": turn},
            requests=[
                {
                    "call": call,
                    "callerOnly": True,
                    "interactionId": "rechecked-approval",
                    "request": {"kind": "approval", "prompt": "Approve?"},
                }
            ],
            response_auth_required_request_ids=[],
        )
        waiting = view_of(with_published(save_transition(session, rechecked), rechecked["events"]))
        result = check_responders(
            waiting,
            {
                "answers": [
                    {
                        "deliveryId": "delivery-other-user",
                        "interactionId": "rechecked-approval",
                        "optionId": "approve",
                        "responder": {**requester, "principalId": "user-2"},
                        "responseId": "other-user",
                    },
                    {
                        "deliveryId": "delivery-requester",
                        "interactionId": "rechecked-approval",
                        "optionId": "approve",
                        "responder": requester,
                        "responseId": "requester",
                    },
                ]
            },
            0,
            None,
        )
        assert result["admit"] == ["requester"]
        assert result["refused"] == [
            {
                "responseId": "other-user",
                "reason": "Only the person who requested this action can respond to this approval.",
            }
        ]


class TestSessionEndedFacts:
    def test_starts_a_session_that_ends_before_it_started_so_the_end_has_something_to_end(
        self,
    ) -> None:
        facts = session_ended_facts(initial_session_projection(), outcome="failed")
        assert [event["type"] for event in facts] == ["session.started", "session.ended"]

    def test_doesn_t_start_a_session_twice(self) -> None:
        projection = stored_projection(running_call().get("state"))
        facts = session_ended_facts(projection, outcome="completed")
        assert [event for event in facts if event["type"] == "session.started"] == []


def busy_turn() -> dict[str, Any]:
    return with_published(
        with_open_turn(BASE, {"sequence": 0, "stepIndex": 0, "turnId": turn_id}),
        [
            {
                "data": {
                    "callId": "tool",
                    "capability": {"kind": "tool", "name": "lookup"},
                    "owner": {"runId": run_id},
                },
                "scope": {"runId": run_id, "turnId": turn_id},
                "type": "call.requested",
            },
            {"data": {"callId": "tool"}, "scope": {"turnId": turn_id}, "type": "call.started"},
            {
                "data": {
                    "callId": "agent",
                    "capability": {"kind": "agent", "name": "helper"},
                    "owner": {"runId": run_id},
                },
                "scope": {"runId": run_id, "turnId": turn_id},
                "type": "call.requested",
            },
            {
                "data": {
                    "kind": "agent",
                    "name": "helper",
                    "startedBy": {"callId": "agent"},
                    "taskId": "task-1",
                },
                "scope": {"turnId": turn_id},
                "type": "task.started",
            },
            {
                "data": {"callId": "agent", "taskId": "task-1"},
                "scope": {"turnId": turn_id},
                "type": "call.started",
            },
            {
                "data": {
                    "interactionId": "approval-1",
                    "request": {"kind": "approval", "prompt": "Approve?"},
                    "subject": {"callId": "tool"},
                },
                "scope": {"turnId": turn_id},
                "type": "interaction.opened",
            },
        ],
    )


def settled_by(events: Sequence[Mapping[str, Any]]) -> dict[str, str]:
    settled: dict[str, str] = {}
    for event in events:
        if "outcome" not in event["data"]:
            continue
        id = next((value for key, value in event["data"].items() if key.endswith("Id")), None)
        settled[f"{event['type']}:{'' if id is None else id}"] = str(event["data"]["outcome"])
    return settled


def committed(
    view: SessionView, decide: Callable[[SessionView], Mapping[str, Any]]
) -> list[dict[str, Any]]:
    return cascade(view["projection"]["view"], decide(view)["events"])


class TestClosingWhatATurnLeavesOpen:
    def test_fails_the_turn_with_its_run_and_calls_keeping_the_task_that_outlives_it(
        self,
    ) -> None:
        events = committed(
            view_of(busy_turn()), lambda view: fail(view, code="BOOM", message="It broke.")
        )

        match_object(
            settled_by(events),
            {
                "call.settled:tool": "interrupted",
                "interaction.settled:approval-1": "interrupted",
                "model.settled:test_turn_0_0": "failed",
                "turn.settled:turn_0": "failed",
            },
        )
        assert any(event["type"] == "task.ended" for event in events) is False
        for type in ["model.settled", "turn.settled"]:
            match_object(
                next(event for event in events if event["type"] == type),
                {"data": {"error": {"code": "BOOM", "message": "It broke."}}},
            )

    def test_cancels_the_turn_interrupting_what_it_asked_and_stopping_its_work(self) -> None:
        events = committed(
            view_of(busy_turn()), lambda view: cancel(view, cause={"deliveryId": "cancel-1"})
        )

        match_object(
            settled_by(events),
            {
                "call.settled:tool": "interrupted",
                "interaction.settled:approval-1": "interrupted",
                "turn.settled:turn_0": "cancelled",
            },
        )
        match_object(
            next(event for event in events if event["type"] == "turn.settled"),
            {"data": {"cause": {"deliveryId": "cancel-1"}}},
        )

    def test_abandons_a_retried_attempt_s_run_and_calls_and_interrupts_a_steered_one_s(
        self,
    ) -> None:
        retried = committed(
            view_of(busy_turn()),
            lambda view: discard_attempt(view, ending="retried", run_id=run_id),
        )
        match_object(
            settled_by(retried),
            {"call.settled:tool": "abandoned", "model.settled:test_turn_0_0": "abandoned"},
        )

        steered = committed(
            view_of(busy_turn()),
            lambda view: discard_attempt(view, ending="steered", run_id=run_id),
        )
        match_object(
            settled_by(steered),
            {"call.settled:tool": "interrupted", "model.settled:test_turn_0_0": "completed"},
        )

    def test_ends_the_session_with_everything_it_left_open_the_task_too_its_turn_didn_t_fail(
        self,
    ) -> None:
        projection = stored_projection(busy_turn().get("state"))
        facts = cascade(projection["view"], session_ended_facts(projection, outcome="failed"))

        match_object(
            settled_by(facts),
            {
                "session.ended:": "failed",
                "task.ended:task-1": "cancelled",
                "turn.settled:turn_0": "cancelled",
            },
        )
        assert facts[-1]["type"] == "session.ended"

    def test_commits_each_closure_as_one_line_the_contract_accepts(self) -> None:
        session = busy_turn()
        seed = stored_projection(session.get("state"))["view"]
        for events in [
            committed(view_of(session), lambda view: fail(view, code="BOOM", message="It broke.")),
            committed(view_of(session), lambda view: cancel(view)),
            cascade(
                seed,
                session_ended_facts(stored_projection(session.get("state")), outcome="completed"),
            ),
        ]:
            checker = create_stream_checker(seed=seed)
            assert (
                checker.check({"at": "2026-10-09T00:00:00.000Z", "facts": events}, seed["position"])
                == []
            )


GITHUB_CALLBACK: dict[str, Any] = {
    "attemptId": "github-1",
    "challenge": {},
    "hookUrl": "https://example.test/cb",
    "name": "github",
}


def waiting_turn() -> dict[str, Any]:
    return with_published(
        with_open_turn(BASE, {"sequence": 0, "stepIndex": 0, "turnId": turn_id}),
        [
            {
                "data": {
                    "callId": "tool",
                    "capability": {"kind": "tool", "name": "deploy"},
                    "owner": {"runId": run_id},
                },
                "scope": {"runId": run_id, "turnId": turn_id},
                "type": "call.requested",
            },
            {
                "data": {
                    "interactionId": "approval-1",
                    "request": {"kind": "approval", "prompt": "Approve deploy?"},
                    "subject": {"callId": "tool"},
                },
                "scope": {"turnId": turn_id},
                "type": "interaction.opened",
            },
            {
                "data": {
                    "interactionId": "github-1",
                    "request": {
                        "kind": "sign-in",
                        "prompt": "Sign in to GitHub",
                        "signIn": {"callbackUrl": "https://example.test/cb", "name": "github"},
                    },
                    "subject": {"turnId": turn_id},
                },
                "scope": {"turnId": turn_id},
                "type": "interaction.opened",
            },
        ],
    )


def accepted(session: Mapping[str, Any], events: Sequence[Mapping[str, Any]]) -> list[Any]:
    seed = stored_projection(session.get("state"))["view"]
    return create_stream_checker(seed=seed).check(
        {"at": "2026-10-10T00:00:00.000Z", "facts": list(events)}, seed["position"]
    )


class TestControlsAndCallbacksAsDeliveries:
    def test_admits_a_cancel_ends_the_turn_naming_it_and_applies_it_in_one_commit(self) -> None:
        session = waiting_turn()
        delivery: Any = {"deliveryId": "cancel-1", "principal": {"id": "alice", "type": "user"}}
        events = committed(
            view_of(session),
            lambda view: controlled(delivery, "cancel", lambda cause: cancel(view, cause=cause)),
        )

        assert events[0] == {
            "data": {
                "deliveryId": "cancel-1",
                "principal": delivery["principal"],
                "source": {"control": "cancel"},
            },
            "type": "delivery.admitted",
        }
        match_object(
            next(event for event in events if event["type"] == "turn.settled"),
            {"data": {"cause": {"deliveryId": "cancel-1"}, "outcome": "cancelled"}},
        )
        assert events[-1] == {
            "data": {"deliveryId": "cancel-1", "outcome": "applied"},
            "type": "delivery.settled",
        }
        assert accepted(session, events) == []

    def test_clears_by_closing_the_turn_and_withdrawing_its_requests_before_an_empty_selection(
        self,
    ) -> None:
        session = waiting_turn()
        transition = clear(view_of(session), cause={"deliveryId": "clear-1"})
        events = cascade(view_of(session)["projection"]["view"], transition["events"])
        saved = save_transition(with_published(session, events), transition)
        cleared = drop_closed_records(saved, stored_projection(saved.get("state")))
        assert read_hitl_state(cleared.get("state"))["signIns"] == []
        assert read_hitl_state(cleared.get("state"))["responders"] == {}

        match_object(
            settled_by(events),
            {
                "interaction.settled:approval-1": "interrupted",
                "interaction.settled:github-1": "interrupted",
                "turn.settled:turn_0": "cancelled",
            },
        )
        match_object(
            events[-1],
            {
                "data": {"kind": "clear", "outcome": "completed", "selects": None},
                "type": "context.settled",
            },
        )
        assert accepted(session, events) == []

    @pytest.mark.parametrize("control", ["cancel", "clear"])
    def test_settles_input_the_turn_queued_but_never_read_as_ignored(self, control: str) -> None:
        admitted = with_published(
            waiting_turn(),
            [
                {"data": {"deliveryId": "d-typed"}, "type": "delivery.admitted"},
                {"data": {"deliveryId": "d-kept"}, "type": "delivery.admitted"},
                {
                    "data": {"deliveryId": "d-kept", "parts": [], "turnId": turn_id},
                    "type": "delivery.consumed",
                },
            ],
        )
        queued = with_queued_input(
            admitted,
            {
                "deliveries": [
                    {"deliveryId": "d-typed", "parts": []},
                    {"deliveryId": "d-kept", "parts": []},
                ],
                "message": "approve",
            },
        )
        view = view_of(queued)
        transition = cancel(view) if control == "cancel" else clear(view)
        events = cascade(view["projection"]["view"], transition["events"])

        match_object(
            settled_by(events),
            {"delivery.settled:d-typed": "ignored", "delivery.settled:d-kept": "handled"},
        )
        assert "queued" not in transition["turn"]
        assert accepted(queued, events) == []

    def test_completes_a_responder_s_sign_in_from_its_callback_without_recording_the_provider_s_payload(  # noqa: E501
        self,
    ) -> None:
        session = waiting_turn()
        events = complete_sign_in(
            view_of(session),
            completions=[{**GITHUB_CALLBACK, "candidateId": "answer-1"}],
            declined=set(),
        )["events"]

        assert [event["type"] for event in events] == [
            "delivery.admitted",
            "response.submitted",
            "response.settled",
            "interaction.settled",
            "delivery.settled",
        ]
        assert events[1]["data"] == {
            "deliveryId": "callback_github-1",
            "interactionId": "github-1",
            "responseId": "response_callback_github-1",
        }
        match_object(
            events[3],
            {
                "data": {
                    "cause": {"responseId": "response_callback_github-1"},
                    "outcome": "accepted",
                }
            },
        )
        assert accepted(session, events) == []

    def test_settles_a_sign_in_that_no_call_owns_accepted_from_its_callback(self) -> None:
        events = complete_sign_in(
            view_of(waiting_turn()), completions=[GITHUB_CALLBACK], declined=set()
        )["events"]
        match_object(
            next(event for event in events if event["type"] == "interaction.settled")["data"],
            {"outcome": "accepted"},
        )

    def test_settles_a_sign_in_that_no_call_owns_declined_from_a_refused_callback(self) -> None:
        events = complete_sign_in(
            view_of(waiting_turn()),
            completions=[GITHUB_CALLBACK],
            declined={GITHUB_CALLBACK["attemptId"]},
        )["events"]
        match_object(
            next(event for event in events if event["type"] == "interaction.settled")["data"],
            {"outcome": "declined", "reason": "access_denied"},
        )

    def test_ignores_a_callback_for_a_sign_in_that_already_ended(self) -> None:
        events = complete_sign_in(view_of(BASE), completions=[GITHUB_CALLBACK], declined=set())[
            "events"
        ]
        assert events == []


def sign_in(name: str) -> dict[str, Any]:
    return {
        "attemptId": f"{name}-1",
        "challenge": {},
        "hookUrl": f"https://example.test/{name}",
        "name": name,
    }


def stopped_call(call_id: str, connection: str) -> dict[str, Any]:
    return {
        "call": {"callId": call_id, "input": {"service": "api"}, "toolName": "deploy"},
        "connections": [connection],
    }


def stopped_on_sign_ins(
    call_ids: Sequence[str], connections: Sequence[str]
) -> tuple[dict[str, Any], Batch, SessionView]:
    session = with_published(
        with_open_turn(BASE, {"sequence": 0, "stepIndex": 0, "turnId": turn_id}),
        [
            *(
                event
                for call_id in call_ids
                for event in [
                    {
                        "data": {
                            "callId": call_id,
                            "capability": {"kind": "tool", "name": "deploy"},
                            "owner": {"runId": run_id},
                        },
                        "scope": {"runId": run_id, "turnId": turn_id},
                        "type": "call.requested",
                    },
                    {
                        "data": {"callId": call_id},
                        "scope": {"turnId": turn_id},
                        "type": "call.started",
                    },
                ]
            ),
            *(
                {
                    "data": {
                        "interactionId": f"{name}-1",
                        "request": {
                            "kind": "sign-in",
                            "prompt": f"Sign in to {name}",
                            "signIn": {"name": name},
                        },
                        "subject": {"turnId": turn_id},
                    },
                    "scope": {"turnId": turn_id},
                    "type": "interaction.opened",
                }
                for name in connections
            ),
        ],
    )
    step = await_sign_ins(
        create_batch(
            event={"sequence": 0, "stepIndex": 0, "turnId": turn_id},
            messages=[
                {
                    "content": [
                        {
                            "input": {"service": "api"},
                            "toolCallId": call_id,
                            "toolName": "deploy",
                            "type": "tool-call",
                        }
                        for call_id in call_ids
                    ],
                    "role": "assistant",
                }
            ],
        ),
        challenges=[sign_in(name) for name in connections],  # type: ignore[misc]
        stopped=[
            stopped_call(call_id, connections[index]) for index, call_id in enumerate(call_ids)
        ],
    )
    base = view_of(session)
    view: Any = {
        **base,
        "signIns": [sign_in(name) for name in connections],
        "turn": {**base["turn"], "batches": [step]},
    }
    return session, step, view


class TestSettle:
    def test_settles_and_counts_the_spend_only_of_a_call_the_view_still_records(self) -> None:
        base = view_of(running_call())
        results: list[Any] = [
            {
                "part": {
                    "output": {"type": "text", "value": "done"},
                    "toolCallId": call_id,
                    "toolName": "auth-probe",
                    "type": "tool-result",
                },
                "result": {
                    "callId": call_id,
                    "kind": "tool-result",
                    "output": "done",
                    "toolName": "auth-probe",
                },
                "usage": {
                    "cacheReadTokens": 0,
                    "cacheWriteTokens": 0,
                    "inputTokens": 5,
                    "outputTokens": 1,
                },
            }
            for call_id in ["probe", "pruned"]
        ]
        view: Any = {
            **base,
            "turn": {
                **base["turn"],
                "batches": [
                    create_batch(
                        event={"sequence": 0, "stepIndex": 0, "turnId": turn_id},
                        messages=[
                            {
                                "content": [
                                    {
                                        "input": {},
                                        "toolCallId": entry["part"]["toolCallId"],
                                        "toolName": "auth-probe",
                                        "type": "tool-call",
                                    }
                                    for entry in results
                                ],
                                "role": "assistant",
                            }
                        ],
                    )
                ],
            },
        }

        settled = settle(view, results=results)
        events, history = settled["events"], settled.get("history")
        commit = history["append"] if history is not None and "append" in history else []

        assert len(commit[-1]["content"]) == 2
        match_object(
            events,
            [
                {"data": {"callId": "probe"}, "type": "call.settled"},
                {"data": {"owner": {"callId": "probe"}}, "type": "usage.recorded"},
            ],
        )
        assert len(events) == 2

    def test_keeps_a_settled_call_s_first_result_for_the_model_as_the_projection_does(
        self,
    ) -> None:
        def tool_call(tool_call_id: str) -> dict[str, Any]:
            return {
                "input": {},
                "toolCallId": tool_call_id,
                "toolName": "auth-probe",
                "type": "tool-call",
            }

        def result_of(value: str) -> Any:
            return {
                "part": {
                    "output": {"type": "text", "value": value},
                    "toolCallId": "probe",
                    "toolName": "auth-probe",
                    "type": "tool-result",
                }
            }

        base = view_of(running_call())
        batch = create_batch(
            event={"sequence": 0, "stepIndex": 0, "turnId": turn_id},
            messages=[{"content": [tool_call("probe"), tool_call("later")], "role": "assistant"}],
        )
        first = settle(
            {**base, "turn": {**base["turn"], "batches": [batch]}},  # type: ignore[typeddict-item]
            results=[result_of("first")],
        )
        settled = with_published(save_transition(running_call(), first), first["events"])

        again = settle(view_of(settled), results=[result_of("second")])

        assert again["events"] == []
        match_object(
            again["turn"]["batches"][0]["work"]["probe"]["phase"],
            {"kind": "settled", "result": {"value": "first"}},
        )


class TestCallsASignInStopped:
    def test_runs_each_call_once_its_own_sign_ins_call_back_and_leaves_success_reporting_to_the_call(  # noqa: E501
        self,
    ) -> None:
        session, step, view = stopped_on_sign_ins(["call-1", "call-2"], ["google", "slack"])

        def runnable(at: SessionView) -> list[str]:
            return [entry["call"]["callId"] for entry in runnable_calls(at, step)]

        assert [
            call_id
            for call_id, work in step["work"].items()
            if work["phase"]["kind"] == "awaiting_sign_in"
        ] == ["call-1", "call-2"]
        assert runnable(view) == []

        matched: Any = {
            **view,
            "signIns": match_sign_ins(view, attempt_ids=["google-1"])["signIns"],
        }
        assert (
            complete_sign_in(matched, completions=[sign_in("google")], declined=set())["events"]  # type: ignore[list-item]
            == []
        )
        assert runnable(matched) == ["call-1"]

        first, second = [
            {
                "call": {"callId": call_id, **work["call"]},
                **(
                    {"signIns": work["phase"]["signIns"]}
                    if work["phase"]["kind"] == "awaiting_sign_in"
                    else {}
                ),
            }
            for call_id, work in step["work"].items()
        ]

        def call_sign_ins_settled(*args: Any) -> list[dict[str, Any]]:
            return call_sign_ins_settled_commit(*args) or []

        accepted_ = call_sign_ins_settled(matched, first)
        assert [event["type"] for event in accepted_] == [
            "delivery.admitted",
            "response.submitted",
            "response.settled",
            "interaction.settled",
            "delivery.settled",
        ]
        match_object(settled_by(accepted_), {"interaction.settled:google-1": "accepted"})
        assert accepted(session, accepted_) == []

        failed = call_sign_ins_settled(
            matched, second, {"reason": "invalid_grant", "retryable": False}
        )
        assert next(event for event in failed if event["type"] == "interaction.settled")[
            "data"
        ] == {
            "cause": {"responseId": "response_callback_slack-1"},
            "interactionId": "slack-1",
            "outcome": "failed",
            "reason": "invalid_grant",
            "response": {"retryable": False},
        }
        assert accepted(session, failed) == []

        declined = complete_sign_in(
            matched,
            completions=[sign_in("slack")],  # type: ignore[list-item]
            declined={"slack-1"},
        )["events"]
        match_object(
            next(event for event in declined if event["type"] == "interaction.settled")["data"],
            {"interactionId": "slack-1", "outcome": "declined", "reason": "access_denied"},
        )
        assert accepted(session, declined) == []
        after_decline = view_of(with_published(session, declined))
        assert call_sign_ins_settled(after_decline, second) == []

    def test_keeps_the_approval_of_an_approved_call_that_a_sign_in_stops_again(self) -> None:
        stopped = stopped_call("call-1", "google")
        step: Any = {
            "assistant": [
                {
                    "content": [
                        {
                            "input": {},
                            "toolCallId": "call-1",
                            "toolName": "deploy",
                            "type": "tool-call",
                        }
                    ],
                    "role": "assistant",
                }
            ],
            "key": {"sequence": 0, "stepIndex": 0, "turnId": turn_id},
            "work": {
                "call-1": {
                    "call": {
                        "input": stopped["call"]["input"],
                        "toolName": stopped["call"]["toolName"],
                    },
                    "phase": {"interactionId": "approval-1", "kind": "ready"},
                }
            },
        }
        next = await_sign_ins(step, challenges=[sign_in("google")], stopped=[stopped])  # type: ignore[list-item]
        match_object(
            next["work"]["call-1"],
            {
                "call": {
                    "input": stopped["call"]["input"],
                    "toolName": stopped["call"]["toolName"],
                },
                "phase": {
                    "interactionId": "approval-1",
                    "kind": "awaiting_sign_in",
                    "signIns": [sign_in("google")],
                },
            },
        )

    def test_cancels_the_call_a_sign_in_stopped_with_its_turn_answering_it_as_cancelled(
        self,
    ) -> None:
        _, _, view = stopped_on_sign_ins(["call-1"], ["google"])
        transition = cancel(view)

        match_object(
            settled_by(committed(view, lambda _view: transition)),
            {
                "call.settled:call-1": "interrupted",
                "interaction.settled:google-1": "interrupted",
                "turn.settled:turn_0": "cancelled",
            },
        )
        assert transition["turn"]["batches"] == []
        assert CANCELLED_CALL_RESULT in js_stringify(transition.get("history"))


def subagent_payload(
    call_id: str, events: Sequence[Mapping[str, Any]], *, child: str = "child-1", name: str
) -> dict[str, Any]:
    return {
        "kind": "subagent-interaction",
        "callId": call_id,
        "childSessionId": child,
        "subagentName": name,
        "events": list(events),
    }


REMOTE_QUESTION: dict[str, Any] = {
    "type": "interaction.opened",
    "data": {
        "interactionId": "remote",
        "request": {"kind": "question", "prompt": "Continue?"},
        "subject": {"turnId": "child-turn"},
    },
}


class TestRoutingAnswers:
    def test_ignores_a_child_settlement_for_a_local_request_or_another_call_s_mirror(
        self,
    ) -> None:
        parent = running_call()
        mirror = with_published(
            parent,
            relay(
                view_of(parent),
                payload=subagent_payload("probe", [REMOTE_QUESTION], name="deployer"),
            )["events"],
        )
        for session, interaction_id, call_id in [
            (waiting_turn(), "approval-1", "tool"),
            (mirror, "remote", "another-call"),
        ]:
            ending = relay(
                view_of(session),
                payload=subagent_payload(
                    call_id,
                    [
                        {
                            "type": "interaction.settled",
                            "data": {"interactionId": interaction_id, "outcome": "accepted"},
                        }
                    ],
                    name="deployer",
                ),
            )
            assert ending["events"] == []

    def test_mirrors_a_child_s_request_only_about_a_call_this_session_still_runs(self) -> None:
        parent = running_call()

        def asks(call_id: str) -> list[dict[str, Any]]:
            return relay(
                view_of(parent),
                payload=subagent_payload(call_id, [REMOTE_QUESTION], name="deployer"),
            )["events"]

        match_object(
            asks("probe"),
            [
                {
                    "data": {
                        "origin": {"interactionId": "remote", "sessionId": "child-1"},
                        "subject": {"callId": "probe"},
                    },
                    "type": "interaction.opened",
                }
            ],
        )
        assert len(asks("probe")) == 1
        assert asks("never-made") == []

    def test_keeps_mirroring_a_settled_call_while_its_serving_task_is_running(self) -> None:
        replied = with_published(
            busy_turn(),
            [
                {
                    "type": "call.settled",
                    "data": {"callId": "agent", "outcome": "completed", "output": {}},
                }
            ],
        )

        def asks(session: Mapping[str, Any]) -> list[dict[str, Any]]:
            return relay(
                view_of(session),
                payload=subagent_payload("agent", [REMOTE_QUESTION], name="helper"),
            )["events"]

        match_object(
            asks(replied),
            [{"type": "interaction.opened", "data": {"subject": {"callId": "agent"}}}],
        )
        ended = with_published(
            replied,
            [{"type": "task.ended", "data": {"taskId": "task-1", "outcome": "completed"}}],
        )
        assert asks(ended) == []

    def test_keeps_mirroring_a_later_call_a_running_task_took_after_that_call_settles(
        self,
    ) -> None:
        later = with_published(
            busy_turn(),
            [
                {
                    "type": "call.settled",
                    "data": {"callId": "agent", "outcome": "completed", "output": {}},
                },
                {
                    "data": {
                        "callId": "agent-2",
                        "capability": {"kind": "agent", "name": "helper"},
                        "owner": {"runId": run_id},
                    },
                    "scope": {"runId": run_id, "turnId": turn_id},
                    "type": "call.requested",
                },
                {
                    "data": {"callId": "agent-2", "taskId": "task-1"},
                    "scope": {"turnId": turn_id},
                    "type": "call.started",
                },
                {
                    "type": "call.settled",
                    "data": {"callId": "agent-2", "outcome": "completed", "output": {}},
                },
            ],
        )
        events = relay(
            view_of(later),
            payload=subagent_payload("agent-2", [REMOTE_QUESTION], child="child-2", name="helper"),
        )["events"]

        match_object(
            events,
            [{"type": "interaction.opened", "data": {"subject": {"callId": "agent-2"}}}],
        )

    def test_keeps_mirroring_a_running_task_s_questions_after_later_turns_prune_the_call_that_started_it(  # noqa: E501
        self,
    ) -> None:
        def end_turn(session: dict[str, Any], sequence: int) -> dict[str, Any]:
            turn = f"turn_{sequence}"
            run = f"test_{turn}_0"
            return with_published(
                session,
                [
                    {
                        "data": {"outcome": "completed", "runId": run},
                        "scope": {"runId": run, "turnId": turn},
                        "type": "model.settled",
                    },
                    {
                        "data": {"outcome": "completed", "turnId": turn},
                        "scope": {"turnId": turn},
                        "type": "turn.settled",
                    },
                ],
            )

        run = "test_turn_0_0"
        session = with_published(
            with_open_turn(BASE, {"sequence": 0, "stepIndex": 0, "turnId": "turn_0"}),
            [
                {
                    "data": {
                        "callId": "agent",
                        "capability": {"kind": "agent", "name": "helper"},
                        "owner": {"runId": run},
                    },
                    "scope": {"runId": run, "turnId": "turn_0"},
                    "type": "call.requested",
                },
                {
                    "data": {
                        "kind": "agent",
                        "name": "helper",
                        "startedBy": {"callId": "agent"},
                        "taskId": "task-1",
                    },
                    "scope": {"turnId": "turn_0"},
                    "type": "task.started",
                },
                {
                    "data": {"callId": "agent", "taskId": "task-1"},
                    "scope": {"turnId": "turn_0"},
                    "type": "call.started",
                },
                {
                    "data": {"callId": "agent", "outcome": "completed", "output": {}},
                    "type": "call.settled",
                },
            ],
        )
        session = end_turn(session, 0)
        for sequence in [1, 2]:
            session = end_turn(
                with_open_turn(
                    session, {"sequence": sequence, "stepIndex": 0, "turnId": f"turn_{sequence}"}
                ),
                sequence,
            )
        assert view_of(session)["projection"]["view"]["calls"].get("agent") is None

        events = relay(
            view_of(session), payload=subagent_payload("agent", [REMOTE_QUESTION], name="helper")
        )["events"]
        match_object(
            events,
            [{"type": "interaction.opened", "data": {"subject": {"callId": "agent"}}}],
        )

    def test_submits_a_forwarded_answer_only_for_an_open_request_and_a_delivery_it_knows(
        self,
    ) -> None:
        session = waiting_turn()
        events = route_answer(
            view_of(session),
            decided=[],
            deliveries=[{"deliveryId": "d-answer"}],
            forwarded=[
                {"deliveryId": "d-answer", "interactionId": "approval-1", "responseId": "r-1"},
                {"deliveryId": "d-answer", "interactionId": "gone", "responseId": "r-2"},
                {"deliveryId": "d-unknown", "interactionId": "approval-1", "responseId": "r-3"},
            ],
        )["events"]

        assert [event["data"] for event in events if event["type"] == "response.submitted"] == [
            {"deliveryId": "d-answer", "interactionId": "approval-1", "responseId": "r-1"}
        ]
        assert accepted(session, events) == []

    def test_withdraws_open_interactions_once_and_skips_already_decided_or_missing_ones(
        self,
    ) -> None:
        session = waiting_turn()
        decided = route_answer(
            view_of(session),
            decided=[
                {
                    "answer": {"interactionId": "approval-1", "optionId": "approve"},
                    "outcome": "accepted",
                }
            ],
            deliveries=[{"deliveryId": "d-answer"}],
            forwarded=[
                {"deliveryId": "d-answer", "interactionId": "approval-1", "responseId": "r-1"}
            ],
            withdrawn=["approval-1", "approval-1", "missing"],
        )["events"]
        assert [event for event in decided if event["type"] == "interaction.settled"] == [
            {
                "data": {
                    "cause": {"responseId": "r-1"},
                    "interactionId": "approval-1",
                    "outcome": "accepted",
                    "response": {"optionId": "approve"},
                },
                "type": "interaction.settled",
            }
        ]
        assert accepted(session, decided) == []

        withdrawn = committed(
            view_of(session),
            lambda view: route_answer(
                view,
                decided=[],
                deliveries=[{"deliveryId": "d-answer"}],
                forwarded=[
                    {"deliveryId": "d-answer", "interactionId": "approval-1", "responseId": "r-1"}
                ],
                withdrawn=["approval-1", "approval-1", "missing"],
            ),
        )
        responses = [event for event in withdrawn if event["type"] == "response.settled"]
        assert len(responses) == 1
        match_object(
            responses,
            [
                {
                    "data": {"outcome": "withdrawn", "reason": "asker-ended", "responseId": "r-1"},
                    "type": "response.settled",
                }
            ],
        )
        interactions = [event for event in withdrawn if event["type"] == "interaction.settled"]
        assert len(interactions) == 1
        match_object(
            interactions,
            [
                {
                    "data": {
                        "interactionId": "approval-1",
                        "outcome": "withdrawn",
                        "reason": "asker-ended",
                    },
                    "type": "interaction.settled",
                }
            ],
        )
        assert accepted(session, withdrawn) == []

    def test_admits_a_forwarded_answer_once_the_asker_admits_it_while_its_batch_waits(
        self,
    ) -> None:
        parent = running_call()
        mirrored = with_published(
            parent,
            relay(
                view_of(parent),
                payload=subagent_payload(
                    "probe",
                    [
                        {
                            "type": "interaction.opened",
                            "data": {
                                "interactionId": "approval-1",
                                "subject": {"turnId": "child-turn"},
                                "request": {"kind": "approval", "prompt": "Deploy?"},
                            },
                        }
                    ],
                    name="deployer",
                ),
            )["events"],
        )
        forwarded = with_published(
            mirrored,
            [
                {"data": {"deliveryId": "d-answer"}, "type": "delivery.admitted"},
                {
                    "data": {
                        "deliveryId": "d-answer",
                        "interactionId": "approval-1",
                        "responseId": "r-1",
                    },
                    "type": "response.submitted",
                },
            ],
        )

        def admitted(session: Mapping[str, Any], delivery_id: str) -> list[dict[str, Any]]:
            return relay(
                view_of(session),
                payload=subagent_payload(
                    "probe",
                    [
                        {
                            "data": {"deliveryId": delivery_id, "interactionId": "approval-1"},
                            "type": "response.admitted",
                        }
                    ],
                    name="deployer",
                ),
            )["events"]

        assert admitted(forwarded, "d-answer") == [
            {"data": {"responseId": "r-1"}, "type": "response.admitted"}
        ]
        assert accepted(forwarded, admitted(forwarded, "d-answer")) == []
        twice = with_published(forwarded, admitted(forwarded, "d-answer"))
        assert admitted(twice, "d-answer") == []


class TestCreditingTheAnswersThisSessionForwarded:
    interaction_id = "approval-1"

    def forwarded_twice(self, order: Sequence[str] = ("bob", "alice")) -> dict[str, Any]:
        parent = running_call()
        mirrored = with_published(
            parent,
            self.relayed(
                parent,
                [
                    {
                        "type": "interaction.opened",
                        "data": {
                            "interactionId": self.interaction_id,
                            "request": {"kind": "approval", "prompt": "Deploy?"},
                            "subject": {"turnId": "child-turn"},
                        },
                    }
                ],
            ),
        )
        return with_published(
            mirrored,
            [
                event
                for name in order
                for event in [
                    {"data": {"deliveryId": f"d-{name}"}, "type": "delivery.admitted"},
                    {
                        "data": {
                            "deliveryId": f"d-{name}",
                            "interactionId": self.interaction_id,
                            "responseId": f"r-{name}",
                        },
                        "type": "response.submitted",
                    },
                ]
            ],
        )

    def relayed(
        self,
        session: Mapping[str, Any],
        events: Sequence[Mapping[str, Any]],
        relays: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        return relay(
            view_of(session),
            relays=relays,
            payload=subagent_payload("probe", events, name="deployer"),
        )["events"]

    def credited(self, session: Mapping[str, Any]) -> dict[str, Any]:
        responses = view_of(session)["projection"]["view"]["responses"]
        out: dict[str, Any] = {}
        for id in ["r-bob", "r-alice"]:
            row = responses.get(id) or {}
            outcome = row.get("outcome")
            out[id] = outcome if outcome is not None else row.get("status")
        return out

    def refuses_bob(self, delivery_id: str | None = None) -> list[dict[str, Any]]:
        return [
            {
                "data": {
                    **({"deliveryId": delivery_id} if delivery_id is not None else {}),
                    "interactionId": self.interaction_id,
                    "outcome": "refused",
                },
                "type": "response.settled",
            }
        ]

    def test_refuses_and_credits_nothing_it_would_have_to_guess_from_a_child_that_names_no_delivery(
        self,
    ) -> None:
        session = self.forwarded_twice()
        assert self.relayed(session, self.refuses_bob()) == []
        assert self.relayed(session, self.refuses_bob("d-unknown")) == []
        settled = with_published(
            session,
            self.relayed(
                session,
                [
                    {
                        "data": {"interactionId": self.interaction_id, "outcome": "accepted"},
                        "type": "interaction.settled",
                    }
                ],
            ),
        )
        assert self.credited(settled) == {"r-alice": "withdrawn", "r-bob": "withdrawn"}

    def test_resolves_a_remote_child_s_answers_only_through_the_receipts_it_gave(self) -> None:
        session = self.forwarded_twice()
        remote = {"name": "deployer", "sessionId": "child-1", "url": "https://deployer.example"}
        relays = {
            self.interaction_id: {
                "childContinuationToken": "deployer-hook",
                "receipts": {"receipt-1": "d-alice"},
                "remote": remote,
            }
        }
        assert self.relayed(session, self.refuses_bob("d-bob"), relays) == []
        assert self.relayed(session, self.refuses_bob(forwarded_share_id("d-bob", 1)), relays) == []
        assert self.credited(
            with_published(session, self.relayed(session, self.refuses_bob("d-bob")))
        ) == {"r-alice": "submitted", "r-bob": "refused"}
        refused = with_published(
            session, self.relayed(session, self.refuses_bob("receipt-1"), relays)
        )
        assert self.credited(refused) == {"r-alice": "refused", "r-bob": "submitted"}

    def test_credits_nothing_from_an_older_child_that_names_its_own_response_as_the_cause(
        self,
    ) -> None:
        session = self.forwarded_twice()
        settled = with_published(
            session,
            self.relayed(
                session,
                [
                    {
                        "data": {
                            "cause": {"responseId": "response_d-bob_0"},
                            "interactionId": self.interaction_id,
                            "outcome": "accepted",
                        },
                        "type": "interaction.settled",
                    }
                ],
            ),
        )
        assert self.credited(settled) == {"r-alice": "withdrawn", "r-bob": "withdrawn"}
        interaction = view_of(settled)["projection"]["view"]["interactions"][self.interaction_id]
        assert interaction.get("cause") is None

    def test_credits_the_answer_the_child_applied_not_a_later_one_that_raced_it(self) -> None:
        pytest.skip(
            "uses relayedInteractionEvents from execution/hitl/interaction-relay.ts, not ported yet"
        )


class TestARemoteAgentSRelayedSignIn:
    def test_lets_a_subagent_s_own_sign_in_wait_on_the_card_for_the_same_grant(self) -> None:
        pytest.skip(UNPORTED_EXECUTION)

    def test_never_lets_a_remote_agent_claiming_a_subagent_s_call_settle_this_session_s_own_sign_in(
        self,
    ) -> None:
        pytest.skip(UNPORTED_EXECUTION)

    def test_never_lets_a_remote_agent_settle_a_subagent_s_mirrored_sign_in(self) -> None:
        pytest.skip(UNPORTED_EXECUTION)

    def test_settles_a_remote_agent_s_own_request_after_its_session_is_replaced(self) -> None:
        pytest.skip(UNPORTED_EXECUTION)

    @pytest.mark.parametrize("earlier_protocol", [None, 2])
    def test_answers_a_remote_agent_s_requests_under_its_own_ids_earlier_protocol(
        self, earlier_protocol: int | None
    ) -> None:
        pytest.skip(UNPORTED_EXECUTION)


class TestQueuedClientContextCleanup:
    def test_clears_turn_queued_when_only_client_context_is_queued_and_preserves_other_queued_fields_on_fail_and_clear(  # noqa: E501
        self,
    ) -> None:
        open = with_open_turn(BASE, {"sequence": 0, "stepIndex": 0, "turnId": turn_id})
        only_context = with_queued_input(open, attach_client_context({}, ["Page: /rows"]))
        with_message = with_queued_input(
            open, attach_client_context({"message": "Follow up"}, ["Page: /rows"])
        )

        assert clear_queued_client_context(view_of(only_context))["turn"].get("queued") is None
        cleared_with_message = clear_queued_client_context(view_of(with_message))["turn"].get(
            "queued"
        )
        assert cleared_with_message is not None
        assert cleared_with_message.get("message") == "Follow up"
        assert read_client_context(cleared_with_message) is None

        assert fail(view_of(only_context), code="ERR", message="boom")["turn"].get("queued") is None
        failed_with_message = fail(view_of(with_message), code="ERR", message="boom")["turn"].get(
            "queued"
        )
        assert failed_with_message is not None
        assert failed_with_message.get("message") == "Follow up"
        assert read_client_context(failed_with_message) is None


deploy_call: dict[str, Any] = {
    "callId": "deploy-1",
    "input": {"service": "billing"},
    "toolName": "deploy",
}
notify_call: dict[str, Any] = {"callId": "notify-1", "input": {}, "toolName": "notify"}


def parked_approvals(
    requests: Sequence[Mapping[str, Any]], *, separately: bool = False
) -> dict[str, Any]:
    ask_approvals = approvals().ask_approvals
    event = {"sequence": 0, "stepIndex": 0, "turnId": turn_id}
    session = with_published(
        with_open_turn(BASE, event),
        [
            {
                "data": {
                    "callId": request["call"]["callId"],
                    "capability": {"kind": "tool", "name": request["call"]["toolName"]},
                    "owner": {"runId": run_id},
                },
                "type": "call.requested",
            }
            for request in requests
        ],
    )
    asked = ask_approvals(
        view_of(session),
        event=event,
        messages=[
            {
                "content": [
                    {
                        "input": request["call"]["input"],
                        "toolCallId": request["call"]["callId"],
                        "toolName": request["call"]["toolName"],
                        "type": "tool-call",
                    }
                    for request in requests
                ],
                "role": "assistant",
            }
        ],
        requests=list(requests),
        tasks=[],
    )
    session = save_transition(session, asked)
    if separately:
        for fact in asked["events"]:
            session = with_published(session, [fact])
        return session
    return with_published(session, asked["events"])


class TestStopInterruptedSteps:
    def test_preserves_an_accepted_unstarted_approval_alongside_a_declined_sibling_with_responder_and_remembered_decisions(  # noqa: E501
        self,
    ) -> None:
        responder = {
            "attributes": {},
            "authenticator": "test-idp",
            "principalId": "alice",
            "principalType": "user",
        }
        session = parked_approvals(
            [
                {
                    "call": deploy_call,
                    "interactionId": "ask-deploy",
                    "remember": {"key": '["deploy","billing"]'},
                    "request": {"kind": "approval", "prompt": "Deploy billing?"},
                },
                {
                    "call": notify_call,
                    "interactionId": "ask-notify",
                    "remember": {"key": '["notify","all"]'},
                    "request": {"kind": "approval", "prompt": "Notify?"},
                },
            ]
        )
        session = with_published(
            session,
            [
                {
                    "data": {
                        "cause": {"responseId": "resp-deploy"},
                        "interactionId": "ask-deploy",
                        "outcome": "accepted",
                        "response": {"interactionId": "ask-deploy", "optionId": "approve"},
                    },
                    "type": "interaction.settled",
                },
                {
                    "data": {
                        "cause": {"responseId": "resp-notify"},
                        "interactionId": "ask-notify",
                        "outcome": "declined",
                        "response": {
                            "interactionId": "ask-notify",
                            "optionId": "deny",
                            "text": "Not yet",
                        },
                    },
                    "type": "interaction.settled",
                },
                {"data": {"callId": "notify-1", "outcome": "rejected"}, "type": "call.settled"},
            ],
        )

        result: Any = stop_interrupted_steps(
            {
                **view_of(session),
                "responders": {"resp-deploy": {"expiresAt": 10_000, "responder": responder}},
            },
            calls={"notify-1": {"name": "notify", "outcome": "rejected", "started": False}},
            settled_interactions={"ask-deploy", "ask-notify"},
        )

        assert result["stopped"] == []
        assert len(result["turn"]["batches"]) == 1
        kept = result["turn"]["batches"][0]
        match_object(
            kept["work"]["deploy-1"],
            {
                "call": {"input": deploy_call["input"], "toolName": deploy_call["toolName"]},
                "phase": {"interactionId": "ask-deploy", "kind": "ready", "responder": responder},
            },
        )
        assert kept["work"]["notify-1"]["phase"] == {
            "kind": "settled",
            "result": {
                "reason": 'Tool execution was denied. The person who denied it wrote: "Not yet"',
                "type": "execution-denied",
            },
        }
        assert result["turn"]["remembered"] == {
            '["deploy","billing"]': {"interactionId": "ask-deploy", "outcome": "accepted"},
            '["notify","all"]': {"interactionId": "ask-notify", "outcome": "declined"},
        }

    def test_keeps_a_step_whose_declined_call_has_an_open_sibling_approval_with_the_decline_recorded(  # noqa: E501
        self,
    ) -> None:
        session = with_published(
            parked_approvals(
                [
                    {
                        "call": deploy_call,
                        "interactionId": "ask-deploy",
                        "request": {"kind": "approval", "prompt": "Deploy billing?"},
                    },
                    {
                        "call": notify_call,
                        "interactionId": "ask-notify",
                        "request": {"kind": "approval", "prompt": "Notify?"},
                    },
                ],
                separately=True,
            ),
            [
                {
                    "data": {
                        "interactionId": "ask-notify",
                        "outcome": "declined",
                        "response": {"interactionId": "ask-notify", "optionId": "deny"},
                    },
                    "type": "interaction.settled",
                },
                {"data": {"callId": "notify-1", "outcome": "rejected"}, "type": "call.settled"},
            ],
        )

        result: Any = stop_interrupted_steps(
            view_of(session),
            calls={"notify-1": {"name": "notify", "outcome": "rejected", "started": False}},
            settled_interactions={"ask-notify"},
        )

        assert result["stopped"] == []
        assert result["history"] == {"append": []}
        kept = result["turn"]["batches"][0]
        match_object(
            kept["work"]["deploy-1"]["phase"],
            {"approval": {"interactionId": "ask-deploy"}, "kind": "awaiting_approval"},
        )
        match_object(
            kept["work"]["notify-1"]["phase"],
            {"kind": "settled", "result": {"type": "execution-denied"}},
        )

    def test_commits_a_stopped_step_with_the_decline_it_recorded_not_an_interruption_note(
        self,
    ) -> None:
        session = with_published(
            parked_approvals(
                [
                    {
                        "call": notify_call,
                        "interactionId": "ask-notify",
                        "request": {"kind": "approval", "prompt": "Notify?"},
                    }
                ]
            ),
            [
                {
                    "data": {
                        "interactionId": "ask-notify",
                        "outcome": "declined",
                        "response": {
                            "interactionId": "ask-notify",
                            "optionId": "deny",
                            "text": "Not yet",
                        },
                    },
                    "type": "interaction.settled",
                }
            ],
        )

        result: Any = stop_interrupted_steps(
            view_of(session), calls={}, settled_interactions={"ask-notify"}
        )

        assert len(result["stopped"]) == 1
        assert result["turn"]["batches"] == []
        assert 'Tool execution was denied. The person who denied it wrote: \\"Not yet\\"' in (
            js_stringify(result["history"])
        )

    def test_preserves_the_unavailable_tool_error_for_a_withdrawn_sibling_alongside_a_kept_approval(
        self,
    ) -> None:
        unavailable = 'The tool "notify" is no longer available, so the call didn\'t run.'
        session = with_published(
            parked_approvals(
                [
                    {
                        "call": deploy_call,
                        "interactionId": "ask-deploy",
                        "request": {"kind": "approval", "prompt": "Deploy billing?"},
                    },
                    {
                        "call": notify_call,
                        "interactionId": "ask-notify",
                        "request": {"kind": "approval", "prompt": "Notify?"},
                    },
                ]
            ),
            [
                {
                    "data": {
                        "interactionId": "ask-deploy",
                        "outcome": "accepted",
                        "response": {"interactionId": "ask-deploy", "optionId": "approve"},
                    },
                    "type": "interaction.settled",
                },
                {
                    "data": {
                        "interactionId": "ask-notify",
                        "outcome": "withdrawn",
                        "reason": unavailable,
                    },
                    "type": "interaction.settled",
                },
                {
                    "data": {
                        "callId": "notify-1",
                        "error": {"code": "TOOL_UNAVAILABLE", "message": unavailable},
                        "outcome": "failed",
                    },
                    "type": "call.settled",
                },
            ],
        )

        result: Any = stop_interrupted_steps(
            view_of(session),
            calls={
                "notify-1": {
                    "error": unavailable,
                    "name": "notify",
                    "outcome": "failed",
                    "started": False,
                }
            },
            settled_interactions={"ask-deploy", "ask-notify"},
        )

        assert result["stopped"] == []
        assert result["turn"]["batches"][0]["work"]["notify-1"]["phase"] == {
            "kind": "settled",
            "result": {"type": "error-text", "value": unavailable},
        }

    def test_keeps_remembered_approval_decisions_when_a_started_sibling_stops_the_step(
        self,
    ) -> None:
        session = with_published(
            parked_approvals(
                [
                    {
                        "call": deploy_call,
                        "interactionId": "ask-deploy",
                        "remember": {"key": '["deploy","once"]'},
                        "request": {"kind": "approval", "prompt": "Deploy billing?"},
                    },
                    {
                        "call": notify_call,
                        "interactionId": "ask-notify",
                        "remember": {"key": '["notify","once"]'},
                        "request": {"kind": "approval", "prompt": "Notify?"},
                    },
                ]
            ),
            [
                {
                    "data": {
                        "interactionId": "ask-deploy",
                        "outcome": "accepted",
                        "response": {"interactionId": "ask-deploy", "optionId": "approve"},
                    },
                    "type": "interaction.settled",
                },
                {
                    "data": {
                        "interactionId": "ask-notify",
                        "outcome": "accepted",
                        "response": {"interactionId": "ask-notify", "optionId": "approve"},
                    },
                    "type": "interaction.settled",
                },
            ],
        )

        result: Any = stop_interrupted_steps(
            view_of(session),
            calls={"notify-1": {"name": "notify", "started": True}},
            settled_interactions={"ask-deploy", "ask-notify"},
        )

        assert len(result["stopped"]) == 1
        assert result["turn"]["remembered"] == {
            '["deploy","once"]': {"interactionId": "ask-deploy", "outcome": "accepted"},
            '["notify","once"]': {"interactionId": "ask-notify", "outcome": "accepted"},
        }

    def test_stops_the_step_when_an_accepted_approval_was_already_rejected_on_recheck(
        self,
    ) -> None:
        session = with_published(
            parked_approvals(
                [
                    {
                        "call": deploy_call,
                        "interactionId": "ask-deploy",
                        "request": {"kind": "approval", "prompt": "Deploy billing?"},
                    }
                ]
            ),
            [
                {
                    "data": {"interactionId": "ask-deploy", "outcome": "accepted"},
                    "type": "interaction.settled",
                },
                {"data": {"callId": "deploy-1", "outcome": "rejected"}, "type": "call.settled"},
            ],
        )

        result: Any = stop_interrupted_steps(
            view_of(session),
            calls={"deploy-1": {"name": "deploy", "outcome": "rejected", "started": False}},
            settled_interactions={"ask-deploy"},
        )

        assert len(result["stopped"]) == 1
        assert result["turn"]["batches"] == []
        assert (
            '"output":{"reason":"Tool execution was denied.","type":"execution-denied"}'
            in js_stringify(result["history"])
        )

    def test_stops_the_step_when_a_preserved_approved_call_settles_without_starting_on_a_later_crash(  # noqa: E501
        self,
    ) -> None:
        session = with_published(
            parked_approvals(
                [
                    {
                        "call": deploy_call,
                        "interactionId": "ask-deploy",
                        "request": {"kind": "approval", "prompt": "Deploy billing?"},
                    }
                ]
            ),
            [
                {
                    "data": {
                        "interactionId": "ask-deploy",
                        "outcome": "accepted",
                        "response": {"interactionId": "ask-deploy", "optionId": "approve"},
                    },
                    "type": "interaction.settled",
                }
            ],
        )
        first: Any = stop_interrupted_steps(
            view_of(session), calls={}, settled_interactions={"ask-deploy"}
        )
        match_object(
            first["turn"]["batches"][0]["work"]["deploy-1"],
            {
                "call": {"input": deploy_call["input"], "toolName": deploy_call["toolName"]},
                "phase": {"interactionId": "ask-deploy", "kind": "ready"},
            },
        )
        session = with_published(
            save_transition(session, first),
            [{"data": {"callId": "deploy-1", "outcome": "rejected"}, "type": "call.settled"}],
        )

        second: Any = stop_interrupted_steps(
            view_of(session),
            calls={"deploy-1": {"name": "deploy", "outcome": "rejected", "started": False}},
            settled_interactions=set(),
        )

        assert len(second["stopped"]) == 1
        assert second["turn"]["batches"] == []
        assert (
            '"output":{"reason":"Tool execution was denied.","type":"execution-denied"}'
            in js_stringify(second["history"])
        )

    def test_drops_and_reports_orphaned_child_batches_when_their_owning_response_batch_is_stopped(
        self,
    ) -> None:
        event = {"sequence": 0, "stepIndex": 0, "turnId": turn_id}
        parent_batch: Any = {
            "assistant": [
                {
                    "content": [
                        {
                            "input": {},
                            "toolCallId": "prog-1",
                            "toolName": "code",
                            "type": "tool-call",
                        },
                        {
                            "input": {},
                            "toolCallId": "tool-1",
                            "toolName": "danger",
                            "type": "tool-call",
                        },
                    ],
                    "role": "assistant",
                }
            ],
            "key": event,
            "work": {
                "prog-1": {
                    "call": {"input": {}, "toolName": "code"},
                    "phase": {
                        "driver": {
                            "kind": "code-mode",
                            "onSteer": "cancel",
                            "state": {},
                            "version": 1,
                        },
                        "kind": "running_driver",
                    },
                },
                "tool-1": {"call": {"input": {}, "toolName": "danger"}, "phase": {"kind": "ready"}},
            },
        }
        child_batch: Any = {
            "assistant": [],
            "key": event,
            "owner": "prog-1",
            "work": {
                "inner-1": {
                    "call": {"input": {}, "toolName": "secret"},
                    "phase": {
                        "approval": {
                            "interactionId": "ask-inner",
                            "request": {"kind": "approval", "prompt": "Approve inner?"},
                        },
                        "kind": "awaiting_approval",
                    },
                }
            },
        }
        opened = with_open_turn(BASE, event)
        view = view_of(opened)

        result: Any = stop_interrupted_steps(
            {**view, "turn": {**view["turn"], "batches": [parent_batch, child_batch]}},  # type: ignore[typeddict-item]
            calls={"tool-1": {"name": "danger", "started": True}},
            settled_interactions=set(),
        )

        assert result["turn"]["batches"] == []
        assert len(result["stopped"]) == 2
        assert [batch.get("owner") for batch in result["stopped"]] == [None, "prog-1"]
