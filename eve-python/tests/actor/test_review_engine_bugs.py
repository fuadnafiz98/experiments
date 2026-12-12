"""Regression tests for the phase-1 review (docs/review/phase1-review.md)."""

import asyncio
import json

import ai

from eve_python.actor.actor import Actor
from eve_python.agent.spec import Agent
from eve_python.protocol.events.checker import *  # noqa
from eve_python.store.port import Delivery
from eve_python.testing import Call, ScriptedModel, Step
from tests.actor.test_turns import facts, msg, settle

ran: list[str] = []


@ai.tool
async def get_weather(city: str) -> dict:
    """Weather."""
    ran.append(city)
    return {"city": city}


@ai.tool(require_approval=True)
async def delete_file(path: str) -> str:
    """Delete."""
    ran.append("delete:" + path)
    return "deleted"


async def all_facts(store, sid):
    out = []
    for _, line in await store.read_lines(sid, 0, 10_000):
        out.extend(json.loads(line).get("facts", []))
    return out


async def test_each_tool_result_enters_history_once(store, make_actor):
    """Review finding (now fixed): the second tool message repeats the first step's tool result."""
    model = ScriptedModel(
        [
            Step(calls=[Call("get_weather", {"city": "Oslo"})]),
            Step(calls=[Call("get_weather", {"city": "Rome"})]),
            "Done.",
        ]
    )
    actor = await make_actor(Agent("a", "W.", model, tools=[get_weather]))
    await actor.accept("s1", msg("d1", "go"))
    await settle(store, "s1")
    last = model.requests[-1]
    tool_msgs = [m for m in last if m.role == "tool"]
    ids = [[p.tool_call_id for p in m.parts] for m in tool_msgs]
    print("tool result ids per tool message:", ids)
    assert len(ids[1]) == 1, f"second tool message carries {len(ids[1])} results: {ids}"


async def test_cancel_delivery_is_applied(store, make_actor):
    """Review finding (now fixed): a cancel must cancel the turn. As in eve, a cancel is a
    request on the session, not a delivery: the stream has no delivery facts for it."""
    model = ScriptedModel([Step(text=" ".join(["w"] * 200), delay=0.01)])
    actor = await make_actor(Agent("a", "T.", model))
    sub = actor.bus.subscribe("s1")
    await actor.accept("s1", msg("d1", "talk"))
    assert await sub.get(timeout=2) is not None
    await actor.accept("s1", Delivery("c1", "cancel", {}))
    await settle(store, "s1")
    await asyncio.sleep(0.3)
    fs = await all_facts(store, "s1")
    t = next(f for f in fs if f["type"] == "turn.settled")
    assert t["data"]["outcome"] == "cancelled", t
    assert not [f for f in fs if f["data"].get("deliveryId") == "c1"]


async def test_cancel_with_stale_turn_guard_is_ignored(store, make_actor):
    """Review finding (now fixed): a cancel guarded for another turn still cancels the running turn."""
    model = ScriptedModel([Step(text=" ".join(["w"] * 200), delay=0.01)])
    actor = await make_actor(Agent("a", "T.", model))
    sub = actor.bus.subscribe("s1")
    await actor.accept("s1", msg("d1", "talk"))
    assert await sub.get(timeout=2) is not None
    await actor.accept("s1", Delivery("c1", "cancel", {"turnId": "turn_99"}))
    await settle(store, "s1")
    fs = await all_facts(store, "s1")
    t = next(f for f in fs if f["type"] == "turn.settled")
    assert t["data"]["outcome"] == "completed", t["data"]


