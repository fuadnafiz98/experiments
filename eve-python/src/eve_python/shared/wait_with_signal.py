"""Waiting on an awaitable or a delay, cut short by an abort signal.

Port of ``shared/wait-with-signal.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable
from typing import Any

from eve_python.shared.abort import AbortSignal


async def wait_with_signal[T](awaitable: Awaitable[T], signal: AbortSignal | None = None) -> T:
    if signal is None:
        return await awaitable
    if signal.aborted:
        _close(awaitable)
        signal.throw_if_aborted()
    work: asyncio.Future[T] = asyncio.ensure_future(awaitable)
    aborted = asyncio.ensure_future(signal.wait())
    try:
        await asyncio.wait({work, aborted}, return_when=asyncio.FIRST_COMPLETED)  # type: ignore[type-var]
    except BaseException:
        work.cancel()
        aborted.cancel()
        raise
    aborted.cancel()
    if work.done():
        return work.result()
    work.cancel()
    signal.throw_if_aborted()
    raise AssertionError("unreachable")


async def sleep(ms: float, signal: AbortSignal | None = None) -> None:
    await wait_with_signal(asyncio.sleep(ms / 1000), signal)


def _close(awaitable: Any) -> None:
    close = getattr(awaitable, "close", None)
    if callable(close):
        close()
