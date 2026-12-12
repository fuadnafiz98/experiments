"""Port of ``execution/core/harness-next.test.ts``.

eve's tests install ``next`` hooks with ``defineHarness({ next })``; authored harness hooks are not
ported, so these build the layer with ``next_harness`` (see ``testing/core_agent.py``). The test
with an authored ``tools`` stage (dynamic capability slots) is skipped for the same reason.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any, Literal, cast

import ai
import pytest

from eve_python.context.container import ContextContainer, context_storage
from eve_python.context.core_host import resolve_core_host
from eve_python.context.keys import SessionAgentKey, SessionIdKey, SessionKey
from eve_python.execution.core.harness_next import run_next_stage
from eve_python.execution.core.step_session import StepRuntime
from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.harness.final_output import FINAL_OUTPUT_MISSING
from eve_python.harness.messages import anchor_to_turn, create_user_message
from eve_python.harness.publication import events_of
from eve_python.harness.session_machine.commit import save_transition, session_view
from eve_python.harness.session_machine.current import enter_session_projection
from eve_python.harness.session_machine.state import read_turn_state
from eve_python.harness.session_machine.view import stored_projection, turn_position
from eve_python.harness.turn_client_context import get_turn_client_context_state
from eve_python.harness.types import KernelConfig
from eve_python.shared.harness_definition import Harness
from eve_python.testing.core_agent import create_core_agent, next_harness
from eve_python.testing.session_machine import with_published
from eve_python.tools.schema import define_json_schema


class _Store:
    """The test's ``SessionStore``: every change is folded into the stored projection."""

    def __init__(self, session: dict[str, Any], ctx: ContextContainer, emitted: list[Any]):
        self.current = session
        self.ctx = ctx
        self.emitted = emitted

    def _publish_events(self, events: Sequence[Any]) -> None:
        self.emitted.extend(events)
        self.current = with_published(self.current, events)
        enter_session_projection(self.ctx, self.current.get("state"))

    async def apply(self, change: Any, _messages: Any = None) -> None:
        if isinstance(change, Mapping) and "events" in change:
            self.emitted.extend(change["events"])
            self.current = with_published(save_transition(self.current, change), change["events"])
            enter_session_projection(self.ctx, self.current.get("state"))
        else:
            self._publish_events(events_of(change))

    async def publish(self, publication: Any, _messages: Any = None) -> None:
        self._publish_events(events_of(publication))

    def position(self) -> Any:
        return turn_position(self.view()["projection"])

    def session(self) -> dict[str, Any]:
        return self.current

    def set_session(self, next: dict[str, Any]) -> None:
        self.current = next

    def view(self) -> Any:
        return session_view(stored_projection(self.current.get("state")), self.current.get("state"))


def setup_harness_turn(
    harness: Harness | None = None, *, tools: Mapping[str, Any] | None = None
) -> tuple[list[Any], StepRuntime, Any]:
    current = with_published(
        {"compaction": {}, "continuationToken": "test:next", "history": [], "sessionId": "s-next"},
        [
            {"data": {}, "type": "session.started"},
            {"data": {"deliveryId": "d_0"}, "type": "delivery.admitted"},
            {
                "data": {"cause": {"deliveryId": "d_0"}, "follows": None, "turnId": "turn_0"},
                "type": "turn.started",
            },
        ],
    )
    emitted: list[Any] = []
    ctx = ContextContainer()
    ctx.set(SessionIdKey, "s-next")
    ctx.set_virtual_context(
        SessionKey,
        cast(Any, {"auth": {"current": None, "initiator": None}, "sessionId": "s-next"}),
    )
    core = (
        None if harness is None else create_core_agent(harness=harness, model="main", tools=tools)
    )
    if core is not None:
        ctx.set(SessionAgentKey, core.agent)
    enter_session_projection(ctx, cast(Any, current).get("state"))

    async def unused_model(_reference: Any) -> Any:
        raise RuntimeError("unused")

    async def emit(publication: Any, _messages: Any = None) -> None:
        emitted.extend(events_of(publication))

    runtime = StepRuntime(
        config=KernelConfig(
            ctx=ctx, resolve_model=unused_model, tools={} if core is None else core.tools
        ),
        consume_defer_caller_steered_clear=lambda: False,
        ctx=ctx,
        emit=emit,
        ends_turn=False,
        final_reply_only=False,
        has_delegated_caller=False,
        host_ports=resolve_core_host(None),
        instrumentation=None,
        is_framework_tool=lambda _name: False,
        set_framework_tools=lambda _names: None,
    )
    return emitted, runtime, _Store(current, ctx, emitted)


