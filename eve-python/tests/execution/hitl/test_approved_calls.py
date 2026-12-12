"""Port of ``execution/hitl/approved-calls.test.ts``."""

from __future__ import annotations

import asyncio
import copy
import dataclasses
from collections.abc import Callable
from typing import Any

from eve_python.approval.definition import ApprovalConfiguration
from eve_python.context.container import ContextContainer, context_storage
from eve_python.context.keys import SessionKey
from eve_python.execution.hitl.approved_calls import (
    APPROVED_CALL_INTERRUPTED_MESSAGE,
    run_approved_calls,
    sign_in_reports,
)
from eve_python.execution.tool_port.call_executor import approval_ask
from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.harness.publication import events_of
from eve_python.harness.turn_cancellation import TurnCancelledError
from eve_python.protocol.projection import initial_session_projection
from eve_python.protocol.projection.fold import empty_session_view
from eve_python.shared.abort import AbortController
from eve_python.testing.matchers import match_object
from eve_python.tools.schema import define_json_schema


def view() -> dict[str, Any]:
    return {"projection": initial_session_projection()}


async def _publish_nothing(_publication: Any, _messages: Any = None) -> None:
    return None


def approval(call_id: str, tool_name: str) -> dict[str, Any]:
    return {
        "call": {"callId": call_id, "input": {}, "toolName": tool_name},
        "interactionId": f"approval-{call_id}",
        "request": {"kind": "approval", "prompt": f"Approve tool call: {tool_name}"},
    }


class Spy:
    """``vi.fn`` over an async body."""

    def __init__(self, body: Callable[..., Any]) -> None:
        self.body = body
        self.calls = 0

    async def __call__(self, *args: Any) -> Any:
        self.calls += 1
        return await self.body(*args)


def tool(name: str, execute: Callable[..., Any]) -> HarnessToolDefinition:
    return HarnessToolDefinition(
        description=name,
        execute=execute,
        input_schema=define_json_schema({"type": "object"}),
        name=name,
    )


async def test_settles_calls_a_cancellation_cut_short_and_keeps_their_siblings_results() -> None:
    controller = AbortController()

    async def finished_body(*_args: Any) -> str:
        return "done"

    async def cut_body(*_args: Any) -> Any:
        await asyncio.sleep(0)
        controller.abort(TurnCancelledError())
        raise controller.signal.reason

    finished_execute = Spy(finished_body)
    cut_execute = Spy(cut_body)
    result = await run_approved_calls(
        ctx=ContextContainer(),
        abort_signal=controller.signal,
        messages=[],
        publish=_publish_nothing,
        view=view,
        approvals=[approval("call-finished", "finished"), approval("call-cut", "cut")],
        tools={"finished": tool("finished", finished_execute), "cut": tool("cut", cut_execute)},
    )
    assert finished_execute.calls == 1
    assert cut_execute.calls == 1
    assert [
        [entry["part"]["toolCallId"], entry["part"]["output"]] for entry in result["settled"]
    ] == [
        ["call-finished", {"type": "text", "value": "done"}],
        ["call-cut", {"type": "error-text", "value": APPROVED_CALL_INTERRUPTED_MESSAGE}],
    ]


async def test_leaves_a_call_the_cancellation_stopped_before_it_started_without_a_result() -> None:
    controller = AbortController()
    controller.abort(TurnCancelledError())

    async def never(*_args: Any) -> str:
        return "never"

    execute = Spy(never)
    result = await run_approved_calls(
        ctx=ContextContainer(),
        abort_signal=controller.signal,
        messages=[],
        publish=_publish_nothing,
        view=view,
        approvals=[approval("call-unstarted", "unstarted")],
        tools={"unstarted": tool("unstarted", execute)},
    )
    assert execute.calls == 0
    assert result["settled"] == []


