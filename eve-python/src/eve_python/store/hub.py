"""An in-process fan-out of notifications (session ids) to async subscribers.

Postgres feeds it from `LISTEN`; SQLite feeds it directly from its own
writes. A notification only means "look at the row", so a subscriber that
overflows and drops one loses time, never correctness.

A subscription is registered when `subscribe()` returns, not when it is
first iterated, so a reader can subscribe, then read the table, and miss
nothing in between.
"""

from __future__ import annotations

import asyncio


class Subscription:
    def __init__(self, hub: Hub, channel: str, maxsize: int) -> None:
        self._hub = hub
        self._channel = channel
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize)

    def __aiter__(self) -> Subscription:
        return self

    async def __anext__(self) -> str:
        return await self.queue.get()

    async def get(self, timeout: float | None = None) -> str | None:
        try:
            return await asyncio.wait_for(self.queue.get(), timeout)
        except TimeoutError:
            return None

    def close(self) -> None:
        self._hub._subs.get(self._channel, set()).discard(self)

    def __enter__(self) -> Subscription:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class Hub:
    def __init__(self, maxsize: int = 10_000) -> None:
        self._subs: dict[str, set[Subscription]] = {}
        self._maxsize = maxsize

    def publish(self, channel: str, value: str) -> None:
        for sub in tuple(self._subs.get(channel, ())):
            try:
                sub.queue.put_nowait(value)
            except asyncio.QueueFull:
                pass

    def subscribe(self, channel: str) -> Subscription:
        sub = Subscription(self, channel, self._maxsize)
        self._subs.setdefault(channel, set()).add(sub)
        return sub
