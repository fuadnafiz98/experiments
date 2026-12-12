"""Port of ``execution/model-port/call/unique-call-ids.test.ts``.

eve streams AI SDK provider parts through stream middleware; here the wrapped model is an
ai-python model and the parts are ai-python events: ``tool-input-start``/``-delta`` are
``ToolStart``/``ToolDelta``, ``tool-input-end`` with ``tool-call`` is one ``ToolEnd``, and a
provider-executed call and its result are ``BuiltinToolEnd``/``BuiltinToolResult``.
"""

from collections.abc import AsyncGenerator, Sequence
from typing import Any

import pytest
from ai.types import events as ev
from ai.types import messages as msg

from eve_python.execution.model_port.call.unique_call_ids import with_unique_call_ids


class _Provider:
    name = "test"

    def __init__(self, events: Sequence[ev.Event]) -> None:
        self.events = events

    async def stream(self, model: Any, messages: Any, /, **_: Any) -> AsyncGenerator[ev.Event]:
        for event in self.events:
            yield event
        yield ev.StreamEnd(finish_reason="tool_call")


class _Model:
    id = "test"

    def __init__(self, events: Sequence[ev.Event]) -> None:
        self.provider = _Provider(events)


def model_streaming(events: Sequence[ev.Event]) -> _Model:
    return _Model(events)


_LABELS = {
    ev.ToolStart: "tool-input-start",
    ev.ToolDelta: "tool-input-delta",
    ev.ToolEnd: "tool-call",
    ev.BuiltinToolEnd: "tool-call",
    ev.BuiltinToolResult: "tool-result",
}


async def streamed(model: Any) -> list[str]:
    out: list[str] = []
    async for event in model.provider.stream(model, []):
        label = _LABELS.get(type(event))
        if label is None:
            continue
        own = getattr(event, "tool_call", None) or getattr(event, "result", None)
        if own is not None:
            assert own.tool_call_id == event.tool_call_id
        out.append(f"{label} {event.tool_call_id}")
    return out


def call(tool_call_id: str) -> ev.ToolEnd:
    return ev.ToolEnd(
        tool_call_id=tool_call_id,
        tool_call=msg.ToolCallPart(tool_call_id=tool_call_id, tool_name="lookup", tool_args="{}"),
    )


async def test_passes_ids_through_when_nothing_holds_them() -> None:
    model = with_unique_call_ids(model_streaming([call("call_1"), call("call_2")]), ["call_0"])
    assert await streamed(model) == ["tool-call call_1", "tool-call call_2"]


async def test_renames_a_call_that_repeats_a_taken_id_with_every_part_that_refers_to_it() -> None:
    model = with_unique_call_ids(
        model_streaming(
            [
                ev.ToolStart(tool_call_id="call_0", tool_name="lookup"),
                ev.ToolDelta(tool_call_id="call_0", chunk="{}"),
                call("call_0"),
            ]
        ),
        ["call_0"],
    )
    assert await streamed(model) == [
        "tool-input-start call_0_2",
        "tool-input-delta call_0_2",
        "tool-call call_0_2",
    ]


async def test_gives_two_calls_of_one_response_that_share_an_id_each_their_own() -> None:
    model = with_unique_call_ids(model_streaming([call("call_0"), call("call_0")]), [])
    assert await streamed(model) == ["tool-call call_0", "tool-call call_0_2"]


async def test_skips_past_renamed_ids_already_taken_and_keeps_a_providers_result_on_its_call() -> (
    None
):
    model = with_unique_call_ids(
        model_streaming(
            [
                ev.BuiltinToolEnd(
                    tool_call_id="call_0",
                    tool_call=msg.BuiltinToolCallPart(tool_call_id="call_0", tool_name="lookup"),
                ),
                ev.BuiltinToolResult(
                    tool_call_id="call_0",
                    result=msg.BuiltinToolReturnPart(
                        tool_call_id="call_0", tool_name="lookup", result={"found": True}
                    ),
                ),
            ]
        ),
        ["call_0", "call_0_2"],
    )
    assert await streamed(model) == ["tool-call call_0_3", "tool-result call_0_3"]


def test_wraps_a_model_on_an_earlier_specification() -> None:
    pytest.skip("AI SDK model specification versions have no ai-python counterpart.")


def test_resolves_a_model_named_by_a_string_and_renames_its_calls() -> None:
    pytest.skip(
        "eve resolves a string through the AI SDK default provider (the Vercel AI Gateway); "
        "eve-python resolves it with ai.get_model and never uses the gateway."
    )
