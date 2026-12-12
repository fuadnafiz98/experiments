"""Port of ``harness/hitl/responders.test.ts``."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import pytest

from eve_python.approval.definition import ApprovalConfiguration
from eve_python.context.container import ContextContainer, context_storage
from eve_python.context.core_host import HostPorts, with_core_host
from eve_python.context.keys import SessionKey
from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.harness.hitl.responders import weigh_responders
from eve_python.protocol.projection import initial_session_projection
from eve_python.protocol.projection.fold import empty_session_view
from eve_python.tools.schema import define_json_schema

RESPONDER: dict[str, Any] = {
    "attributes": {},
    "authenticator": "test",
    "principalId": "bob",
    "principalType": "user",
}


class _Provider:
    async def get_token(self) -> dict[str, str]:
        return {"token": "unused"}


PROVIDER = _Provider()


def _pending_approval_view() -> dict[str, Any]:
    tables = empty_session_view()
    tables["responses"]["resp-1"] = {  # type: ignore[index]
        "interactionId": "ask-1",
        "introducedAt": 1,
        "responseId": "resp-1",
        "status": "submitted",
        "value": {"optionId": "approve"},
    }
    return {
        "projection": {**initial_session_projection(), "view": tables},
        "relayedRequestIds": set(),
        "responders": {"resp-1": {"expiresAt": 10_000, "responder": RESPONDER}},
        "signIns": [],
        "turn": {
            "batches": [
                {
                    "assistant": [],
                    "key": {"sequence": 0, "stepIndex": 0, "turnId": "turn-0"},
                    "work": {
                        "call-1": {
                            "call": {"input": {}, "toolName": "deploy"},
                            "phase": {
                                "approval": {
                                    "interactionId": "ask-1",
                                    "request": {"kind": "approval", "prompt": "Approve deploy?"},
                                    "responseAuth": True,
                                },
                                "kind": "awaiting_approval",
                            },
                        }
                    },
                }
            ],
            "remembered": {},
        },
    }


def _session_context() -> ContextContainer:
    ctx = ContextContainer()
    ctx.set(
        SessionKey,
        {
            "auth": {"current": RESPONDER, "initiator": RESPONDER},
            "sessionId": "session-1",
            "turn": {"id": "turn-0", "sequence": 0},
        },
    )
    return ctx


async def _get_token(auth: Any) -> dict[str, str]:
    await auth.get_token(PROVIDER)
    return {"status": "allowed"}


async def _require_auth(auth: Any) -> dict[str, str]:
    auth.require_auth(PROVIDER)
    return {"status": "allowed"}


@pytest.mark.parametrize(
    ("method", "policy"), [("getToken", _get_token), ("requireAuth", _require_auth)]
)
async def test_fails_closed_when_a_response_policy_calls_auth_on_a_standalone_host(
    method: str, policy: Callable[[Any], Any]
) -> None:
    errors: list[BaseException] = []

    async def response(context: dict[str, Any]) -> Any:
        try:
            return await policy(context["auth"])
        except Exception as error:
            errors.append(error)
            raise

    async def execute(*_args: Any, **_kwargs: Any) -> str:
        return "done"

    definition = HarnessToolDefinition(
        approval=ApprovalConfiguration(request=lambda _ctx: "user-approval", response=response),
        description="deploy",
        execute=execute,
        input_schema=define_json_schema({"type": "object"}),
        name="deploy",
    )

    async def tools() -> dict[str, Any]:
        return {"deploy": definition}

    ctx = _session_context()
    weighed = await with_core_host(
        HostPorts(),
        lambda: context_storage.run(
            ctx, lambda: weigh_responders(_pending_approval_view(), ctx=ctx, now=100, tools=tools)
        ),
    )

    assert len(errors) == 1
    assert isinstance(errors[0], Exception)
    assert "full eve host" in str(errors[0])
    assert len(weighed["events"]) == 1
    event = weighed["events"][0]
    assert event["type"] == "response.settled"
    assert event["data"]["outcome"] == "failed"
    assert event["data"]["responseId"] == "resp-1"