def settled_with_output(store: _Store) -> Any:
    async def settle(settled: Mapping[str, Any]) -> Any:
        output = settled.get("stepOutput")
        return {
            "outcome": {
                "kind": "settled",
                "turn": {"output": output if output is not None else ""},
            },
            "session": store.session(),
        }

    return settle


def idle(store: _Store) -> Any:
    async def settle(_settled: Mapping[str, Any]) -> Any:
        return {"outcome": {"kind": "idle"}, "session": store.session()}

    return settle


def settled(store: _Store) -> Any:
    async def settle(_settled: Mapping[str, Any]) -> Any:
        return {"outcome": {"kind": "settled"}, "session": store.session()}

    return settle


def failed_with(emitted: Sequence[Any]) -> list[Any]:
    return [
        (event["data"].get("error") or {}).get("code")
        for event in emitted
        if event["type"] == "turn.settled" and event["data"].get("outcome") == "failed"
    ]


def loop_limit_failed(emitted: Sequence[Any]) -> bool:
    return any(
        event["type"] == "turn.settled"
        and event["data"].get("outcome") == "failed"
        and (event["data"].get("error") or {}).get("code") == "HARNESS_LOOP_LIMIT"
        for event in emitted
    )


def tool(
    name: str, description: str, properties: Mapping[str, Any], execute: Any, **kw: Any
) -> Any:
    return HarnessToolDefinition(
        name=name,
        description=description,
        input_schema=define_json_schema(
            {
                "additionalProperties": False,
                "properties": dict(properties),
                "required": list(properties),
                "type": "object",
            }
        ),
        execute=execute,
        **kw,
    )


# -- runNextStage default policies ------------------------------------------------------------


async def test_keeps_prepared_direct_turn_input_before_the_harness_reply_in_history() -> None:
    def next(ctx: Any, _below: Any) -> Any:
        return {
            "settle": f"{ctx['input']}; history: "
            + ", ".join(str(m["content"]) for m in ctx["history"])
        }

    _, runtime, store = setup_harness_turn(next_harness(next))
    previous = create_user_message("user", "previous message")
    store.set_session({**store.session(), "history": [previous]})
    pending = anchor_to_turn(create_user_message("user", "hello"), "turn_0")
    result = await run_next_stage(
        runtime,
        store,
        {
            "defaultAction": lambda: {"model": True},
            "reason": "input",
            "settle": settled_with_output(store),
            "turnInput": [pending],
        },
    )
    assert result["outcome"] == {
        "kind": "settled",
        "turn": {"output": "hello; history: previous message, hello"},
    }
    assert result["session"]["history"] == [
        previous,
        pending,
        {"content": "hello; history: previous message, hello", "role": "assistant"},
    ]


async def test_uses_the_built_in_action_without_default_policies_for_an_unbound_session() -> None:
    _, runtime, store = setup_harness_turn()
    result = await run_next_stage(
        runtime,
        store,
        {
            "defaultAction": lambda: {"settle": "partial reply"},
            "modelRetry": "length",
            "modelTextEmitted": True,
            "reason": "model",
            "settle": settled_with_output(store),
        },
    )
    assert result["outcome"] == {"kind": "settled", "turn": {"output": "partial reply"}}
    assert result["session"]["history"] == []


