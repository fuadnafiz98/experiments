"""Port of ``harness/hitl/approvals.test.ts``."""

from __future__ import annotations

from typing import Any

import pytest

from eve_python.harness.hitl.approvals import ask_rechecked_approvals, open_deferred_approvals
from eve_python.harness.hitl.sign_in_requests import require_sign_in
from eve_python.harness.interaction_facts import approval_opened
from eve_python.harness.session_machine.commit import save_transition, session_view
from eve_python.harness.session_machine.host_transitions import match_sign_ins
from eve_python.harness.session_machine.transitions import settle
from eve_python.harness.session_machine.view import stored_projection
from eve_python.testing.matchers import match_object
from eve_python.testing.session_machine import with_parked_step, with_published

BASE: dict[str, Any] = {
    "compaction": {},
    "continuationToken": "test",
    "history": [],
    "sessionId": "session-1",
}


def _batch_call(call_id: str, tool_name: str, input: Any) -> dict[str, Any]:
    # execution/code-mode/programs.ts batchCall
    return {"input": input, "toolCallId": call_id, "toolName": tool_name, "type": "tool-call"}


def _batch_messages(calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"content": list(calls), "role": "assistant"}]


def _ask(call_id: str) -> dict[str, Any]:
    return {
        "call": {"callId": call_id, "input": {}, "toolName": call_id},
        "interactionId": f"approval-{call_id}",
        "request": {"kind": "approval", "prompt": f"Approve {call_id}?"},
    }


def _view_of(session: Any) -> Any:
    return session_view(stored_projection(session.get("state")), session.get("state"))


def _apply(session: Any, change: Any) -> Any:
    return with_published(save_transition(session, change), change["events"])


@pytest.mark.parametrize("published", [False, True])
def test_opens_each_deferred_approval_once_its_sibling_task_finishes(published: bool) -> None:
    deferred = _ask("lookup")
    rechecked = _ask("weather")
    session = with_parked_step(
        BASE,
        messages=_batch_messages(  # type: ignore[arg-type]
            [
                _batch_call("weather", "weather", {}),
                _batch_call("lookup", "lookup", {}),
                _batch_call("forecast", "forecast", {}),
            ]
        ),
        requests=[deferred],
        tasks=[
            {
                "callId": "forecast",
                "entry": {"entryPoint": "execute"},
                "input": {},
                "kind": "workflow-task",
                "toolName": "forecast",
                "workflowId": "forecast",
            }
        ],
    )
    session = with_published(
        session,
        [
            {
                "type": "call.requested",
                "data": {
                    "callId": call["callId"],
                    "capability": {"kind": "tool", "name": call["toolName"]},
                    "owner": {"runId": "test_turn-1_0"},
                },
            }
            for call in (rechecked["call"], deferred["call"])
        ],
    )
    if published:
        session = with_published(session, [approval_opened(deferred)])
    session = _apply(
        session,
        require_sign_in(
            _view_of(session),
            calls=[{"call": rechecked["call"], "connections": ["weather"]}],
            challenges=[
                {
                    "attemptId": "weather-attempt",
                    "challenge": {"url": "https://example.test/sign-in"},
                    "hookUrl": "https://example.test/callback",
                    "name": "weather",
                }
            ],
        ),
    )
    session = _apply(session, match_sign_ins(_view_of(session), attempt_ids=["weather-attempt"]))
    reask = ask_rechecked_approvals(
        _view_of(session), requests=[rechecked], response_auth_required_request_ids=[]
    )
    assert reask["events"] == []
    session = _apply(session, reask)
    assert open_deferred_approvals(_view_of(session))["events"] == []

    session = _apply(
        session,
        settle(
            _view_of(session),
            results=[
                {
                    "part": {
                        "output": {"type": "text", "value": "Sunny"},
                        "toolCallId": "forecast",
                        "toolName": "forecast",
                        "type": "tool-result",
                    }
                }
            ],
        ),
    )
    opened = open_deferred_approvals(_view_of(session))
    match_object(
        [event["data"] for event in opened["events"]],
        [
            *([] if published else [{"interactionId": deferred["interactionId"]}]),
            {"interactionId": rechecked["interactionId"]},
        ],
    )
    session = _apply(session, opened)
    assert open_deferred_approvals(_view_of(session))["events"] == []
