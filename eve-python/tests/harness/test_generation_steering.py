"""Port of ``harness/generation-steering.test.ts``."""

from typing import Any

import pytest

from eve_python.harness.generation_steering import GenerationSteering
from eve_python.shared.abort import AbortController


def steered_after(event: dict[str, Any]) -> bool:
    steering = AbortController()
    generation = GenerationSteering(steering_signal=steering.signal)
    generation.begin()
    generation.before_event(event)
    steering.abort()
    generation.dispose()
    return generation.interrupted


def test_cuts_a_generation_that_has_published_nothing_a_reader_keeps() -> None:
    assert (
        steered_after(
            {
                "data": {"delta": "Thinking", "kind": "reasoning", "partId": "r"},
                "type": "content.delta",
            }
        )
        is True
    )


def test_keeps_a_generation_streaming_a_tool_calls_input() -> None:
    assert (
        steered_after({"data": {"callId": "call_0", "delta": '{"contents":'}, "type": "call.input"})
        is False
    )


def test_cuts_a_replacement_attempt_after_an_earlier_attempt_only_streamed_tool_call_input() -> (
    None
):
    steering = AbortController()
    generation = GenerationSteering(steering_signal=steering.signal)
    generation.begin()
    generation.before_event(
        {"data": {"callId": "call_0", "delta": '{"contents":'}, "type": "call.input"}
    )
    generation.begin()
    steering.abort()
    generation.dispose()
    assert generation.interrupted is True


def test_interrupts_immediately_when_discarding_an_attempt_that_streamed_tool_call_input() -> None:
    steering = AbortController()
    generation = GenerationSteering(steering_signal=steering.signal)
    generation.begin()
    generation.before_event(
        {"data": {"callId": "call_0", "delta": '{"contents":'}, "type": "call.input"}
    )
    steering.abort()
    assert generation.interrupted is False
    with pytest.raises(Exception, match=r"Model generation superseded by steering\."):
        generation.discard_attempt()
    assert generation.interrupted is True
    generation.dispose()


def test_keeps_a_replacement_attempt_when_an_earlier_attempt_streamed_assistant_text() -> None:
    steering = AbortController()
    generation = GenerationSteering(steering_signal=steering.signal)
    generation.begin()
    generation.before_event(
        {"data": {"delta": "Hello", "kind": "text", "partId": "t"}, "type": "content.delta"}
    )
    generation.before_event(
        {"data": {"callId": "call_0", "delta": '{"contents":'}, "type": "call.input"}
    )
    steering.abort()
    generation.discard_attempt()
    generation.begin()
    generation.dispose()
    assert generation.interrupted is False