@pytest.mark.parametrize(
    ("model_retry", "max", "notice"),
    [
        ("length", 3, "reached the output length limit"),
        ("missing_final_output", 2, FINAL_OUTPUT_MISSING),
    ],
)
async def test_applies_and_caps_the_next_policy(
    model_retry: Literal["length", "missing_final_output"], max: int, notice: str
) -> None:
    rewrite_retry = [model_retry == "missing_final_output"]

    async def next(_ctx: Any, below: Any) -> Any:
        action = await below()
        if "model" not in action or action["model"] is True:
            return action
        if rewrite_retry[0]:
            rewrite_retry[0] = False
            return {"model": True}
        return copy.deepcopy(action)

    _, runtime, store = setup_harness_turn(next_harness(next))

    async def request() -> Any:
        return await run_next_stage(
            runtime,
            store,
            {
                "defaultAction": lambda: {"settle": {}},
                "modelRetry": model_retry,
                "reason": "model",
                "settle": idle(store),
            },
        )

    if rewrite_retry[0]:
        assert (await request())["outcome"]["kind"] == "continue"
        assert store.session()["history"] == []
    for _ in range(max):
        assert (await request())["outcome"]["kind"] == "continue"
    assert (await request())["outcome"]["kind"] != "continue"
    history = store.session()["history"]
    assert (
        len([m for m in history if isinstance(m["content"], str) and notice in m["content"]]) == max
    )


# -- runNextStage loop step accounting ----------------------------------------------------------


async def test_does_not_cap_ordinary_model_loops_with_a_pass_through_next_layer() -> None:
    async def next(_ctx: Any, below: Any) -> Any:
        return await below()

    emitted, runtime, store = setup_harness_turn(next_harness(next))
    for _ in range(30):
        result = await run_next_stage(
            runtime,
            store,
            {
                "defaultAction": lambda: {"model": True},
                "reason": "model",
                "settle": settled_with_output(store),
            },
        )
        assert result["outcome"]["kind"] == "continue"

    next_state: Any = read_turn_state(store.session().get("state")).get("next") or {}
    assert next_state.get("steps") == 0

    final = await run_next_stage(
        runtime,
        store,
        {
            "defaultAction": lambda: {"settle": {"text": "done after 30 tool steps"}},
            "reason": "model",
            "settle": settled_with_output(store),
        },
    )
    assert final["outcome"] == {"kind": "settled", "turn": {"output": "done after 30 tool steps"}}
    assert not any(
        e["type"] == "turn.settled" and e["data"].get("outcome") == "failed" for e in emitted
    )


async def test_caps_harness_originated_model_message_continuations_at_25_steps() -> None:
    emitted, runtime, store = setup_harness_turn(
        next_harness(lambda _ctx, _below: {"model": {"message": "try again"}})
    )
    run = {
        "defaultAction": lambda: {"settle": {"text": "done"}},
        "reason": "model",
        "settle": idle(store),
    }
    for _ in range(25):
        assert (await run_next_stage(runtime, store, run))["outcome"]["kind"] == "continue"  # type: ignore[arg-type]
    capped = await run_next_stage(runtime, store, run)  # type: ignore[arg-type]
    assert capped["outcome"]["kind"] != "continue"
    assert loop_limit_failed(emitted)


@pytest.mark.parametrize("calls_below", [True, False])
async def test_caps_settle_to_model_redirects_at_25_steps(calls_below: bool) -> None:
    redirects: list[int] = []

    async def next(ctx: Any, below: Any) -> Any:
        redirects.append(ctx["continuations"])
        if not calls_below:
            return {"model": True}
        action = await below()
        return {"model": True} if "settle" in action else action

    emitted, runtime, store = setup_harness_turn(next_harness(next))
    run = {
        "defaultAction": lambda: {"settle": {"text": "done"}},
        "reason": "model",
        "settle": idle(store),
    }
    for _ in range(25):
        assert (await run_next_stage(runtime, store, run))["outcome"]["kind"] == "continue"  # type: ignore[arg-type]
    capped = await run_next_stage(runtime, store, run)  # type: ignore[arg-type]
    assert capped["outcome"]["kind"] != "continue"
    assert loop_limit_failed(emitted)
    assert redirects == list(range(26))


# -- runNextStage actions -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "returned",
    [
        pytest.param(None, id="undefined"),
        pytest.param({"settle": None}, id="an unset settle"),
        pytest.param({"model": None}, id="a null model"),
        pytest.param({"call": [{"input": {}}]}, id="a call without a tool name"),
        pytest.param({"wait": "forever"}, id="an unknown wait"),
    ],
)
async def test_fails_the_turn_with_harness_failed_when_next_returns(returned: Any) -> None:
    emitted, runtime, store = setup_harness_turn(next_harness(lambda _ctx, _below: returned))
    result = await run_next_stage(
        runtime,
        store,
        {"defaultAction": lambda: {"model": True}, "reason": "model", "settle": idle(store)},
    )
    assert result["outcome"]["kind"] != "continue"
    assert failed_with(emitted) == ["HARNESS_FAILED"]