def challenge(attempt_id: str) -> dict[str, Any]:
    return {
        "attemptId": attempt_id,
        "challenge": {"kind": "redirect", "url": f"https://example.test/{attempt_id}"},
        "hookUrl": f"https://example.test/hook/{attempt_id}",
        "name": "github",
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


def stopped_on(call_id: str, attempt_id: str) -> dict[str, Any]:
    return {**approval(call_id, call_id), "signIns": [challenge(attempt_id)]}


def completion(attempt_id: str) -> dict[str, Any]:
    return {
        "attemptId": attempt_id,
        "callback": {"params": {}},
        "hookUrl": f"https://example.test/hook/{attempt_id}",
    }


class SignInSession:
    def __init__(self, *attempt_ids: str) -> None:
        self.published: list[dict[str, Any]] = []
        self.attempt_ids = attempt_ids

    def view(self) -> dict[str, Any]:
        return {
            "projection": {
                **initial_session_projection(),
                "view": {
                    **empty_session_view(),
                    "interactions": {id: sign_in_row(id) for id in self.attempt_ids},
                },
            }
        }

    async def publish(self, publication: Any, _messages: Any = None) -> None:
        self.published.extend(events_of(publication))

    def settled(self, attempt_id: str) -> list[dict[str, Any]]:
        return [
            event
            for event in self.published
            if event["type"] == "interaction.settled"
            and event["data"]["interactionId"] == attempt_id
        ]


async def test_accepts_the_sign_in_but_rejects_the_call_when_its_approved_input_no_longer_validates() -> (  # noqa: E501
    None
):
    session = SignInSession("attempt-lookup")

    async def never(*_args: Any) -> str:
        return "never"

    execute = Spy(never)
    definition = HarnessToolDefinition(
        description="lookup",
        execute=execute,
        input_schema=define_json_schema(
            {
                "type": "object",
                "properties": {"workspaceId": {"type": "string"}},
                "required": ["workspaceId"],
            },
            lambda _value: "workspaceId is required",
        ),
        name="lookup",
    )
    result = await run_approved_calls(
        ctx=ContextContainer(),
        abort_signal=None,
        messages=[],
        publish=session.publish,
        view=session.view,
        approvals=[stopped_on("lookup", "attempt-lookup")],
        tools={"lookup": definition},
    )
    assert execute.calls == 0
    assert result["settled"][0]["part"]["output"] == {
        "type": "error-text",
        "value": 'The approved input is no longer valid for tool "lookup". '
        "Request a new tool call and approval.",
    }
    settled = [event["data"] for event in session.settled("attempt-lookup")]
    assert len(settled) == 1
    match_object(settled[0], {"outcome": "accepted"})


async def test_still_reports_a_failed_sign_in_when_the_resumed_tool_runs_and_the_token_exchange_fails() -> (  # noqa: E501
    None
):
    session = SignInSession("attempt-lookup")

    async def fail(*_args: Any) -> Any:
        raise Exception("token exchange failed")

    exchange = Spy(fail)
    await run_approved_calls(
        ctx=ContextContainer(),
        abort_signal=None,
        messages=[],
        publish=session.publish,
        view=session.view,
        approvals=[stopped_on("lookup", "attempt-lookup")],
        tools={"lookup": tool("lookup", exchange)},
    )
    assert exchange.calls == 1
    settled = [event["data"] for event in session.settled("attempt-lookup")]
    assert len(settled) == 1
    match_object(settled[0], {"outcome": "failed", "reason": "token exchange failed"})


async def test_reports_each_group_s_sign_in_while_its_call_holds_with_one_reporter_for_the_batch() -> (  # noqa: E501
    None
):
    session = SignInSession("attempt-a", "attempt-b")
    reports = sign_in_reports(publish=session.publish, view=session.view)
    calls = [stopped_on("call-a", "attempt-a"), stopped_on("call-b", "attempt-b")]
    completed = reports.completed(calls)
    held = asyncio.Event()
    seen_while_held: dict[str, int] = {}

    def holding(attempt_id: str) -> HarnessToolDefinition:
        async def body(*_args: Any) -> str:
            await completed(completion(attempt_id))
            seen_while_held[attempt_id] = len(session.settled(attempt_id))
            await held.wait()
            return "done"

        return tool(f"call-{attempt_id[-1]}", body)

    groups = [
        asyncio.ensure_future(
            run_approved_calls(
                ctx=ContextContainer(),
                abort_signal=None,
                messages=[],
                publish=session.publish,
                view=session.view,
                sign_ins=reports,
                approvals=[call],
                tools={call["call"]["toolName"]: holding(call["signIns"][0]["attemptId"])},
            )
        )
        for call in calls
    ]
    for _ in range(200):
        if len(seen_while_held) == 2:
            break
        await asyncio.sleep(0.005)
    assert seen_while_held == {"attempt-a": 1, "attempt-b": 1}
    held.set()
    await asyncio.gather(*groups)
    assert len(session.settled("attempt-a")) == 1
    assert len(session.settled("attempt-b")) == 1


async def test_settles_a_sign_in_once_when_two_calls_complete_it_at_the_same_time() -> None:
    session = SignInSession("attempt-shared")
    reports = sign_in_reports(publish=session.publish, view=session.view)
    calls = [stopped_on("probe", "attempt-shared"), approval("publish", "publish")]
    completed = reports.completed(calls)

    def completing(name: str) -> HarnessToolDefinition:
        async def body(*_args: Any) -> str:
            await completed(completion("attempt-shared"))
            return "done"

        return tool(name, body)

    await run_approved_calls(
        ctx=ContextContainer(),
        abort_signal=None,
        messages=[],
        publish=session.publish,
        view=session.view,
        sign_ins=reports,
        approvals=calls,
        tools={"probe": completing("probe"), "publish": completing("publish")},
    )
    settled = [event["data"] for event in session.settled("attempt-shared")]
    assert len(settled) == 1
    match_object(settled[0], {"interactionId": "attempt-shared", "outcome": "accepted"})


async def test_gives_approved_tools_policies_prompts_and_labels_editable_copies_of_frozen_checkpoint_inputs() -> (  # noqa: E501
    None
):
    # Python dicts cannot be frozen; the test checks the checkpointed input is left untouched.
    frozen_input = {"items": ["b", "a"]}
    pristine = copy.deepcopy(frozen_input)
    policy_mutated: list[str] | None = None
    execute_seen: list[str] | None = None
    published: list[dict[str, Any]] = []

    def policy(context: dict[str, Any]) -> str:
        nonlocal policy_mutated
        items = context["toolInput"]["items"]
        items.append("policy-only")
        policy_mutated = items
        return "approved"

    async def execute(input: Any, *_args: Any) -> str:
        nonlocal execute_seen
        items = input["items"]
        execute_seen = list(items)
        items.sort()
        return ",".join(items)

    def sorted_label(input: Any, *_output: Any) -> str:
        items = input["items"]
        items.sort()
        return ",".join(items)

    sorter = HarnessToolDefinition(
        approval=policy,
        description="sorter",
        execute=execute,
        input_schema=define_json_schema({"type": "object"}),
        label={"complete": sorted_label, "start": sorted_label},
        name="sorter",
    )
    ctx = ContextContainer()
    ctx.set(
        SessionKey,
        {
            "auth": {"current": None, "initiator": None},
            "sessionId": "session-1",
            "turn": {"id": "turn-1", "sequence": 0},
        },
    )

    async def publish(publication: Any, _messages: Any = None) -> None:
        published.extend(events_of(publication))

    result = await context_storage.run(
        ctx,
        lambda: run_approved_calls(
            ctx=ctx,
            abort_signal=None,
            messages=[],
            publish=publish,
            view=view,
            approvals=[
                {
                    **approval("call-sort", "sorter"),
                    "call": {"callId": "call-sort", "input": frozen_input, "toolName": "sorter"},
                }
            ],
            tools={"sorter": sorter},
        ),
    )
    assert policy_mutated == ["b", "a", "policy-only"]
    assert execute_seen == ["b", "a"]
    assert [
        [entry["part"]["toolCallId"], entry["part"]["output"]] for entry in result["settled"]
    ] == [["call-sort", {"type": "text", "value": "a,b"}]]
    match_object(
        next(event for event in published if event["type"] == "call.settled")["data"],
        {"label": "a,b"},
    )

    label_ask = approval_ask(
        {"input": frozen_input, "toolCallId": "call-sort", "toolName": "sorter"}, sorter, {}
    )
    assert label_ask["request"]["prompt"] == "Approve a,b?"

    def prompt(context: dict[str, Any]) -> str:
        items = context["input"]["items"]
        items.sort()
        return ",".join(items)

    prompt_ask = approval_ask(
        {"input": frozen_input, "toolCallId": "call-sort", "toolName": "sorter"},
        dataclasses.replace(
            sorter,
            approval=ApprovalConfiguration(prompt=prompt, request=lambda _c: "user-approval"),
        ),
        {},
    )
    assert prompt_ask["request"]["prompt"] == "a,b"
    assert frozen_input == pristine
