"""Port of ``execution/step/after-model.test.ts``.

The ``handleStepResult`` case builds the same hand-made ``StepRuntime`` and ``SessionStore``
as eve's test. Its agent model is a placeholder id.
"""

import json
from collections.abc import Mapping
from typing import Any

from eve_python.context.container import ContextContainer
from eve_python.context.core_host import HostPorts, resolve_core_host, with_core_host
from eve_python.context.keys import SessionAgentKey, SessionIdKey
from eve_python.embed.core_agent import create_core_agent
from eve_python.execution.core.step_session import StepRuntime
from eve_python.execution.model_port.call.run import ModelResponse
from eve_python.execution.model_port.model_profile import resolve_model_profile
from eve_python.execution.step.after_model import EndingCall, calls_end_turn, handle_step_result
from eve_python.harness.final_output import FINAL_OUTPUT_MISSING
from eve_python.harness.publication import events_of
from eve_python.harness.session_machine.commit import save_transition, session_view
from eve_python.harness.session_machine.current import enter_session_projection
from eve_python.harness.session_machine.view import stored_projection, turn_position
from eve_python.harness.types import KernelConfig
from eve_python.testing.session_machine import with_open_turn, with_published


def call(tool_name: str, **overrides: Any) -> EndingCall:
    fields: dict[str, Any] = {
        "failed": False,
        "output": None,
        "tool_call_id": f"call-{tool_name}",
        "tool_name": tool_name,
    }
    return EndingCall(**{**fields, **overrides})


tools: dict[str, Any] = {"no_reply": True}


async def test_ends_the_turn_when_an_ending_call_runs_beside_other_calls() -> None:
    assert await calls_end_turn([call("browser__close"), call("no_reply")], tools) is True
    assert await calls_end_turn([call("no_reply"), call("browser__close")], tools) is True


async def test_ends_the_turn_whatever_its_sibling_calls_outcomes() -> None:
    calls = [call("browser__close", failed=True), call("no_reply")]
    assert await calls_end_turn(calls, tools) is True


async def test_keeps_the_turn_going_when_the_ending_call_fails() -> None:
    calls = [call("browser__close"), call("no_reply", failed=True)]
    assert await calls_end_turn(calls, tools) is False


async def test_keeps_the_turn_going_when_no_call_can_end_it() -> None:
    assert await calls_end_turn([call("browser__close")], tools) is False
    assert await calls_end_turn([], tools) is False


async def test_ends_the_turn_when_one_ends_turn_function_accepts_running_every_function() -> None:
    seen: dict[str, list[Any]] = {"declines": [], "accepts": []}

    def declines(output: Any) -> bool:
        seen["declines"].append(output)
        return False

    def accepts(output: Any) -> bool:
        seen["accepts"].append(output)
        return bool(output["posted"])

    functions = {"post_table": declines, "post_chart": accepts}
    calls = [
        call("post_chart", output={"posted": True}),
        call("post_table", output={"posted": False}),
        call("browser__close"),
    ]

    assert await calls_end_turn(calls, functions) is True
    assert seen["declines"] == [{"posted": False}]
    assert seen["accepts"] == [{"posted": True}]


async def test_keeps_the_turn_going_when_every_ends_turn_function_declines_or_throws() -> None:
    def boom(_output: Any) -> bool:
        raise Exception("boom")

    functions = {"post_table": lambda _output: False, "post_chart": boom}
    assert await calls_end_turn([call("post_table"), call("post_chart")], functions) is False


# handleStepResult missing outputSchema retries


def open_turn_session(turn_id: str) -> dict[str, Any]:
    base: dict[str, Any] = {
        "compaction": {},
        "continuationToken": "http:output-schema-retry",
        "history": [],
        "outputSchema": {
            "properties": {"answer": {"type": "string"}},
            "required": ["answer"],
            "type": "object",
        },
        "sessionId": "output-schema-retry",
    }
    return with_published(
        base,
        [
            {"data": {}, "type": "session.started"},
            {"data": {"deliveryId": f"d_{turn_id}"}, "type": "delivery.admitted"},
            {
                "data": {
                    "cause": {"deliveryId": f"d_{turn_id}"},
                    "follows": None,
                    "turnId": turn_id,
                },
                "type": "turn.started",
            },
        ],
    )


