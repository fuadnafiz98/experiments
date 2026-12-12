"""A scripted model for tests and the differential harness.

The port of eve's `createScriptedModel` (`testing/scripted-model.ts`) in
the shape the ai-python fork expects of a model (`ai.models.ModelLike`).
Fork PR F11 moves it into the fork. Each call plays the next step: text,
tool calls, or both, with an optional delay between tokens so steering and
cancel can land mid-stream.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import uuid
from collections.abc import AsyncGenerator, Sequence
from typing import Any

import ai
from ai.types import events
from ai.types import messages as messages_


@dataclasses.dataclass
class Call:
    name: str
    args: dict[str, Any]


@dataclasses.dataclass
class Step:
    text: str = ""
    calls: Sequence[Call] = ()
    #: Seconds between text tokens.
    delay: float = 0.0
    #: Raise this before any output, to test transport retries.
    error: BaseException | None = None
    #: Seconds to wait before any output (to steer or cancel a call that has not streamed).
    pause: float = 0.0


def text(t: str, delay: float = 0.0) -> Step:
    return Step(text=t, delay=delay)


def call(name: str, **args: Any) -> Step:
    return Step(calls=[Call(name, args)])


class HistoryError(ValueError):
    """History a real provider would reject (raised like a 400)."""


def check_history(messages: Sequence[messages_.Message]) -> None:
    """The ordering rules providers enforce on tool use: the results of an
    assistant message's tool calls come right after it, one per call, each
    exactly once."""
    pending: list[str] = []  # tool calls waiting for results
    seen: set[str] = set()
    for i, m in enumerate(messages):
        if m.role == "tool":
            for part in m.parts:
                cid = getattr(part, "tool_call_id", None)
                if cid is None:
                    continue
                if cid in seen:
                    raise HistoryError(f"message {i}: duplicate result for {cid}")
                if cid not in pending:
                    raise HistoryError(f"message {i}: result for {cid} follows no open call")
                pending.remove(cid)
                seen.add(cid)
            continue
        if pending:
            raise HistoryError(f"message {i} ({m.role}) comes before the results of {pending}")
        if m.role == "assistant":
            pending = [p.tool_call_id for p in m.parts if isinstance(p, messages_.ToolCallPart)]
    if pending:
        raise HistoryError(f"the history ends with unanswered calls {pending}")


async def play(step: Step) -> AsyncGenerator[events.Event]:
    """The ai-python stream events of one scripted step."""
    if step.pause:
        await asyncio.sleep(step.pause)
    if step.error is not None:
        raise step.error
    yield events.StreamStart()
    if step.text:
        yield events.TextStart(block_id="t0")
        words = step.text.split(" ")
        for i, w in enumerate(words):
            yield events.TextDelta(chunk=w if i == 0 else " " + w, block_id="t0")
            if step.delay:
                await asyncio.sleep(step.delay)
        yield events.TextEnd(block_id="t0")
    for c in step.calls:
        cid = "call_" + uuid.uuid4().hex[:12]
        args = json.dumps(c.args)
        yield events.ToolStart(tool_call_id=cid, tool_name=c.name)
        yield events.ToolDelta(chunk=args, tool_call_id=cid)
        yield events.ToolEnd(
            tool_call_id=cid,
            tool_call=messages_.ToolCallPart(tool_call_id=cid, tool_name=c.name, tool_args=args),
        )
    yield events.StreamEnd(finish_reason="tool_call" if step.calls else "stop")


class _Provider:
    name = "scripted"

    def __init__(self, steps: Sequence[Step | str]) -> None:
        self.steps = [text(s) if isinstance(s, str) else s for s in steps]
        self.played = 0
        self.requests: list[list[messages_.Message]] = []
        self.validate = True

    async def stream(
        self, model: Any, messages: list[messages_.Message], /, *, tools: Any = None, **_: Any
    ) -> AsyncGenerator[events.Event]:
        self.requests.append(list(messages))
        if self.validate:
            check_history(messages)
        if self.played >= len(self.steps):
            step = Step(text="(script ended)")
        else:
            step = self.steps[self.played]
        self.played += 1
        async for event in play(step):
            yield event

    async def generate(self, *a: Any, **k: Any) -> messages_.Message:
        raise NotImplementedError


class ScriptedModel:
    """`ai.models.ModelLike`: an id and a provider."""

    def __init__(self, steps: Sequence[Step | str], id: str = "scripted") -> None:
        self.id = id
        self.provider = _Provider(steps)

    @property
    def calls(self) -> int:
        return self.provider.played

    @property
    def requests(self) -> list[list[messages_.Message]]:
        return self.provider.requests


__all__ = ["Call", "ScriptedModel", "Step", "ai", "call", "play", "text"]