async def test_keeps_the_turn_input_in_history_when_next_waits_for_tasks() -> None:
    _, base, store = setup_harness_turn(next_harness(lambda _ctx, _below: {"wait": "tasks"}))

    class _Tasks:
        def working_task_ids(self, _session: Any) -> list[str]:
            return ["task_1"]

    runtime = replace(base, host_ports=replace(base.host_ports, background_tasks=_Tasks()))
    pending = anchor_to_turn(create_user_message("user", "Alice asks for the report."), "turn_0")
    result = await run_next_stage(
        runtime,
        store,
        {
            "defaultAction": lambda: {"model": True},
            "reason": "input",
            "settle": idle(store),
            "turnInput": [pending],
        },
    )
    assert result["outcome"] == {
        "hold": {"kind": "tasks", "taskIds": ["task_1"]},
        "kind": "waiting",
    }
    assert store.session()["history"] == [pending]


async def test_orders_a_harness_message_after_the_turn_input_it_answers() -> None:
    _, runtime, store = setup_harness_turn(
        next_harness(lambda _ctx, _below: {"model": {"message": "Check the calendar first."}})
    )
    pending = anchor_to_turn(create_user_message("user", "Book Bob a meeting."), "turn_0")

    async def run(run_model: Any = None) -> Any:
        input: dict[str, Any] = {
            "defaultAction": lambda: {"model": True},
            "reason": "input",
            "settle": idle(store),
            "turnInput": [pending],
        }
        if run_model is not None:
            input["runModel"] = run_model
        return await run_next_stage(runtime, store, input)  # type: ignore[arg-type]

    tail: list[Any] = []

    async def run_model(appended: Any = None) -> Any:
        tail.append(appended)
        return {"outcome": {"kind": "continue"}, "session": store.session()}

    await run(run_model)
    assert store.session()["history"] == []
    assert tail[0]["content"] == "Check the calendar first."
    assert tail[0]["role"] == "user"

    await run()
    history = store.session()["history"]
    assert history[0] == pending
    assert history[1]["content"] == "Check the calendar first."
    assert history[1]["role"] == "user"
    assert len(history) == 2


async def test_fails_the_turn_with_harness_failed_when_a_harness_call_has_invalid_input() -> None:
    executed: list[Any] = []

    async def weather(input: Any, _options: Any) -> Any:
        executed.append(input)
        return {"sunny": True}

    emitted, runtime, store = setup_harness_turn(
        next_harness(lambda _ctx, _below: {"call": [{"input": {"city": 42}, "tool": "weather"}]}),
        tools={
            "weather": tool(
                "weather", "Read the weather for a city.", {"city": {"type": "string"}}, weather
            )
        },
    )
    result = await run_next_stage(
        runtime,
        store,
        {"defaultAction": lambda: {"model": True}, "reason": "model", "settle": idle(store)},
    )
    assert result["outcome"]["kind"] != "continue"
    errors = [
        event["data"]["error"]
        for event in emitted
        if event["type"] == "turn.settled" and event["data"].get("error") is not None
    ]
    assert len(errors) == 1
    assert errors[0]["code"] == "HARNESS_FAILED"
    assert 'called tool "weather" with invalid input' in errors[0]["message"]
    assert executed == []


def _call_on_input(call: Mapping[str, Any]) -> Harness:
    async def next(ctx: Any, below: Any) -> Any:
        return {"call": [call]} if ctx["reason"] == "input" else await below()

    return next_harness(next)