class _Store:
    def __init__(self, initial: Mapping[str, Any], emitted: list[Any]) -> None:
        self.current: Any = initial
        self.emitted = emitted

    async def apply(self, change: Any, messages: Any = None) -> None:
        if isinstance(change, Mapping) and "events" in change:
            self.emitted.extend(change["events"])
            self.current = with_published(save_transition(self.current, change), change["events"])
        else:
            events = events_of(change)
            self.emitted.extend(events)
            self.current = with_published(self.current, events)

    def position(self) -> Any:
        return turn_position(self.view()["projection"])

    async def publish(self, publication: Any, messages: Any = None) -> None:
        events = events_of(publication)
        self.emitted.extend(events)
        self.current = with_published(self.current, events)

    def session(self) -> Any:
        return self.current

    def set_session(self, next: Any) -> None:
        self.current = next

    def view(self) -> Any:
        return session_view(stored_projection(self.current.get("state")), self.current.get("state"))


async def run_prose_step(initial: Mapping[str, Any]) -> tuple[list[Any], Any]:
    emitted: list[Any] = []
    ctx = ContextContainer()
    ctx.set(SessionIdKey, initial["sessionId"])
    ctx.set(SessionAgentKey, create_core_agent(model="openai/test-model").agent)
    enter_session_projection(ctx, initial.get("state"))
    host = HostPorts()

    async def resolve_model(_reference: Any) -> Any:
        raise Exception("unused")

    async def emit(publication: Any, messages: Any = None) -> None:
        emitted.extend(events_of(publication))

    runtime = StepRuntime(
        config=KernelConfig(ctx=ctx, resolve_model=resolve_model, tools={}),
        consume_defer_caller_steered_clear=lambda: False,
        ctx=ctx,
        emit=emit,
        ends_turn=False,
        final_reply_only=False,
        has_delegated_caller=False,
        host_ports=resolve_core_host(host),
        instrumentation=None,
        is_framework_tool=lambda _name: False,
        set_framework_tools=lambda _names: None,
    )
    store = _Store(initial, emitted)
    prose = ModelResponse(
        catalog={"entries": {}, "tools": {}},
        ends_turn_tools={},
        model_id="m",
        profile=resolve_model_profile("openai:m"),
        prompt_messages=list(initial["history"]),
        result={
            "finishReason": "stop",
            "response": {
                "messages": [
                    {"content": [{"text": "Here is prose.", "type": "text"}], "role": "assistant"}
                ]
            },
            "text": "Here is prose.",
            "toolCalls": [],
            "toolResults": [],
        },
    )

    async def run() -> Any:
        return await handle_step_result(runtime, store, prose)

    step = await with_core_host(host, run)
    return emitted, step


async def test_retries_up_to_2_times_across_compaction_then_fails_and_resets_on_a_new_turn() -> (
    None
):
    initial = open_turn_session("turn_0")
    _, first = await run_prose_step(initial)
    assert first["outcome"]["kind"] == "continue"
    assert FINAL_OUTPUT_MISSING in json.dumps(first["session"]["history"])

    after_compaction = {**first["session"], "history": []}
    _, second = await run_prose_step(after_compaction)
    assert second["outcome"]["kind"] == "continue"

    third_emitted, third = await run_prose_step(second["session"])
    assert third["outcome"]["kind"] != "continue"
    assert any(
        event["type"] == "turn.settled"
        and event["data"].get("outcome") == "failed"
        and (event["data"].get("error") or {}).get("code") == "OUTPUT_SCHEMA_NOT_FULFILLED"
        for event in third_emitted
    )

    _, next_turn = await run_prose_step(
        with_open_turn(
            {**third["session"], "outputSchema": initial["outputSchema"]},
            {"sequence": 2, "turnId": "turn_1"},
        )
    )
    assert next_turn["outcome"]["kind"] == "continue"
