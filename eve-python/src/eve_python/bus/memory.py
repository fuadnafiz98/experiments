"""The in-process delta bus (docs/design/streaming-and-api.md, section 2).

Progress records are lossy by contract: a slow subscriber drops records,
and every delta's text arrives again in a `content.completed` fact. Each
record carries `after`, the number of lines committed when it was made, so
a reader emits it only after that many lines.

The Postgres `NOTIFY` and Redis backends (roadmap 2.3) implement the same
two methods.
"""

from __future__ import annotations

import asyncio
from typing import Any


class DeltaSubscription:
    def __init__(self, bus: MemoryBus, session_id: str) -> None:
        self._bus = bus
        self.session_id = session_id
        self.queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(4096)

    async def get(self, timeout: float | None = None) -> dict[str, Any] | None:
        try:
            return await asyncio.wait_for(self.queue.get(), timeout)
        except TimeoutError:
            return None

    def close(self) -> None:
        subs = self._bus._subs.get(self.session_id)
        if subs is not None:
            subs.discard(self)
            if not subs:
                del self._bus._subs[self.session_id]


class MemoryBus:
    def __init__(self) -> None:
        self._subs: dict[str, set[DeltaSubscription]] = {}

    def publish(self, session_id: str, record: dict[str, Any]) -> None:
        for sub in tuple(self._subs.get(session_id, ())):
            try:
                sub.queue.put_nowait(record)
            except asyncio.QueueFull:
                pass

    def subscribe(self, session_id: str) -> DeltaSubscription:
        sub = DeltaSubscription(self, session_id)
        self._subs.setdefault(session_id, set()).add(sub)
        return sub