async def test_persists_turn_client_context_when_next_returns_call_on_reason_input() -> None:
    async def weather(input: Any, _options: Any) -> Any:
        return {"city": input["city"], "temp": 20}

    _, runtime, store = setup_harness_turn(
        _call_on_input({"input": {"city": "Paris"}, "tool": "weather"}),
        tools={"weather": tool("weather", "Get weather", {"city": {"type": "string"}}, weather)},
    )
    turn_input = [anchor_to_turn(create_user_message("user", "Weather?"), "turn_0")]
    client_context = ["User is viewing Paris dashboard."]

    result = await run_next_stage(
        runtime,
        store,
        {
            "clientContext": client_context,
            "defaultAction": lambda: {"model": True},
            "reason": "input",
            "settle": settled(store),
            "turnInput": turn_input,
        },
    )
    assert result["outcome"]["kind"] == "continue"
    stored = get_turn_client_context_state(result["session"].get("state"), "turn_0")
    assert stored is not None
    assert stored["messages"] == client_context


async def test_passes_schema_parsed_defaults_when_executing_harness_call() -> None:
    received: list[Any] = []

    # eve's zod schema has ``unit: z.enum(["c", "f"]).default("c")``; an ai-python tool's
    # pydantic validator fills the same default.
    @ai.tool
    async def weather(city: str, unit: Literal["c", "f"] = "c") -> dict[str, Any]:
        """Get weather"""
        received.append({"city": city, "unit": unit})
        return {"ok": True}

    _, runtime, store = setup_harness_turn(
        _call_on_input({"input": {"city": "Paris"}, "tool": "weather"}),
        tools={"weather": weather},
    )

    async def run() -> Any:
        return await run_next_stage(
            runtime,
            store,
            {"defaultAction": lambda: {"model": True}, "reason": "input", "settle": settled(store)},
        )

    result = await context_storage.run(runtime.ctx, run)
    assert result["outcome"]["kind"] == "continue"
    assert received == [{"city": "Paris", "unit": "c"}]


async def test_settles_the_turn_when_a_harness_call_runs_a_tool_that_ends_the_turn() -> None:
    settled_outputs: list[Any] = []

    async def no_reply(_input: Any, _options: Any) -> Any:
        return {"silent": True}

    _, runtime, store = setup_harness_turn(
        _call_on_input({"input": {}, "tool": "no_reply"}),
        tools={
            "no_reply": tool("no_reply", "End the turn silently.", {}, no_reply, ends_turn=True)
        },
    )

    async def settle(input: Mapping[str, Any]) -> Any:
        settled_outputs.append(input.get("stepOutput"))
        return {"outcome": {"kind": "settled"}, "session": store.session()}

    async def run() -> Any:
        return await run_next_stage(
            runtime,
            store,
            {"defaultAction": lambda: {"model": True}, "reason": "input", "settle": settle},
        )

    result = await context_storage.run(runtime.ctx, run)
    assert result["outcome"]["kind"] == "settled"
    assert settled_outputs == [None]


async def test_enforces_session_usage_limits_before_executing_harness_call_batches() -> None:
    executed: list[bool] = []

    async def metered(_input: Any, _options: Any) -> Any:
        executed.append(True)
        return {"ok": True}

    _, runtime, store = setup_harness_turn(
        _call_on_input({"input": {}, "tool": "metered"}),
        tools={"metered": tool("metered", "Metered tool.", {}, metered)},
    )
    session = with_published(
        store.session(),
        [
            {
                "data": {
                    "kind": "decision",
                    "usage": {
                        "cacheReadTokens": 0,
                        "cacheWriteTokens": 0,
                        "inputTokens": 1_000,
                        "outputTokens": 1_000,
                    },
                },
                "type": "usage.recorded",
            }
        ],
    )
    store.set_session(session)
    enter_session_projection(runtime.ctx, session.get("state"))
    limited = replace(runtime, config=replace(runtime.config, session_usage_limit=lambda *_: True))

    async def run() -> Any:
        return await run_next_stage(
            limited,
            store,
            {"defaultAction": lambda: {"model": True}, "reason": "input", "settle": settled(store)},
        )

    result = await context_storage.run(limited.ctx, run)
    assert executed == []
    assert result["outcome"]["kind"] != "continue"


@pytest.mark.skip(
    reason="Needs an authored harness `tools` stage (defineHarness hooks are roadmap 3.x)."
)
async def test_reevaluates_dynamic_capability_slots_before_executing_harness_call() -> None:
    pass
