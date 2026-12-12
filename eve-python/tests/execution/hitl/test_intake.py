"""Port of ``execution/hitl/intake.test.ts``.

``vi.mock("#definitions/harness/stack.js")`` becomes a monkeypatch of ``step_catalog``, which
``intake`` imports at call time.
"""

from __future__ import annotations

import asyncio
import copy
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, cast

import pytest

from eve_python.approval.definition import ApprovalConfiguration
from eve_python.context.container import ContextContainer, context_storage, load_context
from eve_python.context.core_host import HostPorts, with_core_host
from eve_python.context.keys import SessionKey
from eve_python.definitions.harness import stack
from eve_python.execution.hitl.intake import apply_human_decisions
from eve_python.harness.authorization import SignInCompletedKey
from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.harness.hitl.responders import weigh_responders
from eve_python.harness.publication import events_of
from eve_python.protocol.projection import initial_session_projection
from eve_python.protocol.projection.fold import empty_session_view
from eve_python.tools.schema import define_json_schema


class Catalog:
    def __init__(self) -> None:
        self.tools: dict[str, Any] = {}


catalog = Catalog()


@pytest.fixture(autouse=True)
def _mock_step_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    async def step_catalog(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
        return catalog.tools

    monkeypatch.setattr(stack, "step_catalog", step_catalog)


def tool(name: str, execute: Callable[..., Any]) -> HarnessToolDefinition:
    return HarnessToolDefinition(
        description=name,
        execute=execute,
        input_schema=define_json_schema({"type": "object"}),
        name=name,
    )


def challenge(attempt_id: str) -> dict[str, Any]:
    return {
        "attemptId": attempt_id,
        "challenge": {"kind": "redirect", "url": f"https://example.test/{attempt_id}"},
        "hookUrl": f"https://example.test/hook/{attempt_id}",
        "name": "github",
    }


def completion(attempt_id: str) -> dict[str, Any]:
    return {
        "attemptId": attempt_id,
        "callback": {"params": {}},
        "hookUrl": f"https://example.test/hook/{attempt_id}",
    }


def sign_in_row(interaction_id: str) -> dict[str, Any]:
    return {
        "interactionId": interaction_id,
        "introducedAt": 0,
        "startedAt": "1970-01-01T00:00:00.000Z",
        "request": {"kind": "sign-in", "prompt": "Sign in to GitHub", "signIn": {"name": "github"}},
        "status": "open",
        "subject": {"callId": f"call-{interaction_id}"},
    }


def call(call_id: str, attempt_id: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "call": {"callId": call_id, "input": {}, "toolName": call_id},
        "interactionId": f"approval-{call_id}",
    }
    if attempt_id is not None:
        out["signIns"] = [challenge(attempt_id)]
    return out


def parked(step_index: int) -> dict[str, Any]:
    return {
        "assistant": [],
        "key": {"sequence": 1, "stepIndex": step_index, "turnId": "turn-1"},
        "work": {},
    }


class Runtime:
    """A ``StepRuntime`` with only what ``apply_human_decisions`` reads."""

    def __init__(self) -> None:
        self.config = SimpleNamespace(abort_signal=None, continuations=None, checkpoint=None)
        self.ctx = ContextContainer()
        self.instrumentation = None
        # Read by ``step_source_of`` (TS reads them lazily; the mocked catalog never does).
        self.ends_turn = True
        self.final_reply_only = False

    def is_framework_tool(self, _name: str) -> bool:
        return False

    def set_framework_tools(self, _names: Any) -> None:
        return None


class IntakeStep:
    def __init__(
        self, attempt_ids: list[str], fails: Callable[[dict[str, Any]], bool] | None = None
    ) -> None:
        self.published: list[dict[str, Any]] = []
        self.fails = fails
        self.projection = {
            **initial_session_projection(),
            "view": {
                **empty_session_view(),
                "interactions": {id: sign_in_row(id) for id in attempt_ids},
            },
        }
        self.runtime = Runtime()
        self._session: dict[str, Any] = {"history": []}

    # SessionStore
    def view(self) -> dict[str, Any]:
        return {
            "projection": self.projection,
            "relayedRequestIds": set(),
            "responders": {},
            "signIns": [],
            "turn": {"batches": [], "remembered": {}},
        }

    async def apply(self, _transition: Any) -> None:
        return None

    async def publish(self, publication: Any, _messages: Any = None) -> None:
        events = events_of(publication)
        if self.fails is not None and any(self.fails(event) for event in events):
            raise Exception("publish failed")
        self.published.extend(events)

    def session(self) -> dict[str, Any]:
        return self._session

    def set_session(self, _session: Any) -> None:
        return None

    def settled(self, attempt_id: str) -> int:
        return len(
            [
                event
                for event in self.published
                if event["type"] == "interaction.settled"
                and event["data"]["interactionId"] == attempt_id
            ]
        )


async def complete_sign_in(attempt_id: str) -> None:
    completed = load_context().get(SignInCompletedKey)
    if completed is not None:
        await cast(Any, completed)(completion(attempt_id))


async def _wait_for(predicate: Callable[[], bool]) -> None:
    for _ in range(400):
        if predicate():
            return
        await asyncio.sleep(0.005)
    raise AssertionError("condition was not met in time")


async def test_settles_each_asking_step_s_sign_in_while_its_call_still_holds() -> None:
    step = IntakeStep(["attempt-a", "attempt-b"])
    held = asyncio.Event()
    seen_while_held: dict[str, int] = {}

    def holding(attempt_id: str) -> Callable[..., Any]:
        async def body(*_args: Any) -> str:
            await complete_sign_in(attempt_id)
            seen_while_held[attempt_id] = step.settled(attempt_id)
            await held.wait()
            return "done"

        return body

    catalog.tools = {
        "call-a": tool("call-a", holding("attempt-a")),
        "call-b": tool("call-b", holding("attempt-b")),
    }
    applied = asyncio.ensure_future(
        context_storage.run(
            step.runtime.ctx,
            lambda: apply_human_decisions(
                step.runtime,
                step,
                {
                    "approved": [
                        {"approval": call("call-a", "attempt-a"), "batch": parked(0)},
                        {"approval": call("call-b", "attempt-b"), "batch": parked(1)},
                    ],
                    "settledApprovals": False,
                },
            ),
        )
    )
    await _wait_for(lambda: len(seen_while_held) == 2)
    held.set()
    await applied

    assert seen_while_held == {"attempt-a": 1, "attempt-b": 1}
    assert step.settled("attempt-a") == 1
    assert step.settled("attempt-b") == 1
    assert step.runtime.ctx.get(SignInCompletedKey) is None


async def test_keeps_the_reporter_for_a_step_still_running_after_another_step_s_calls_fail() -> (
    None
):
    a_failed = asyncio.Event()

    def fails(event: dict[str, Any]) -> bool:
        failing = event["type"] == "call.settled" and event["data"].get("callId") == "call-a"
        if failing:
            a_failed.set()
        return failing

    step = IntakeStep(["attempt-b"], fails)
    held = asyncio.Event()
    seen_while_held: list[int] = []

    async def done(*_args: Any) -> str:
        return "done"

    async def call_b(*_args: Any) -> str:
        await a_failed.wait()
        await asyncio.sleep(0)
        await complete_sign_in("attempt-b")
        seen_while_held.append(step.settled("attempt-b"))
        await held.wait()
        return "done"

    catalog.tools = {"call-a": tool("call-a", done), "call-b": tool("call-b", call_b)}
    applied = asyncio.ensure_future(
        context_storage.run(
            step.runtime.ctx,
            lambda: apply_human_decisions(
                step.runtime,
                step,
                {
                    "approved": [
                        {"approval": call("call-a"), "batch": parked(0)},
                        {"approval": call("call-b", "attempt-b"), "batch": parked(1)},
                    ],
                    "settledApprovals": False,
                },
            ),
        )
    )
    await _wait_for(lambda: len(seen_while_held) > 0)
    held.set()

    with pytest.raises(Exception) as raised:
        await applied
    assert str(raised.value) == "publish failed"
    assert seen_while_held == [1]
    assert step.settled("attempt-b") == 1
    assert step.runtime.ctx.get(SignInCompletedKey) is None


RESPONDER: dict[str, Any] = {
    "attributes": {},
    "authenticator": "test",
    "principalId": "bob",
    "principalType": "user",
}


def _responder_view(tool_name: str, input: Any, prompt: str) -> dict[str, Any]:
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
                    **parked(0),
                    "work": {
                        "call-1": {
                            "call": {"input": input, "toolName": tool_name},
                            "phase": {
                                "approval": {
                                    "interactionId": "ask-1",
                                    "request": {"kind": "approval", "prompt": prompt},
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


def _responder_ctx() -> ContextContainer:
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


async def _done(*_args: Any) -> str:
    return "done"


async def test_gives_approval_response_policies_an_editable_copy_of_frozen_tool_input() -> None:
    # Python dicts cannot be frozen; the test checks the parked input is left untouched.
    frozen_input = {"items": ["b", "a"]}
    pristine = copy.deepcopy(frozen_input)
    sorted_items: list[str] | None = None

    def response(context: dict[str, Any]) -> dict[str, str]:
        nonlocal sorted_items
        items = context["request"]["toolInput"]["items"]
        items.sort()
        sorted_items = items
        return {"status": "allowed"}

    definition = HarnessToolDefinition(
        approval=ApprovalConfiguration(request=lambda _c: "user-approval", response=response),
        description="sorter",
        execute=_done,
        input_schema=define_json_schema({"type": "object"}),
        name="sorter",
    )

    async def tools() -> dict[str, Any]:
        return {"sorter": definition}

    ctx = _responder_ctx()
    weighed = await context_storage.run(
        ctx,
        lambda: weigh_responders(
            _responder_view("sorter", frozen_input, "Approve?"), ctx=ctx, now=100, tools=tools
        ),
    )
    assert sorted_items == ["a", "b"]
    assert frozen_input == pristine
    assert [event["type"] for event in weighed["events"]] == ["response.admitted"]


def test_starts_the_continuation_of_an_approved_durable_tool_instead_of_reporting_it_unavailable() -> (  # noqa: E501
    None
):
    pytest.skip(
        "createBuiltinDurableDriver and the durable-sleep fixture are hosts/fenced "
        "(durable tools), not ported"
    )


async def test_lets_a_response_policy_approve_on_the_responder_s_identity_when_no_full_eve_host_is_registered() -> (  # noqa: E501
    None
):
    def response(context: dict[str, Any]) -> dict[str, str]:
        if context["response"]["principal"]["principalId"] == "bob":
            return {"status": "allowed"}
        return {"reason": "Only Bob approves.", "status": "rejected"}

    definition = HarnessToolDefinition(
        approval=ApprovalConfiguration(request=lambda _c: "user-approval", response=response),
        description="deploy",
        execute=_done,
        input_schema=define_json_schema({"type": "object"}),
        name="deploy",
    )

    async def tools() -> dict[str, Any]:
        return {"deploy": definition}

    ctx = _responder_ctx()
    weighed = await with_core_host(
        HostPorts(),
        lambda: context_storage.run(
            ctx,
            lambda: weigh_responders(
                _responder_view("deploy", {}, "Deploy?"), ctx=ctx, now=100, tools=tools
            ),
        ),
    )
    assert [event["type"] for event in weighed["events"]] == ["response.admitted"]
