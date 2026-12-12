"""Benchmarks b1, b2, b4, b5 and b6 on the real eve-python runtime (roadmap 1.20).

Same questions as `run.py` asked of the engines, now asked of eve-python
itself, with the scripted model (no model latency):

  b1  engine time per step (a 10-step tool turn), and accept → first model call
  b2  approval answer → tool body starts
  b4  cancel → model call stops, partial kept
  b5  steps per second across 200 concurrent sessions
  b6  1000 sessions parked on approval: worker memory, then answer them all

usage: uv run python bench/runtime_bench.py [sqlite|postgres] [b1 b2 b4 b5 b6]
"""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import sys
import tempfile
import time
import uuid

import ai
import psutil

from eve_python.actor.actor import Actor
from eve_python.agent.spec import Agent
from eve_python.store.port import Delivery
from eve_python.store.postgres import PostgresStore
from eve_python.store.sqlite import SQLiteStore
from eve_python.testing import Call, ScriptedModel, Step

PG = os.environ.get("EVE_BENCH_PG", "postgresql://postgres:pg@localhost:5432/postgres")
marks: dict[str, list[float]] = {}


def mark(k: str) -> None:
    marks.setdefault(k, []).append(time.perf_counter())


@ai.tool
async def step_tool(i: int) -> str:
    """A tool."""
    mark(f"tool:{i}")
    return "ok"


@ai.tool(require_approval=True)
async def gated(i: int) -> str:
    """A tool that needs approval."""
    mark("gated")
    return "ok"


class Marked(ScriptedModel):
    def __init__(self, steps, tag: str) -> None:
        super().__init__(steps)
        orig = self.provider.stream
        tag_ = tag

        async def stream(*a, **k):
            mark(f"model:{tag_}")
            async for e in orig(*a, **k):
                yield e

        self.provider.stream = stream


class GateThenDone(ScriptedModel):
    """Stateless across sessions: ask for the gated tool, then answer once it ran."""

    def __init__(self) -> None:
        super().__init__([])
        orig = self.provider.stream

        async def stream(model, messages, **k):
            step = "Done." if messages[-1].role == "tool" else Step(calls=[Call("gated", {"i": 1})])
            self.provider.steps = [step]
            self.provider.played = 0
            async for e in orig(model, messages, **k):
                yield e

        self.provider.stream = stream


def pct(xs: list[float]) -> dict[str, float]:
    xs = sorted(xs)
    return {"n": len(xs), "p50_ms": round(statistics.median(xs) * 1000, 2),
            "p95_ms": round(xs[int(len(xs) * 0.95) - 1] * 1000, 2) if len(xs) > 1 else None}


async def open_store(kind: str):
    if kind == "sqlite":
        d = tempfile.mkdtemp()
        s = SQLiteStore(os.path.join(d, "bench.db"), lease_s=5.0)
        await s.open()
        await s.migrate()
    else:
        s = PostgresStore(PG, schema=f"bench_{uuid.uuid4().hex[:8]}", lease_s=5.0, pool_size=20)
        await s.migrate()
        await s.open()
    return s


async def close_store(s) -> None:
    await s.close()
    if isinstance(s, PostgresStore):
        await s.drop_schema()


async def wait_fact(store, sid: str, want: str, n: int = 1, timeout: float = 60) -> None:
    t = time.monotonic()
    while time.monotonic() - t < timeout:
        got = sum(f["type"] == want for _, line in await store.read_lines(sid, 0, 100_000)
                  for f in json.loads(line)["facts"])
        if got >= n:
            return
        await asyncio.sleep(0.002)
    raise TimeoutError(f"{sid}: {want}")


def turn_agent(steps: int, name="a") -> Agent:
    script = [Step(calls=[Call("step_tool", {"i": i})]) for i in range(steps)] + ["Done."]
    return Agent(name, "Bench.", Marked(script, name), tools=[step_tool, gated], max_steps=100)


async def b1(kind: str) -> dict:
    per_step, first = [], []
    for _ in range(20):
        store = await open_store(kind)
        marks.clear()
        actor = Actor(store, turn_agent(10), sweep_s=0.25)
        await actor.start()
        t0 = time.perf_counter()
        await actor.accept("s", Delivery("d", "message", {"message": "go"}))
        await wait_fact(store, "s", "turn.settled")
        await actor.stop()
        await close_store(store)
        m = marks["model:a"]
        first.append(m[0] - t0)
        # 10 model+tool steps then a final model call: time from first model call to last
        per_step.append((m[-1] - m[0]) / 10)
    return {"per_step_engine": pct(per_step), "accept_to_first_model_call": pct(first)}