async def test_cancel_does_not_leak_into_next_turn(store, make_actor):
    """Review finding (now fixed): after a cancel mid-model with a queued message, the next turn is
    cancelled by any later input, because d.cancel is still set."""
    model = ScriptedModel(
        [
            Step(text=" ".join(["a"] * 300), delay=0.01),
            Step(text=" ".join(["b"] * 60), delay=0.01),
            "third",
        ]
    )
    actor = await make_actor(Agent("a", "T.", model))
    sub = actor.bus.subscribe("s1")
    await actor.accept("s1", msg("d1", "one"))
    assert await sub.get(timeout=2) is not None
    await actor.accept("s1", msg("d2", "two", policy="queue"))
    await asyncio.sleep(0.05)
    await actor.accept("s1", Delivery("c1", "cancel", {}))  # cancels turn_0 only
    await settle(store, "s1", n=1)
    await asyncio.sleep(0.15)  # turn_1 is streaming its reply now
    await actor.accept("s1", msg("d3", "three", policy="queue"))  # NOT a cancel
    await settle(store, "s1", n=2)
    fs = await all_facts(store, "s1")
    outcomes = [
        (f["data"]["turnId"], f["data"]["outcome"]) for f in fs if f["type"] == "turn.settled"
    ]
    print(outcomes)
    assert outcomes[1][1] == "completed", outcomes


async def test_text_answer_without_option_declines(store, make_actor):
    """Review finding (now fixed): an answer with no optionId (free text 'no') approves the tool call."""
    ran.clear()
    model = ScriptedModel([Step(calls=[Call("delete_file", {"path": "/x"})]), "Done."])
    actor = await make_actor(Agent("a", "F.", model, tools=[delete_file]))
    await actor.accept("s1", msg("d1", "delete /x"))
    await settle(store, "s1", want="turn.paused")
    await actor.accept(
        "s1",
        Delivery(
            "a1",
            "answers",
            {"answers": [{"interactionId": await opened(store, "s1"), "text": "no, do not"}]},
        ),
    )
    await settle(store, "s1", want="response.settled")
    await asyncio.sleep(0.3)
    # As in eve, a free-text answer does not settle an approval: the call stays held.
    assert ran == [], f"tool ran after a text answer 'no': {ran}"
    assert "turn.settled" not in await facts(store, "s1")


async def test_model_factory_error_fails_the_turn(store, make_actor):
    """Review finding (now fixed): an exception outside the model stream is retried without bound and without a line."""
    n = 0

    def factory():
        nonlocal n
        n += 1
        raise RuntimeError("bad model config")

    actor = await make_actor(Agent("a", "T.", factory))
    actor.retry_s = 0.1
    await actor.accept("s1", msg("d1", "one"))
    await asyncio.sleep(1.5)
    fs = await facts(store, "s1")
    print("attempts:", n, "facts:", fs)
    assert "turn.settled" in fs, f"{n} attempts, no turn.settled; facts={fs}"


async def test_model_stream_stops_with_its_drive(store):
    """Review finding (now fixed): cancelling the drive task (lease lost, shutdown) leaves the model
    stream task running to its end."""
    yielded = 0
    model = ScriptedModel([Step(text=" ".join(["w"] * 100), delay=0.01)])
    orig = model.provider.stream

    async def stream(m, messages, **kw):
        nonlocal yielded
        async for e in orig(m, messages, **kw):
            yielded += 1
            yield e

    model.provider.stream = stream
    actor = Actor(store, Agent("a", "T.", model), sweep_s=0.05)
    await actor.start()
    sub = actor.bus.subscribe("s1")
    await actor.accept("s1", msg("d1", "talk"))
    assert await sub.get(timeout=2) is not None
    await actor.stop()  # cancels the drive task
    at_stop = yielded
    await asyncio.sleep(0.5)
    print(f"model events at stop: {at_stop}; 0.5 s later: {yielded}")
    assert yielded == at_stop


async def opened(store, sid):
    """The id of the interaction the session opened last."""
    lines = await store.read_lines(sid, 0, 10_000)
    return [
        x["data"]["interactionId"]
        for _, l in lines
        for x in json.loads(l).get("facts", [])
        if x["type"] == "interaction.opened"
    ][-1]
