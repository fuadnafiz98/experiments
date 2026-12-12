"""Reading a session stream: a cursor over the durable log plus the live bus.

Port of `streamStoredLines` (`hosts/runtime/fenced-strategy.ts:116-195`);
docs/design/streaming-and-api.md, section 4.

- `start` is the next line to read; negative counts back from the tail.
  Lines never move, so a resume has no duplicates and no gaps.
- A progress record carries `after`, the number of lines committed when it
  was made. It is emitted only when exactly that many lines have been
  emitted; one that is already behind the cursor is dropped (its text
  arrives in a `content.completed` fact).
- A heartbeat after `heartbeat_s` of silence; `stream.ended` once the
  session's stream is closed and every line is out.

Yields encoded NDJSON records (without the trailing newline).
"""

from __future__ import annotations

import asyncio
import contextlib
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
    bus: MemoryBus,
    session_id: str,
    *,
    start: int = 0,
    follow: bool = True,
    heartbeat_s: float = 10.0,
    read_lease_s: float = 60.0,
    poll_s: float = 1.0,
    until_idle: bool = False,
) -> AsyncIterator[str]:
    """`until_idle`: stop after the last line once the session has no driver and
    nothing runnable (a client that only wants the current turn)."""
    lines_sub = store.hub.subscribe("lines")
    deltas = bus.subscribe(session_id)
    try:
        info = await store.info(session_id)
        if info is None:
            return
        pos = start if start >= 0 else max(0, info.next_line + start)
        loop = asyncio.get_running_loop()
        last_out = loop.time()
        lease_end = loop.time() + read_lease_s
        pending: list[dict[str, Any]] = []
        while True:
            rows = await store.read_lines(session_id, pos, 500)
            for seq, line in rows:
                pos = seq + 1
                yield line
                last_out = loop.time()
                keep = []
                for rec in pending:
                    if rec["after"] == pos:
                        yield json.dumps({"progress": rec["progress"]}, separators=(",", ":"))
                    elif rec["after"] > pos:
                        keep.append(rec)
                pending = keep
            if len(rows) == 500:
                continue
            if not follow:
                return
            info = await store.info(session_id)
            if info is None:
                return
            if info.lines_closed and pos >= info.next_line:
                yield STREAM_ENDED
                return
            if until_idle and pos >= info.next_line and info.owner_id is None and not info.runnable:
                return
            now = loop.time()
            if now >= lease_end:
                yield LEASE_ENDED
                return
            # Wait for a new line, a delta, or a timeout.
            wait = min(poll_s, max(0.0, heartbeat_s - (now - last_out)), lease_end - now)
            got_line = asyncio.create_task(_next_for(lines_sub, session_id))
            got_delta = asyncio.create_task(deltas.get())
            done, _ = await asyncio.wait({got_line, got_delta}, timeout=wait,
                                         return_when=asyncio.FIRST_COMPLETED)
            for t in (got_line, got_delta):
                if t not in done:
                    t.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await t
            if got_delta in done:
                rec = got_delta.result()
                if rec is not None:
                    batch = [rec]
                    while not deltas.queue.empty():
                        batch.append(deltas.queue.get_nowait())
                    for r in batch:
                        if r["after"] == pos:
                            yield json.dumps({"progress": r["progress"]}, separators=(",", ":"))
                            last_out = loop.time()
                        elif r["after"] > pos:
                            pending.append(r)
            if not done and loop.time() - last_out >= heartbeat_s:
                yield HEARTBEAT
                last_out = loop.time()
    finally:
        lines_sub.close()
        deltas.close()


async def _next_for(sub: Any, session_id: str) -> None:
    while True:
        sid = await sub.get()
        if sid == session_id:
            return