async def b2(kind: str) -> dict:
    store = await open_store(kind)
    lat = []
    actor = Actor(store, Agent("a", "B.", GateThenDone(), tools=[gated]), sweep_s=0.25)
    await actor.start()
    for i in range(20):
        sid = f"s{i}"
        marks.pop("gated", None)
        await actor.accept(sid, Delivery("d", "message", {"message": "go"}))
        await wait_fact(store, sid, "turn.paused")
        while sid in actor.driving:
            await asyncio.sleep(0.001)
        t0 = time.perf_counter()
        await actor.accept(sid, Delivery("a", "answers", {"answers": [
            {"interactionId": "interaction_0", "optionId": "approve"}]}))
        while "gated" not in marks:
            await asyncio.sleep(0.0005)
        lat.append(marks["gated"][0] - t0)
        await wait_fact(store, sid, "turn.settled")
    await actor.stop()
    await close_store(store)
    return {"approval_to_tool_start": pct(lat)}


async def b4(kind: str) -> dict:
    store = await open_store(kind)
    out = []
    for i in range(5):
        model = ScriptedModel([Step(text=" ".join(["tok"] * 500), delay=0.01)])
        actor = Actor(store, Agent(f"a{i}", "B.", model), sweep_s=0.25)
        await actor.start()
        sid = f"s{i}"
        sub = actor.bus.subscribe(sid)
        await actor.accept(sid, Delivery("d", "message", {"message": "go"}))
        await asyncio.sleep(1.0)
        n_before = sub.queue.qsize()
        t0 = time.perf_counter()
        await actor.accept(sid, Delivery("c", "cancel", {}))
        await wait_fact(store, sid, "turn.settled")
        stop = time.perf_counter() - t0
        facts = [f for _, line in await store.read_lines(sid, 0, 1000)
                 for f in json.loads(line)["facts"]]
        part = next(f for f in facts if f["type"] == "content.completed")
        out.append({"cancel_to_turn_settled_ms": round(stop * 1000, 1),
                    "partial_tokens_kept": len(part["data"]["value"].split()),
                    "deltas_seen_before_cancel": n_before})
        sub.close()
        await actor.stop()
    await close_store(store)
    return {"trials": out}


async def b5(kind: str) -> dict:
    store = await open_store(kind)
    marks.clear()
    actor = Actor(store, turn_agent(5), sweep_s=0.25, capacity=1000)
    await actor.start()
    t0 = time.perf_counter()
    await asyncio.gather(*(actor.accept(f"s{i}", Delivery("d", "message", {"message": "go"}))
                           for i in range(200)))
    await asyncio.gather(*(wait_fact(store, f"s{i}", "turn.settled", timeout=120)
                           for i in range(200)))
    dt = time.perf_counter() - t0
    await actor.stop()
    await close_store(store)
    steps = 200 * 5
    return {"sessions": 200, "steps_per_s": round(steps / dt, 1), "wall_s": round(dt, 2)}


async def b6(kind: str) -> dict:
    store = await open_store(kind)
    proc = psutil.Process()
    rss0 = proc.memory_info().rss
    actor = Actor(store, Agent("a", "B.", GateThenDone(), tools=[gated]), sweep_s=0.25,
                  capacity=2000)
    await actor.start()
    t0 = time.perf_counter()
    await asyncio.gather(*(actor.accept(f"s{i}", Delivery("d", "message", {"message": "go"}))
                           for i in range(1000)))
    await asyncio.gather(*(wait_fact(store, f"s{i}", "turn.paused", timeout=120)
                           for i in range(1000)))
    while actor.driving:
        await asyncio.sleep(0.01)
    park = time.perf_counter() - t0
    rss = proc.memory_info().rss
    t1 = time.perf_counter()
    await asyncio.gather(*(actor.accept(f"s{i}", Delivery("a", "answers", {"answers": [
        {"interactionId": "interaction_0", "optionId": "approve"}]})) for i in range(1000)))
    await asyncio.gather(*(wait_fact(store, f"s{i}", "turn.settled", timeout=120)
                           for i in range(1000)))
    resume = time.perf_counter() - t1
    await actor.stop()
    await close_store(store)
    return {"sessions": 1000, "park_all_s": round(park, 2), "tasks_while_parked": 0,
            "rss_growth_mb": round((rss - rss0) / 2**20, 1), "resume_all_s": round(resume, 2)}


async def main() -> None:
    kind = sys.argv[1] if len(sys.argv) > 1 else "sqlite"
    which = sys.argv[2:] or ["b1", "b2", "b4", "b5", "b6"]
    results = {}
    for b in which:
        results[b] = await globals()[b](kind)
        print(b, json.dumps(results[b]), flush=True)
    out = os.path.join(os.path.dirname(__file__), "results", f"eve-python-{kind}.json")
    old = json.load(open(out)) if os.path.exists(out) else {}
    old.update(results)
    json.dump(old, open(out, "w"), indent=2)


if __name__ == "__main__":
    asyncio.run(main())
