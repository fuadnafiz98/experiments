"""End-to-end turns through the actor on both stores, with a scripted model."""

import asyncio
import json

import ai

from eve_python.agent.spec import Agent
from eve_python.store.port import Delivery
from eve_python.testing import Call, ScriptedModel, Step

calls: list[str] = []


@ai.tool
async def get_weather(city: str) -> dict:
    """Weather for a city."""
    calls.append(city)
    return {"city": city, "temp_c": 21}


@ai.tool(require_approval=True)
async def delete_file(path: str) -> str:
    """Delete a file."""
    calls.append("delete:" + path)
    return "deleted"


def msg(i: str, text: str, policy: str = "steer") -> Delivery:
    return Delivery(i, "message", {"message": text}, turn_policy=policy)


async def facts(store, sid):
    out = []
    for _, line in await store.read_lines(sid, 0, 10_000):
        out.extend(f["type"] for f in json.loads(line).get("facts", []))
    return out


async def settle(store, sid, want="turn.settled", n=1, timeout=5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        f = await facts(store, sid)
        if f.count(want) >= n:
            return f
        await asyncio.sleep(0.02)
    raise AssertionError(f"timed out waiting for {want} x{n}: {await facts(store, sid)}")


async def test_text_turn(store, make_actor):
    model = ScriptedModel(["Hello there."])
    actor = await make_actor(Agent("a", "Be brief.", model))
    await actor.accept("s1", msg("d1", "hi"))
    f = await settle(store, "s1")
    assert f[:3] == ["session.started", "delivery.admitted", "turn.started"]
    assert "content.completed" in f and f[-2:] == ["turn.settled", "delivery.settled"]
    cp_lines = await store.read_lines("s1", 0, 100)
    every = [x for _, line in cp_lines for x in json.loads(line).get("facts", [])]
    reply = [x for x in every if x["type"] == "content.completed"][0]
    assert reply["data"]["value"] == "Hello there." and reply["data"]["phase"] == "reply"


async def test_tool_turn_and_second_turn_keeps_history(store, make_actor):
    calls.clear()
    model = ScriptedModel(
        [Step(calls=[Call("get_weather", {"city": "Oslo"})]), "It is 21C.", "Bye."]
    )
    actor = await make_actor(Agent("a", "Weather.", model, tools=[get_weather]))
    await actor.accept("s1", msg("d1", "weather in Oslo?"))
    f = await settle(store, "s1")
    assert calls == ["Oslo"]
    for t in ["call.requested", "call.started", "call.settled"]:
        assert t in f
    await actor.accept("s1", msg("d2", "thanks"))
    await settle(store, "s1", n=2)
    roles = [m.role for m in model.requests[-1]]
    assert roles == ["system", "user", "assistant", "tool", "assistant", "user"]


async def test_approval_parks_and_resumes(store, make_actor):
    calls.clear()
    model = ScriptedModel([Step(calls=[Call("delete_file", {"path": "/x"})]), "Done."])
    actor = await make_actor(Agent("a", "Files.", model, tools=[delete_file]))
    await actor.accept("s1", msg("d1", "delete /x"))
    f = await settle(store, "s1", want="turn.paused")
    assert calls == []
    for _ in range(50):
        if "s1" not in actor.driving:
            break
        await asyncio.sleep(0.02)
    assert "s1" not in actor.driving  # a parked session holds no task
    lines = await store.read_lines("s1", 0, 100)
    iid = next(
        x["data"]["interactionId"]
        for _, l in lines
        for x in json.loads(l).get("facts", [])
        if x["type"] == "interaction.opened"
    )
    await actor.accept(
        "s1",
        Delivery("a1", "answers", {"answers": [{"interactionId": iid, "optionId": "approve"}]}),
    )
    f = await settle(store, "s1")
    assert calls == ["delete:/x"]
    assert "interaction.settled" in f and f.count("call.settled") == 1


async def test_approval_declined(store, make_actor):
    calls.clear()
    model = ScriptedModel([Step(calls=[Call("delete_file", {"path": "/x"})]), "OK, not deleting."])
    actor = await make_actor(Agent("a", "Files.", model, tools=[delete_file]))
    await actor.accept("s1", msg("d1", "delete /x"))
    await settle(store, "s1", want="turn.paused")
    await actor.accept(
        "s1",
        Delivery(
            "a1",
            "answers",
            {"answers": [{"interactionId": await opened(store, "s1"), "optionId": "deny"}]},
        ),
    )
    await settle(store, "s1")
    assert calls == []
    tool_msg = model.requests[-1][-1]
    assert tool_msg.role == "tool" and tool_msg.parts[0].is_error


async def test_cancel_keeps_partial_text(store, make_actor):
    model = ScriptedModel([Step(text=" ".join(["word"] * 200), delay=0.01)])
    actor = await make_actor(Agent("a", "Talk.", model))
    sub = actor.bus.subscribe("s1")
    await actor.accept("s1", msg("d1", "talk"))
    assert await sub.get(timeout=2) is not None  # output started
    await actor.accept("s1", Delivery("c1", "cancel", {}))
    await settle(store, "s1")
    lines = [json.loads(l) for _, l in await store.read_lines("s1", 0, 100)]
    allf = [x for l in lines for x in l.get("facts", [])]
    # eve keeps what streamed as the completed part and settles the run interrupted.
    part = next(x for x in allf if x["type"] == "content.completed")
    assert 0 < len(part["data"]["value"]) < len(" ".join(["word"] * 200))
    run = next(x for x in allf if x["type"] == "model.settled")
    assert run["data"]["outcome"] == "interrupted", run
    turn = next(x for x in allf if x["type"] == "turn.settled")
    assert turn["data"]["outcome"] == "cancelled"


async def test_steer_before_output_restarts_model(store, make_actor):
    gate = asyncio.Event()

    class Slow(ScriptedModel):
        pass

    model = ScriptedModel(["First answer.", "Answer with both."])
    orig = model.provider.stream

    async def stream(m, messages, **kw):
        if model.provider.played == 0:
            await gate.wait()
        async for e in orig(m, messages, **kw):
            yield e

    model.provider.stream = stream
    actor = await make_actor(Agent("a", "Talk.", model))
    await actor.accept("s1", msg("d1", "one"))
    await asyncio.sleep(0.1)
    await actor.accept("s1", msg("d2", "two"))
    await asyncio.sleep(0.1)
    gate.set()
    f = await settle(store, "s1")
    assert f.count("turn.started") == 1 and f.count("delivery.consumed") == 2
    # eve abandons the call that had not streamed yet and asks again with both messages.
    assert f.count("model.requested") == 2
    texts = [m.text for m in model.requests[-1] if m.role == "user"]
    assert texts == ["one", "two"]


async def test_queued_message_runs_next_turn(store, make_actor):
    model = ScriptedModel([Step(text="a b c d e f g h", delay=0.03), "Second."])
    actor = await make_actor(Agent("a", "Talk.", model))
    sub = actor.bus.subscribe("s1")
    await actor.accept("s1", msg("d1", "one"))
    await sub.get(timeout=2)
    await actor.accept("s1", msg("d2", "two", policy="queue"))
    f = await settle(store, "s1", n=2)
    assert f.count("turn.started") == 2


async def test_duplicate_delivery_is_ignored(store, make_actor):
    model = ScriptedModel(["One.", "Two."])
    actor = await make_actor(Agent("a", "Talk.", model))
    await actor.accept("s1", msg("d1", "hi"))
    r = await actor.accept("s1", msg("d1", "hi"))
    assert r["duplicate"]
    await settle(store, "s1")
    await asyncio.sleep(0.2)
    assert model.calls == 1


async def test_unknown_tool_and_bad_input_are_results(store, make_actor):
    model = ScriptedModel(
        [Step(calls=[Call("nope", {}), Call("get_weather", {"town": 1})]), "Sorry."]
    )
    actor = await make_actor(Agent("a", "W.", model, tools=[get_weather]))
    await actor.accept("s1", msg("d1", "x"))
    await settle(store, "s1")
    tool_msg = model.requests[-1][-1]
    assert tool_msg.role == "tool" and all(p.is_error for p in tool_msg.parts)


async def opened(store, sid):
    """The id of the interaction the session opened last."""
    lines = await store.read_lines(sid, 0, 10_000)
    return [
        x["data"]["interactionId"]
        for _, l in lines
        for x in json.loads(l).get("facts", [])
        if x["type"] == "interaction.opened"
    ][-1]
