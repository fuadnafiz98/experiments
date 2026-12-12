"""A worker process for crash tests: drives one session until a failpoint kills it.

usage: python worker.py <store-kind> <store-arg> <schema> <scenario> <counter-file>
"""

import asyncio
import os
import sys

import ai

from eve_python.actor.actor import Actor
from eve_python.agent.spec import Agent
from eve_python.store.port import Delivery
from eve_python.store.postgres import PostgresStore
from eve_python.store.sqlite import SQLiteStore
from eve_python.testing import Call, ScriptedModel, Step

kind, arg, schema, scenario, counter = sys.argv[1:6]


def bump(name: str) -> None:
    with open(f"{counter}.{name}", "a") as f:
        f.write("x")


@ai.tool
async def charge(amount: int) -> str:
    """Charge a card."""
    bump("charge")
    await asyncio.sleep(0.05)
    return "charged"


@ai.tool
async def lookup(key: str) -> str:
    """Read-only lookup."""
    bump("lookup")
    return "value"


def agent() -> Agent:
    tool = "lookup" if scenario.endswith("idempotent") else "charge"
    args = {"key": "k"} if tool == "lookup" else {"amount": 5}
    steps = [Step(calls=[Call(tool, args)]), "Done."] if scenario.startswith("T") else ["Hello."]
    model = ScriptedModel(steps)
    orig = model.provider.stream

    async def stream(*a, **k):
        bump("model")
        async for e in orig(*a, **k):
            yield e

    model.provider.stream = stream
    return Agent("a", "Test.", model, tools=[charge, lookup], idempotent=frozenset({"lookup"}))


async def main() -> None:
    store = (
        SQLiteStore(arg, lease_s=1.0)
        if kind == "sqlite"
        else PostgresStore(arg, schema=schema, lease_s=1.0, pool_size=4)
    )
    await store.open()
    actor = Actor(store, agent(), sweep_s=0.05)
    await actor.start()
    await actor.accept("s1", Delivery("d1", "message", {"message": "go"}, turn_policy="steer"))
    print("accepted", flush=True)
    await asyncio.sleep(30)
    os._exit(3)  # a failpoint should have killed us before this


asyncio.run(main())
