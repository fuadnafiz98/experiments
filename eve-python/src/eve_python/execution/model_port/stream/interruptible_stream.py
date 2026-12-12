"""Ending a stream iteration as soon as a failure signal fires.

Port of ``execution/model-port/stream/interruptible-stream.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterable, AsyncIterator
from typing import Any

from eve_python.shared.abort import AbortError, AbortSignal


async def interrupt_stream_on_failure[T](
    stream: AsyncIterable[T], failure_signal: AbortSignal
) -> AsyncIterator[T]:
    iterator = aiter(stream)
    completed = False
    try:
        while True:
            try:
                value = await _next_or_failure(iterator, failure_signal)
            except StopAsyncIteration:
                completed = True
                return
            yield value
    finally:
        if not completed:
            closing = getattr(iterator, "aclose", None)
            if closing is not None:
                task = asyncio.ensure_future(_quiet(closing()))
                _pending.add(task)
                task.add_done_callback(_pending.discard)


_pending: set[asyncio.Future[Any]] = set()


async def _quiet(awaitable: Any) -> None:
    with contextlib.suppress(BaseException):
        await awaitable


def _reason(signal: AbortSignal) -> BaseException:
    reason = signal.reason
    return reason if isinstance(reason, BaseException) else AbortError(reason)


async def _next_or_failure[T](iterator: AsyncIterator[T], failure_signal: AbortSignal) -> T:
    if failure_signal.aborted:
        raise _reason(failure_signal)
    next_task: asyncio.Future[T] = asyncio.ensure_future(anext(iterator))
    failed: asyncio.Future[None] = asyncio.get_running_loop().create_future()

    def on_failure() -> None:
        if not failed.done():
            failed.set_result(None)

    remove = failure_signal.add_listener(on_failure)
    try:
        await asyncio.wait({next_task, failed}, return_when=asyncio.FIRST_COMPLETED)  # type: ignore[type-var]
    except BaseException:
        next_task.cancel()
        raise
    finally:
        remove()
    if next_task.done():
        return next_task.result()
    # Leave the pending ``next`` to settle on its own, as eve's promise race does.
    next_task.add_done_callback(_consume)
    raise _reason(failure_signal)


def _consume(task: asyncio.Future[Any]) -> None:
    if not task.cancelled():
        task.exception()
