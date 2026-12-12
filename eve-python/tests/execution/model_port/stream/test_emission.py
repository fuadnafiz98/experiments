"""Port of ``execution/model-port/stream/emission.test.ts``."""

import asyncio
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest

from eve_python.execution.model_port.stream.emission import (
    StreamActionEmissionOptions,
    emit_stream_content,
)
from eve_python.harness.call_facts import call_started
from eve_python.harness.publication import events_of
from eve_python.harness.session_machine.commit import commit_of
from eve_python.testing.matchers import match_object
from eve_python.testing.session_machine import each_event

STATE = {
    "runId": "run_0",
    "sequence": 0,
    "sessionStarted": True,
    "stepIndex": 0,
    "turnId": "turn_0",
}


async def test_publishes_a_provider_call_before_its_delayed_result_arrives() -> None:
    events: list[Any] = []
    result = asyncio.Event()
    call = {
        "input": {"query": "weather"},
        "providerExecuted": True,
        "toolCallId": "search-1",
        "toolName": "web_search",
    }

    async def stream() -> AsyncIterator[dict[str, Any]]:
        yield {**call, "type": "tool-call"}
        await result.wait()
        yield {**call, "output": {"matches": 1}, "type": "tool-result"}

    async def record(event: Any, _messages: Any = None) -> None:
        events.append(event)

    emission = asyncio.ensure_future(emit_stream_content(each_event(record), STATE, stream()))
    try:
        for _ in range(20):
            await asyncio.sleep(0)
        assert [event["type"] for event in events] == ["call.requested", "call.started"]
    finally:
        result.set()
    await emission
    assert [event["type"] for event in events] == ["call.requested", "call.started", "call.settled"]
    match_object(events[-1]["data"], {"callId": "search-1", "outcome": "completed"})


@pytest.mark.parametrize(
    ("label", "previews", "hidden"),
    [(False, 0, True), (None, 1, None)],
    ids=["label=false", "label=undefined"],
)
async def test_introduces_an_invalid_call(label: Any, previews: int, hidden: Any) -> None:
    events: list[Any] = []

    async def stream() -> AsyncIterator[dict[str, Any]]:
        for part in [
            {"id": "call-react", "toolName": "react", "type": "tool-input-start"},
            {"delta": "[1]", "id": "call-react", "type": "tool-input-delta"},
            {"id": "call-react", "type": "tool-input-end"},
            {"input": "[1]", "toolCallId": "call-react", "toolName": "react", "type": "tool-call"},
            {"finishReason": "tool-calls", "type": "finish-step"},
        ]:
            yield part

    async def record(event: Any, _messages: Any = None) -> None:
        events.append(event)

    await emit_stream_content(
        each_event(record),
        STATE,
        stream(),
        StreamActionEmissionOptions(
            excluded_action_tool_names=set(),
            session_call=lambda _call_id: None,
            tools={
                "react": SimpleNamespace(
                    description="React to Alice's message with an emoji.",
                    input_schema={"type": "object"},
                    label=label,
                    name="react",
                )
            },
        ),
    )
    assert len([event for event in events if event["type"] == "call.input"]) == previews
    requested = next(event for event in events if event["type"] == "call.requested")
    match_object(requested["data"], {"inputError": {"code": "INVALID_TOOL_INPUT"}})
    assert requested["data"]["capability"].get("hidden") == hidden


async def test_waits_for_eager_on_tool_call_publications_to_finish_writing_before_resolving() -> (
    None
):
    delivered: list[str] = []
    release_requested = asyncio.Event()
    release_started = asyncio.Event()
    hold_stream = asyncio.Event()
    eager_publish_resolved = False
    eager_publish: list[asyncio.Future[None]] = []

    async def stream() -> AsyncIterator[dict[str, Any]]:
        yield {
            "input": {"city": "NYC"},
            "toolCallId": "call_eager",
            "toolName": "weather",
            "type": "tool-call",
        }
        await hold_stream.wait()
        yield {"finishReason": "tool-calls", "type": "finish-step"}

    async def emit(publication: Any, _messages: Any = None) -> None:
        for event in events_of(publication):
            if event["type"] == "call.requested":
                await release_requested.wait()
            if event["type"] == "call.started":
                await release_started.wait()
            delivered.append(event["type"])

    def on_tool_call(tool_call: Any, publish: Any) -> None:
        async def run() -> None:
            nonlocal eager_publish_resolved
            await publish(commit_of([call_started(tool_call["toolCallId"])]))
            eager_publish_resolved = True

        eager_publish.append(asyncio.ensure_future(run()))

    emission = asyncio.ensure_future(
        emit_stream_content(
            emit,
            STATE,
            stream(),
            StreamActionEmissionOptions(
                excluded_action_tool_names=set(),
                on_tool_call=on_tool_call,
                session_call=lambda _call_id: None,
                tools={
                    "weather": SimpleNamespace(
                        description="Look up weather.",
                        input_schema={"type": "object"},
                        label=None,
                        name="weather",
                    )
                },
            ),
        )
    )

    for _ in range(50):
        if eager_publish:
            break
        await asyncio.sleep(0)
    assert eager_publish
    await asyncio.sleep(0)
    assert delivered == []
    assert eager_publish_resolved is False

    release_requested.set()
    for _ in range(50):
        if delivered == ["call.requested"]:
            break
        await asyncio.sleep(0)
    assert delivered == ["call.requested"]
    assert eager_publish_resolved is False

    release_started.set()
    await eager_publish[0]
    assert eager_publish_resolved is True
    assert delivered == ["call.requested", "call.started"]

    hold_stream.set()
    await emission
