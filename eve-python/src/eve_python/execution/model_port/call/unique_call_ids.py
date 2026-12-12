"""Renaming tool call ids a provider repeats.

Port of ``execution/model-port/call/unique-call-ids.ts`` (upstream-eve/packages/eve/src). eve
wraps the AI SDK model with stream middleware; here an ai-python ``Middleware`` renames the ids
on ai-python stream events.
"""

from __future__ import annotations

from collections.abc import AsyncGenerator, Callable, Iterable
from typing import Any

import ai
from ai.models.core.middleware import Middleware, ModelRequest, wrap_model
from ai.types import events as ev


def with_unique_call_ids(model: Any, taken: Iterable[str]) -> Any:
    return wrap_model(_resolved(model), _UniqueCallIds(set(taken)))


def _resolved(model: Any) -> Any:
    return ai.get_model(model) if isinstance(model, str) else model


class _UniqueCallIds(Middleware):
    def __init__(self, taken: set[str]) -> None:
        self._taken = taken

    async def stream(  # type: ignore[override]
        self,
        request: ModelRequest,
        call_next: Callable[[ModelRequest], AsyncGenerator[ev.Event]],
    ) -> AsyncGenerator[ev.Event]:
        taken = self._taken
        renamed: dict[str, str] = {}
        streaming: set[str] = set()

        def introduce(id: str) -> str:
            next = id
            n = 2
            while next in taken:
                next = f"{id}_{n}"
                n += 1
            taken.add(next)
            if next == id:
                renamed.pop(id, None)
            else:
                renamed[id] = next
            return next

        def current(id: str) -> str:
            return renamed.get(id, id)

        async for event in call_next(request):
            if isinstance(event, (ev.ToolStart, ev.BuiltinToolStart)):
                streaming.add(event.tool_call_id)
                yield event.model_copy(update={"tool_call_id": introduce(event.tool_call_id)})
            elif isinstance(event, (ev.ToolDelta, ev.BuiltinToolDelta)):
                yield event.model_copy(update={"tool_call_id": current(event.tool_call_id)})
            elif isinstance(event, (ev.ToolEnd, ev.BuiltinToolEnd)):
                own = event.tool_call_id or event.tool_call.tool_call_id
                if own in streaming:
                    streaming.discard(own)
                    id = current(own)
                else:
                    id = introduce(own)
                yield event.model_copy(
                    update={
                        "tool_call_id": id,
                        "tool_call": event.tool_call.model_copy(update={"tool_call_id": id}),
                    }
                )
            elif isinstance(event, ev.BuiltinToolResult):
                id = current(event.tool_call_id or event.result.tool_call_id)
                yield event.model_copy(
                    update={
                        "tool_call_id": id,
                        "result": event.result.model_copy(update={"tool_call_id": id}),
                    }
                )
            else:
                yield event
