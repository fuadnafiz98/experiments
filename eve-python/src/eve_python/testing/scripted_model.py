"""eve's scripted model, as an ai-python model.

Port of ``testing/scripted-model.ts`` (upstream-eve/packages/eve/src). eve scripts an AI SDK
``MockLanguageModelV4``; here the model is an ai-python ``ModelLike`` whose provider streams
ai-python events for each scripted turn: a text turn is a text block, a tool-call turn is one
``ToolEnd`` per call (eve's mock sends bare ``tool-call`` parts, no input deltas). ``calls``
records each request as ``{"messages", "tools", "params"}`` with ai-python values.
``run_core_turn`` needs the embedded core session, which is not ported yet.
"""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import AsyncGenerator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from ai.types import events as ev
from ai.types import messages as msg
from ai.types.usage import Usage

USAGE = Usage(input_tokens=1, output_tokens=1)

type ScriptedTurn = str | Mapping[str, Any]
type ScriptedStep = (
    ScriptedTurn | Callable[[Mapping[str, Any], int], ScriptedTurn | Awaitable[ScriptedTurn]]
)

_FINISH = {"stop": "stop", "length": "length", "other": "other", "tool-calls": "tool_call"}


def make_usage(custom: Mapping[str, Any] | None = None) -> Usage:
    input = (custom or {}).get("inputTokens", 10)
    output = (custom or {}).get("outputTokens", 5)
    return Usage(
        input_tokens=input,
        output_tokens=output,
        cache_read_tokens=0,
        cache_write_tokens=0,
        reasoning_tokens=0,
    )


def _serialize_input(input: Any) -> str:
    return input if isinstance(input, str) else json.dumps(input, separators=(",", ":"))


def text_stream_events(text: str, custom_usage: Mapping[str, Any] | None = None) -> list[ev.Event]:
    return [
        ev.StreamStart(),
        ev.TextStart(block_id="answer"),
        ev.TextDelta(block_id="answer", chunk=text),
        ev.TextEnd(block_id="answer"),
        ev.StreamEnd(
            finish_reason="stop", usage=USAGE if custom_usage is None else make_usage(custom_usage)
        ),
    ]


def tool_calls_stream_events(
    calls: Sequence[Mapping[str, Any]],
    finish_reason: str = "tool-calls",
    custom_usage: Mapping[str, Any] | None = None,
) -> list[ev.Event]:
    """``calls`` are ``{"input": str, "toolCallId", "toolName"}``."""
    return [
        ev.StreamStart(),
        *(_tool_end(call["toolCallId"], call["toolName"], call["input"]) for call in calls),
        ev.StreamEnd(
            finish_reason=_FINISH[finish_reason],
            usage=USAGE if custom_usage is None else make_usage(custom_usage),
        ),
    ]


def _tool_end(call_id: str, name: str, args: str) -> ev.ToolEnd:
    return ev.ToolEnd(
        tool_call_id=call_id,
        tool_call=msg.ToolCallPart(tool_call_id=call_id, tool_name=name, tool_args=args),
    )


def scripted_stream_events(turn: ScriptedTurn, call_index: int = 1) -> list[ev.Event]:
    if isinstance(turn, str):
        return scripted_stream_events({"text": turn}, call_index)
    if "text" in turn:
        id = f"t-{call_index}"
        unified = turn.get("finishReason", "stop")
        return [
            ev.StreamStart(),
            ev.TextStart(block_id=id),
            ev.TextDelta(block_id=id, chunk=turn["text"]),
            ev.TextEnd(block_id=id),
            ev.StreamEnd(finish_reason=_FINISH[unified], usage=make_usage(turn.get("usage"))),
        ]
    calls = [turn["toolCall"]] if "toolCall" in turn else list(turn["toolCalls"])
    unified = turn.get("finishReason", "tool-calls")
    return [
        ev.StreamStart(),
        *(
            _tool_end(
                call.get("id") or f"call-{call_index}-{index + 1}",
                call["name"],
                _serialize_input(call.get("input")),
            )
            for index, call in enumerate(calls)
        ),
        ev.StreamEnd(finish_reason=_FINISH[unified], usage=make_usage(turn.get("usage"))),
    ]


@dataclass
class _ScriptedProvider:
    steps: Sequence[ScriptedStep] | Callable[[Mapping[str, Any], int], Any]
    chunk_delay_s: float | None
    name: str
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def stream(
        self,
        model: Any,
        messages: list[msg.Message],
        /,
        *,
        tools: Sequence[Any] | None = None,
        output_type: Any = None,
        params: Any = None,
    ) -> AsyncGenerator[ev.Event]:
        options = {"messages": messages, "params": params, "tools": tools}
        self.calls.append(options)
        call_index = len(self.calls)
        if callable(self.steps):
            resolved = self.steps(options, call_index)
        else:
            if len(self.steps) == 0:
                raise RuntimeError(f"Scripted model received unexpected call #{call_index}.")
            entry = self.steps[min(call_index - 1, len(self.steps) - 1)]
            resolved = entry(options, call_index) if callable(entry) else entry
        if inspect.isawaitable(resolved):
            resolved = await resolved
        if isinstance(resolved, Mapping) and "error" in resolved:
            raise resolved["error"]
        for event in scripted_stream_events(resolved, call_index):
            if self.chunk_delay_s is not None:
                await asyncio.sleep(self.chunk_delay_s)
            yield event

    async def generate(self, *args: Any, **kwargs: Any) -> msg.Message:
        raise NotImplementedError


class ScriptedLanguageModel:
    """An ai-python ``ModelLike`` that plays scripted turns."""

    def __init__(self, provider: _ScriptedProvider, id: str) -> None:
        self.id = id
        self.provider = provider


@dataclass(frozen=True)
class ScriptedModelHandle:
    model: ScriptedLanguageModel

    @property
    def calls(self) -> list[dict[str, Any]]:
        return self.model.provider.calls

    def call_count(self) -> int:
        return len(self.model.provider.calls)


def create_scripted_model(
    steps: Sequence[ScriptedStep] | Callable[[Mapping[str, Any], int], Any],
    *,
    chunk_delay_ms: float | None = 0,
    model_id: str = "mock-model-id",
    provider: str = "mock-provider",
) -> ScriptedModelHandle:
    return ScriptedModelHandle(
        model=ScriptedLanguageModel(
            _ScriptedProvider(
                steps=steps,
                chunk_delay_s=None if chunk_delay_ms is None else chunk_delay_ms / 1000,
                name=provider,
            ),
            model_id,
        )
    )


async def run_core_turn(**_: Any) -> Any:
    raise NotImplementedError(
        "The embedded core session (embed/core-session) is roadmap 3.x in docs/plan.md"
    )
