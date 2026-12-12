"""Regression tests for the phase-1 review (docs/review/phase1-review.md)."""

import asyncio
import json

from eve_python.actor.actor import Actor
from eve_python.agent.spec import Agent
from eve_python.store.port import Delivery
from eve_python.testing import ScriptedModel, Step
from tests.actor.test_stream_contract import check_stream
from tests.actor.test_turns import msg, settle


async def crash(actor, store):
    """Stop the actor as kill -9 would: no release, liveness gone."""
    real = store.release

    async def no_release(*a, **k):
        return None

    store.release = no_release
    try:
        for t in actor._bg:
            t.cancel()
        for d in list(actor.driving.values()):
            d.task.cancel()
        await asyncio.gather(
            *(d.task for d in actor.driving.values()), *actor._bg, return_exceptions=True
        )
        await store.unregister_worker(actor.worker_id)
    finally:
        store.release = real


async def dump(store, sid="s1"):
    out = []
    for seq, line in await store.read_lines(sid, 0, 10_000):
        j = json.loads(line)
        if "progress" in j:
            out.append(
                (
                    seq,
                    "progress",
                    j["progress"]["data"].get("partId"),
                    j["progress"]["data"]["delta"][:20],
                )
            )
        else:
            out.append(
                (
                    seq,
                    [
                        (
                            f["type"],
                            f["data"].get("outcome"),
                            f["data"].get("runId") or f["data"].get("partId"),
                        )
                        for f in j["facts"]
                    ],
                )
            )
    return out


async def _start_and_crash(store):
    model = ScriptedModel([Step(text=" ".join(["w"] * 300), delay=0.01)])
    a = Actor(store, Agent("a", "T.", model), sweep_s=0.05)
    await a.start()
    sub = a.bus.subscribe("s1")
    await a.accept("s1", msg("d1", "talk"))
    assert await sub.get(timeout=2) is not None
    await asyncio.sleep(0.2)  # several progress flushes are stored
    await crash(a, store)


async def test_crash_mid_stream_then_recover(store):
    await _start_and_crash(store)
    before = await dump(store)
    assert any(x[1] == "progress" for x in before), before
    b = Actor(store, Agent("a", "T.", ScriptedModel(["Recovered."])), sweep_s=0.05)
    await b.start()
    try:
        await settle(store, "s1", timeout=8)
        for row in await dump(store):
            print(row)
        problems = await check_stream(store)
        print("checker:", problems)
        assert problems == []
    finally:
        await b.stop()


async def test_crash_mid_stream_then_cancel(store):
    """Review finding (now fixed): a cancel that arrives before recovery settles the turn and leaves the run open."""
    await _start_and_crash(store)
    b = Actor(store, Agent("a", "T.", ScriptedModel(["Recovered."])), sweep_s=0.05)
    await b.start()
    try:
        await b.accept("s1", Delivery("c1", "cancel", {}), create=False)
        await settle(store, "s1", timeout=8)
        for row in await dump(store):
            if row[1] != "progress":
                print(row)
        problems = await check_stream(store)
        print("checker:", problems)
        assert problems == []
    finally:
        await b.stop()
