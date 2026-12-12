"""Regression tests for the phase-1 review (docs/review/phase1-review.md)."""

import asyncio

import ai

from eve_python.agent.spec import Agent
from eve_python.testing import Call, ScriptedModel, Step

from tests.actor.test_turns import msg, settle


@ai.tool
async def slow(x: int) -> str:
    """Slow tool."""
    await asyncio.sleep(0.3)
    return "ok"


async def test_steer_during_tool_keeps_history_order(store, make_actor):
    model = ScriptedModel([Step(calls=[Call("slow", {"x": 1})]), "Done."])
    actor = await make_actor(Agent("a", "T.", model, tools=[slow]))
    await actor.accept("s1", msg("d1", "go"))
    await asyncio.sleep(0.15)  # the tool is running
    await actor.accept("s1", msg("d2", "also this"))
    await settle(store, "s1")
    roles = [m.role for m in model.requests[-1]]
    print("roles in the next model request:", roles)
    i = roles.index("assistant")
    assert roles[i + 1] == "tool", roles
