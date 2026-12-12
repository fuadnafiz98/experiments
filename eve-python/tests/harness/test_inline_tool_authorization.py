"""Port of ``harness/inline-tool-authorization.test.ts``."""

from __future__ import annotations

from typing import Any

from eve_python.harness.authorization import request_authorization
from eve_python.harness.inline_tool_authorization import resolve_inline_authorization_interrupt
from eve_python.testing.matchers import match_object


def sign_in(call_id: str, attempt_id: str) -> dict[str, Any]:
    return {
        "callId": call_id,
        "input": {"action": "authorize"},
        "signal": request_authorization(
            [
                {
                    "attemptId": attempt_id,
                    "challenge": {"url": f"https://idp.example/{attempt_id}"},
                    "hookUrl": f"https://app.example/{attempt_id}",
                    "name": "protected_action",
                    "principal": {"type": "app"},
                }
            ]
        ),
        "toolName": "protected_action",
    }


def test_names_the_calls_each_sign_in_stopped() -> None:
    interrupt = resolve_inline_authorization_interrupt(sign_ins=[sign_in("call-auth", "attempt-1")])
    assert interrupt is not None
    match_object(interrupt["challenges"], [{"attemptId": "attempt-1"}])
    assert interrupt["calls"] == [
        {
            "call": {
                "callId": "call-auth",
                "input": {"action": "authorize"},
                "toolName": "protected_action",
            },
            "connections": ["protected_action"],
        }
    ]


def test_is_undefined_when_no_call_stopped_for_a_sign_in() -> None:
    assert resolve_inline_authorization_interrupt(sign_ins=[]) is None


def test_keeps_only_the_latest_same_scope_challenge() -> None:
    interrupt = resolve_inline_authorization_interrupt(
        sign_ins=[sign_in("call-first", "attempt-1"), sign_in("call-latest", "attempt-2")]
    )
    assert interrupt is not None
    match_object(interrupt["challenges"], [{"attemptId": "attempt-2"}])
