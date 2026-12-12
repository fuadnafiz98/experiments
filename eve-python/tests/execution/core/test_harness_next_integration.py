"""Port of ``execution/core/harness-next.integration.test.ts``.

Turns run through ``run_core_turn`` (``run_core_step`` with a scripted model and the stream
checker). The ``next`` hooks are installed with ``next_harness`` (authored harness hooks are not
ported). The durable builtin tool test is skipped: the fenced host's durable tools and their
continuation driver are not ported.
"""

from __future__ import annotations

from typing import Any

import pytest

from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.testing.core_agent import next_harness
from eve_python.testing.core_session import prompt_of, run_core_turn, settled_output, user_texts
from eve_python.tools.schema import define_json_schema


def empty_tool(name: str, description: str, output: Any) -> HarnessToolDefinition:
    async def execute(_input: Any, _options: Any) -> Any:
        return output

    return HarnessToolDefinition(
        name=name,
        description=description,
        input_schema=define_json_schema({"properties": {}, "type": "object"}),
        execute=execute,
    )


@pytest.mark.parametrize("proposer", ["model", "harness"])
@pytest.mark.skip(reason="Durable builtin tools (hosts/fenced/durable-tools.ts) are not ported.")
async def test_uses_the_durable_driver_for_a_builtin_durable_tool(proposer: str) -> None:
    pass


async def test_sends_a_harness_message_after_the_turn_input_that_prompted_it() -> None:
    message = "Book Bob a meeting with Alice."
    note = "Check both calendars before booking."

    async def next(ctx: Any, below: Any) -> Any:
        return {"model": {"message": note}} if ctx["reason"] == "input" else await below()

    calls, result, _ = await run_core_turn(
        harness=next_harness(next, extends=False),
        message=message,
        steps=["Booked for Tuesday."],
    )

    assert settled_output(result) == "Booked for Tuesday."
    texts = [text for text in user_texts(calls[0]) if text == message or note in text]
    assert len(texts) == 2
    assert texts[0] == message
    assert note in texts[1]


async def test_does_not_replay_reason_input_on_subsequent_tool_loop_model_steps() -> None:
    reasons: list[str] = []
    note = "Initial policy guidance."

    async def next(ctx: Any, below: Any) -> Any:
        reasons.append(ctx["reason"])
        return {"model": {"message": note}} if ctx["reason"] == "input" else await below()

    calls, result, _ = await run_core_turn(
        harness=next_harness(next, extends=False),
        message="Check policy.",
        steps=[{"toolCall": {"input": {}, "name": "lookup"}}, "Policy verified."],
        tools={"lookup": empty_tool("lookup", "Look up a policy.", {"ok": True})},
    )

    assert settled_output(result) == "Policy verified."
    assert reasons == ["input", "model", "model"]
    assert len([text for text in user_texts(calls[-1]) if note in text]) == 1


async def test_does_not_replay_reason_call_on_subsequent_tool_loop_model_steps() -> None:
    reasons: list[str] = []

    async def next(ctx: Any, below: Any) -> Any:
        reasons.append(ctx["reason"])
        if ctx["reason"] == "input":
            return {"call": [{"input": {}, "tool": "prefetch"}]}
        return await below()

    calls, result, _ = await run_core_turn(
        harness=next_harness(next, extends=False),
        message="Summarize account.",
        steps=[{"toolCall": {"input": {}, "name": "lookup"}}, "Account summarized."],
        tools={
            "lookup": empty_tool("lookup", "Look up details.", {"ok": True}),
            "prefetch": empty_tool("prefetch", "Prefetch context.", {"loaded": True}),
        },
    )

    assert settled_output(result) == "Account summarized."
    assert reasons == ["input", "call", "model", "model"]
    assert len(prompt_of(calls[-1])) > 0
