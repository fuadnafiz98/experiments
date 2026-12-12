"""A deterministic stand-in model, the twin of
bench/compare/eve-app/agent/lib/directive-model.ts. Keep them in step.

It plays the script named in the latest user message, so every session is
independent of the others and both frameworks play exactly the same steps.
A user message "bench {json}" sets the script for its turn:

  tools     how many tool steps to run before answering (default 1)
  tool      which tool to call: "get_weather" or "approve_action"
  tokens    how many text tokens the answer has (default 8)
  delay_ms  pause after each text token (default 0)

Each model call counts the tool results after that user message: while fewer
than `tools`, it asks for one more tool call; then it streams the answer as
`tokens` deltas.
"""

from __future__ import annotations

import asyncio
import itertools
import json
import os
from collections.abc import AsyncGenerator
from typing import Any

from ai.types import events
from ai.types import messages as messages_

DEFAULTS = {"tools": 1, "tool": "get_weather", "tokens": 8, "delay_ms": 0}
_seq = itertools.count(1)


def _text(m: Any) -> str:
    return "".join(getattr(p, "text", "") or "" for p in m.parts if getattr(p, "kind", "") == "text")


def plan_step(messages: list[Any]) -> tuple[dict[str, Any], int]:
    last, directive = -1, dict(DEFAULTS)
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if m.role != "user":
            continue
        text = _text(m)
        at = text.find("bench {")
        if at < 0:
            continue
        last = i
        try:
            directive = {**DEFAULTS, **json.loads(text[at + 6 : text.index("}", at) + 1])}
        except ValueError:
            directive = dict(DEFAULTS)
        break
    done = 0
    for m in messages[last + 1 :]:
        if m.role == "tool":
            done += sum(1 for p in m.parts if getattr(p, "kind", "") == "tool_result")
    return directive, done


class _Provider:
    name = "bench"

    async def stream(
        self, model: Any, messages: list[messages_.Message], /, *, tools: Any = None, **_: Any
    ) -> AsyncGenerator[events.Event]:
        directive, done = plan_step(messages)
        yield events.StreamStart()
        if done < directive["tools"]:
            cid = f"call_{os.getpid()}_{next(_seq)}"
            args = json.dumps({"city": "Oslo"})
            name = directive["tool"]
            yield events.ToolStart(tool_call_id=cid, tool_name=name)
            yield events.ToolDelta(chunk=args, tool_call_id=cid)
            yield events.ToolEnd(
                tool_call_id=cid,
                tool_call=messages_.ToolCallPart(tool_call_id=cid, tool_name=name, tool_args=args),
            )
            yield events.StreamEnd(finish_reason="tool_call")
            return
        delay = directive["delay_ms"] / 1000
        yield events.TextStart(block_id="t0")
        for i in range(directive["tokens"]):
            yield events.TextDelta(chunk="w0" if i == 0 else f" w{i}", block_id="t0")
            if delay:
                await asyncio.sleep(delay)
        yield events.TextEnd(block_id="t0")
        yield events.StreamEnd(finish_reason="stop")

    async def generate(self, *a: Any, **k: Any) -> messages_.Message:
        raise NotImplementedError


class DirectiveModel:
    """`ai.models.ModelLike`: an id and a provider."""

    def __init__(self) -> None:
        self.id = "bench:directive"
        self.provider = _Provider()
