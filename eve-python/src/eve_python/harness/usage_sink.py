"""Records auxiliary model usage (spent outside a turn's own runs) into the session.

Port of ``harness/usage-sink.ts`` (upstream-eve/packages/eve/src). eve keys a sink by the
active context container (a ``WeakMap``); here it is a dict keyed by the container's ``id``
that holds the container too, so a recycled ``id`` cannot alias.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

from eve_python.context.container import (
    AlsContext,
    context_scope_value,
    context_storage,
    with_context_scope_value,
)
from eve_python.context.logging import create_logger
from eve_python.harness.facts import usage_of
from eve_python.harness.session_machine.runs import record_usage as record_usage_fact
from eve_python.harness.types import SessionPublication

type Publish = Callable[..., Awaitable[None]]

_USAGE_CALL = "eve.usageCall"
_USAGE_IN_EFFECT = "eve.usageInEffect"

_log = create_logger("harness.usage-sink")


class _UsageSink:
    __slots__ = ("pending", "publish")

    def __init__(self, publish: Publish) -> None:
        self.publish = publish
        self.pending: list[Awaitable[Any]] = []


_sinks: dict[int, tuple[AlsContext, _UsageSink]] = {}


def _active_sink() -> _UsageSink | None:
    ctx = context_storage.get_store()
    if ctx is None:
        return None
    entry = _sinks.get(id(ctx))
    return None if entry is None or entry[0] is not ctx else entry[1]


async def with_usage_sink[T](
    ctx: AlsContext, publish: Publish, fn: Callable[[], Awaitable[T]]
) -> T:
    sink = _UsageSink(publish)
    previous = _sinks.get(id(ctx))
    _sinks[id(ctx)] = (ctx, sink)
    try:
        result = await fn()
    finally:
        if previous is None:
            _sinks.pop(id(ctx), None)
        else:
            _sinks[id(ctx)] = previous
    await asyncio.gather(*sink.pending)
    return result


def with_usage_call[T](call_id: str, fn: Callable[[], T], publish: Publish | None = None) -> T:
    sink = _active_sink()
    if sink is None:
        return fn()
    scope: dict[str, Any] = (
        {"callId": call_id}
        if publish is None or publish is sink.publish
        else {"callId": call_id, "publish": publish}
    )
    return with_context_scope_value(_USAGE_CALL, scope, fn)


def with_usage_in_effect[T](fn: Callable[[], T]) -> T:
    return fn() if _active_sink() is None else with_context_scope_value(_USAGE_IN_EFFECT, True, fn)


async def record_usage(usage: Mapping[str, Any], *, kind: str | None = None) -> None:
    sink = _active_sink()
    if sink is None:
        return
    in_effect = context_scope_value(_USAGE_IN_EFFECT) is True
    call_scope = None if in_effect else context_scope_value(_USAGE_CALL)
    call_id = None if call_scope is None else call_scope["callId"]
    publish = (call_scope or {}).get("publish") or sink.publish
    counted = usage_of(usage)
    publication: SessionPublication = record_usage_fact(
        call_id=call_id,
        kind=kind or "auxiliary",  # type: ignore[arg-type]
        usage=counted,
    )
    published = publish(publication)
    if not in_effect:
        await published
        return

    async def logged() -> None:
        try:
            await published
        except Exception as error:
            _log.error("recording usage failed", {"error": error})

    task = asyncio.ensure_future(logged()) if inspect.isawaitable(published) else None
    if task is not None:
        sink.pending.append(task)
