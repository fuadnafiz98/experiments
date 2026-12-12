"""Tests of the ai-python tool adapter (``tools/ai_python.py``); it has no eve counterpart."""

from __future__ import annotations

from typing import Any

import ai
import pydantic

from eve_python.context.container import ContextContainer, context_storage
from eve_python.context.keys import SessionKey
from eve_python.execution.tool_port.call_executor import execute_calls
from eve_python.execution.tool_port.tool_call_io import (
    check_tool_call_input,
    tool_call_model_output,
)
from eve_python.harness.publication import events_of
from eve_python.harness.tools import decide_approval
from eve_python.tools.ai_python import harness_tool_definition, harness_tool_definitions


class Total(pydantic.BaseModel):
    total: int


@ai.tool
async def add(a: int, b: int = 2) -> Total:
    """Add two numbers."""
    return Total(total=a + b)


@ai.tool
async def count(n: int) -> Any:
    """Count up to n."""
    for i in range(n):
        yield {"i": i}


@ai.tool(require_approval=True)
async def deploy(env: str) -> str:
    """Deploy."""
    return f"deployed {env}"


@ai.tool(to_model_input=lambda total: f"The total is {total.total}.")
async def summed(a: int, b: int) -> Total:
    """Add, telling the model the total in words."""
    return Total(total=a + b)


def _ctx() -> ContextContainer:
    ctx = ContextContainer()
    ctx.set(
        SessionKey,
        {
            "auth": {"current": None, "initiator": None},
            "sessionId": "session-1",
            "turn": {"id": "turn_0", "sequence": 0},
        },
    )
    return ctx


async def _run(tools: dict[str, Any], calls: list[dict[str, Any]]) -> tuple[Any, list[Any]]:
    events: list[Any] = []

    async def publish(publication: Any, _messages: Any = None) -> None:
        events.extend(events_of(publication))

    ctx = _ctx()
    batch = await context_storage.run(
        ctx,
        lambda: execute_calls(
            calls,
            mode="evaluate",
            abort_signal=None,
            ctx=ctx,
            messages=[],
            publish=publish,
            tools=tools,
        ),
    )
    return batch, events


def test_declares_the_tool_with_its_json_schema_and_the_agent_s_idempotent_set() -> None:
    definitions = harness_tool_definitions([add, count], idempotent=["add"])
    assert set(definitions) == {"add", "count"}
    assert definitions["add"].idempotent is True
    assert definitions["count"].idempotent is False
    assert definitions["add"].description == "Add two numbers."
    assert add.tool.spec is not None
    assert definitions["add"].input_schema.json_schema("input") == add.tool.spec.params
    assert definitions["add"].approval is None


async def test_checks_input_against_the_json_schema_with_eve_s_messages() -> None:
    definition = harness_tool_definition(add)
    checked = await check_tool_call_input(definition, {"a": "x"}, "call-1")
    assert checked["kind"] == "invalid"
    assert checked["message"].startswith('Invalid input for tool "add":')
    assert checked["issues"] == [
        {"message": 'Instance type "string" is invalid. Expected "integer".', "path": ["a"]}
    ]
    assert await check_tool_call_input(definition, {"a": 1}, "call-1") == {
        "kind": "valid",
        "value": {"a": 1, "b": 2},  # JSON Schema defaults are filled in
    }


async def test_runs_the_function_and_makes_its_output_json() -> None:
    batch, events = await _run(
        {"add": harness_tool_definition(add)},
        [{"callId": "c1", "toolName": "add", "input": {"a": 1}}],
    )
    assert [entry["part"]["output"] for entry in batch["settled"]] == [
        {"type": "json", "value": {"total": 3}}
    ]
    types = [event["type"] for event in events]
    assert types.index("call.started") < types.index("call.settled")


async def test_streams_an_async_generator_and_settles_with_its_last_value() -> None:
    batch, events = await _run(
        {"count": harness_tool_definition(count)},
        [{"callId": "c1", "toolName": "count", "input": {"n": 3}}],
    )
    assert batch["settled"][0]["part"]["output"] == {"type": "json", "value": {"i": 2}}
    assert [event["type"] for event in events].count("call.started") == 1


async def test_require_approval_asks_a_person() -> None:
    definition = harness_tool_definition(deploy)
    decision = await context_storage.run(
        _ctx(), lambda: decide_approval(definition, call_id="c1", input={"env": "prod"})
    )
    assert decision.get("awaitsPerson") is True


async def test_to_model_input_becomes_to_model_output_over_the_return_type() -> None:
    definition = harness_tool_definition(summed)
    output = await tool_call_model_output(ContextContainer(), definition, {"total": 5}, "c1")
    assert output == {"type": "text", "value": "The total is 5."}


async def test_a_sync_function_runs_in_a_worker_thread() -> None:
    def shout(text: str) -> str:
        """Shout."""
        return text.upper()

    tool = ai.tool(shout)  # type: ignore[arg-type]
    definition = harness_tool_definition(tool)
    assert definition.execute is not None
    assert await definition.execute({"text": "hi"}, None) == "HI"
