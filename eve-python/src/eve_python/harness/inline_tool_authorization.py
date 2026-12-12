"""The sign-ins inline tool calls asked for, as one interrupt.

Port of ``harness/inline-tool-authorization.ts`` (upstream-eve/packages/eve/src). A
``ToolSignIn`` is the call executor's dict ``{"callId", "input", "toolName", "signal",
"version"?}``; a ``StoppedCall`` is ``{"call", "connections", "approval"?}``.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, NotRequired, TypedDict

from eve_python.harness.authorization import AuthorizationChallenge
from eve_python.harness.hitl.sign_ins import resolve_active_authorization_challenges
from eve_python.shared.tool_call_input import resolve_tool_call_input_object


class StoppedCall(TypedDict):
    call: dict[str, Any]
    connections: list[str]
    approval: NotRequired[dict[str, Any]]


class InlineAuthorizationInterrupt(TypedDict):
    challenges: list[AuthorizationChallenge]
    calls: list[StoppedCall]


def resolve_inline_authorization_interrupt(
    *, sign_ins: Sequence[Mapping[str, Any]]
) -> InlineAuthorizationInterrupt | None:
    if len(sign_ins) == 0:
        return None
    calls: list[StoppedCall] = []
    for entry in sign_ins:
        call_id = entry["callId"]
        tool_name = entry["toolName"]
        call: dict[str, Any] = {
            "callId": call_id,
            "input": resolve_tool_call_input_object(
                entry.get("input"), call_id=call_id, tool_name=tool_name
            ),
            "toolName": tool_name,
        }
        if entry.get("version") is not None:
            call["version"] = entry["version"]
        calls.append(
            {
                "call": call,
                "connections": [challenge["name"] for challenge in entry["signal"].challenges],
            }
        )
    return {
        "calls": calls,
        "challenges": resolve_active_authorization_challenges(
            [challenge for entry in sign_ins for challenge in entry["signal"].challenges]
        ),
    }
