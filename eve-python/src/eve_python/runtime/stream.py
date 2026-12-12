"""Reading a session stream: a cursor over the durable log plus the live bus.

Port of `streamStoredLines` (`hosts/runtime/fenced-strategy.ts:116-195`);
docs/design/streaming-and-api.md, section 4.

- `start` is the next line to read; negative counts back from the tail.
  Lines never move, so a resume has no duplicates and no gaps.
- Progress records (token deltas) are stored lines too, written by the
  owner within `Actor.progress_flush_s` of being produced. eve's client
  counts every record as a position, so a record that is not a stored line
  would shift its cursor (docs/design/http-contract.md, section 6).
- A heartbeat after `heartbeat_s` of silence; `stream.ended` once the
  session's stream is closed and every line is out.

Yields encoded NDJSON records (without the trailing newline).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from eve_python.bus.memory import MemoryBus
from eve_python.store.port import Store

HEARTBEAT = json.dumps({"$eve": "heartbeat"})
STREAM_ENDED = json.dumps({"$eve": "stream.ended"})
LEASE_ENDED = json.dumps({"$eve": "stream.lease-ended"})


async def read_stream(
    store: Store,
    bus: MemoryBus | None,
    session_id: str,
    *,
    start: int = 0,
    follow: bool = True,
    heartbeat_s: float = 10.0,
    read_lease_s: float = 60.0,
    poll_s: float = 1.0,
    until_idle: bool = False,
    limit: int | None = None,
) -> AsyncIterator[str]:
    """`until_idle`: stop after the last line once the session has no driver and
    nothing runnable (a client that only wants the current turn)."""
    lines_sub = store.hub.subscribe("lines")
    try:
        info = await store.info(session_id)
        if info is None:
            return
        pos = start if start >= 0 else max(0, info.next_line + start)
        first = pos
        loop = asyncio.get_running_loop()
        last_out = loop.time()
        lease_end = loop.time() + read_lease_s
        while True:
            rows = await store.read_lines(session_id, pos, 500)
            for seq, line in rows:
                if limit is not None and seq >= first + limit:
                    return
                pos = seq + 1
                yield line
                last_out = loop.time()
            if len(rows) == 500:
                continue
            if not follow or (limit is not None and pos >= first + limit):
                return
            info = await store.info(session_id)
            if info is None:
                return
            if info.lines_closed and pos >= info.next_line:
                yield STREAM_ENDED
                return
            if until_idle and pos >= info.next_line and info.owner_id is None and not info.runnable:
                return
            if pos < info.next_line:
                continue
            now = loop.time()
            if now >= lease_end:
                yield LEASE_ENDED
                return
            wait = min(poll_s, max(0.0, heartbeat_s - (now - last_out)), lease_end - now)
            try:
                await asyncio.wait_for(_next_for(lines_sub, session_id), timeout=wait)
            except TimeoutError:
                if loop.time() - last_out >= heartbeat_s:
                    yield HEARTBEAT
                    last_out = loop.time()
    finally:
        lines_sub.close()


async def _next_for(sub: Any, session_id: str) -> None:
    while True:
        sid = await sub.get()
        if sid == session_id:
            return
