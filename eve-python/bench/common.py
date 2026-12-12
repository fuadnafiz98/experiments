"""Shared pieces of the engine benchmarks.

Every engine runs the same eve-shaped turn: `steps` times a model call
followed by a tool call. The model is scripted: it emits `tokens` tokens,
`delay` seconds apart, and publishes each one on a Redis channel the way a
live delta bus would. Model and tool calls also log timestamps and run
counts to Redis, so every engine is measured by the same side channel and
re-executions after a crash can be counted.
"""

import asyncio
import json
import os
import statistics
import time
from dataclasses import asdict, dataclass

import redis.asyncio as aredis

REDIS_URL = os.environ.get("BENCH_REDIS", "redis://localhost:6379/0")
_redis: aredis.Redis | None = None


def r() -> aredis.Redis:
    global _redis
    if _redis is None:
        _redis = aredis.Redis.from_url(REDIS_URL, max_connections=5000)
    return _redis


@dataclass
class TurnArgs:
    sid: str
    steps: int = 1
    tokens: int = 1
    delay: float = 0.0
    approval: bool = False
    steerable: bool = False
    heartbeat: float = 2.0
    native_stream: bool = False

    def dict(self) -> dict:
        return asdict(self)


async def mark(sid: str, event: str) -> None:
    await r().rpush(f"log:{sid}", f"{event}|{time.time()}")


async def bump(sid: str, what: str) -> int:
    return int(await r().incr(f"n:{sid}:{what}"))


async def fake_model(sid: str, step: int, tokens: int, delay: float, heartbeat=None) -> dict:
    """A scripted streaming model call. `heartbeat` is called after each token."""
    await bump(sid, f"model{step}")
    await mark(sid, f"model_start:{step}")
    out: list[str] = []
    try:
        for k in range(tokens):
            out.append(f"t{k} ")
            await r().publish(f"delta:{sid}", json.dumps({"k": k, "t": time.time()}))
            if heartbeat is not None:
                heartbeat(k)
            if delay:
                await asyncio.sleep(delay)
    except asyncio.CancelledError:
        await mark(sid, f"model_cancelled:{step}")
        return {"text": "".join(out), "cancelled": True}
    await mark(sid, f"model_end:{step}")
    return {"text": "".join(out), "cancelled": False}


async def fake_tool(sid: str, step: int) -> str:
    await bump(sid, f"tool{step}")
    await mark(sid, f"tool:{step}")
    return f"ok{step}"


async def events(sid: str) -> list[tuple[str, float]]:
    rows = await r().lrange(f"log:{sid}", 0, -1)
    out = []
    for row in rows:
        ev, t = row.decode().rsplit("|", 1)
        out.append((ev, float(t)))
    return out


async def wait_event(sid: str, event: str, timeout: float = 60.0, after: float = 0.0) -> float:
    """Wait until `event` is logged for `sid` (after time `after`); return its time."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        for ev, t in await events(sid):
            if ev == event and t >= after:
                return t
        await asyncio.sleep(0.005)
    raise TimeoutError(f"{sid}: no {event} within {timeout}s")


async def counts(sid: str) -> dict[str, int]:
    keys = await r().keys(f"n:{sid}:*")
    out = {}
    for k in keys:
        out[k.decode().split(":", 2)[2]] = int(await r().get(k))
    return dict(sorted(out.items()))


def pct(values: list[float], p: float) -> float:
    if not values:
        return float("nan")
    v = sorted(values)
    i = min(len(v) - 1, max(0, round(p / 100 * (len(v) - 1))))
    return v[i]


def summary_ms(values: list[float]) -> dict:
    ms = [v * 1000 for v in values]
    return {
        "n": len(ms),
        "p50_ms": round(pct(ms, 50), 1),
        "p95_ms": round(pct(ms, 95), 1),
        "mean_ms": round(statistics.fmean(ms), 1) if ms else None,
        "max_ms": round(max(ms), 1) if ms else None,
    }
