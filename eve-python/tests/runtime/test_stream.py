"""The stream reader: cursor over lines plus the live bus."""

import asyncio
import json

from eve_python.actor.actor import Actor
from eve_python.agent.spec import Agent
from eve_python.runtime.stream import read_stream
from eve_python.store.port import Delivery
from eve_python.testing import ScriptedModel, Step


async def collect(store, bus, sid, **kw):
    out = []
    async for rec in read_stream(store, bus, sid, until_idle=True, **kw):
        out.append(json.loads(rec))
    return out


async def test_live_stream_has_deltas_then_the_completed_text(store):
    text = " ".join(f"w{i}" for i in range(30))
    actor = Actor(
        store, Agent("a", "T.", ScriptedModel([Step(text=text, delay=0.005)])), sweep_s=0.05
    )
    await actor.start()
    try:
        await actor.accept("s1", Delivery("d1", "message", {"message": "hi"}))
        recs = await asyncio.wait_for(collect(store, actor.bus, "s1"), 10)
    finally:
        await actor.stop()
    deltas = [r["progress"]["data"]["delta"] for r in recs if "progress" in r]
    facts = [f for r in recs if "facts" in r for f in r["facts"]]
    done = next(f for f in facts if f["type"] == "content.completed")
    assert deltas and "".join(deltas) == done["data"]["value"] == text
    # deltas come before the line that completes their part
    first_delta = next(i for i, r in enumerate(recs) if "progress" in r)
    completing = next(
        i
        for i, r in enumerate(recs)
        if "facts" in r and any(f["type"] == "content.completed" for f in r["facts"])
    )
    assert first_delta < completing


async def test_resume_at_every_line_gives_the_same_tail(store):
    actor = Actor(store, Agent("a", "T.", ScriptedModel(["One.", "Two."])), sweep_s=0.05)
    await actor.start()
    try:
        await actor.accept("s1", Delivery("d1", "message", {"message": "hi"}))
        await asyncio.sleep(0.3)
        await actor.accept("s1", Delivery("d2", "message", {"message": "again"}))
        await asyncio.sleep(0.3)
    finally:
        await actor.stop()
    # Every record, progress included, is a stored line with a position:
    # eve's client counts each one, so a resume at position i must give
    # exactly the records from i on.
    full = await collect(store, actor.bus, "s1")
    # a text turn is two commits: the run's start at first output, then its result
    assert len([r for r in full if "facts" in r]) == 4
    assert any("progress" in r for r in full)
    for i in range(len(full)):
        assert await collect(store, actor.bus, "s1", start=i) == full[i:]
    assert await collect(store, actor.bus, "s1", start=-1) == full[-1:]
