"""The client gate's agent: a scripted model that answers by rule, so eve's client can drive
approvals, steering, cancel, reconnect and a server kill without a real model.

(Commands are read from the last user message.)

- a message starting ``delete`` asks to call ``delete_file`` (which needs approval);
- after a tool result it says ``Done.``;
- ``talk`` streams a long, slow reply (for cancel, reconnect and kill);
- ``slow`` waits a second before any output (so a second message steers the call);
- anything else replies ``Heard: <the user messages since the last reply>``.
"""

from collections.abc import AsyncGenerator
from typing import Any

from eve_python.testing import Call, Step, play

NAME = "gate"


def _text(message: Any) -> str:
    return "".join(getattr(p, "text", "") for p in message.parts)


def choose(messages: list[Any]) -> Step:
    last = messages[-1]
    if last.role == "tool":
        return Step(text="Done.")
    texts: list[str] = []
    for message in reversed(messages):
        if message.role == "assistant":
            break
        if message.role == "user":
            texts.insert(0, _text(message))
    first = texts[-1] if texts else ""
    if first.startswith("delete"):
        return Step(calls=[Call("delete_file", {"path": "/tmp/x"})])
    if first.startswith("talk"):
        return Step(text=" ".join(["word"] * 300), delay=0.01)
    reply = Step(text="Heard: " + " | ".join(texts))
    if first.startswith("slow"):
        reply.pause = 1.0
    return reply


class _RuleProvider:
    name = "scripted"

    async def stream(self, model: Any, messages: list[Any], /, **_: Any) -> AsyncGenerator[Any]:
        async for event in play(choose(messages)):
            yield event

    async def generate(self, *a: Any, **k: Any) -> Any:
        raise NotImplementedError


class RuleModel:
    id = "gate-rules"

    def __init__(self) -> None:
        self.provider = _RuleProvider()


MODEL = RuleModel()
