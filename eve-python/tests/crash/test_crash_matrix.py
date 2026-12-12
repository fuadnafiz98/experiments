"""Crash-matrix rows (docs/design/crash-matrix.md) with real `os._exit` kills.

A worker process drives a session until a failpoint kills it like kill -9;
a survivor actor in the test process must finish the turn with the
guarantees the row states.
"""

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import ai
import pytest

from eve_python.actor.actor import Actor
from eve_python.agent.spec import Agent
from eve_python.store.postgres import PostgresStore
from eve_python.testing import ScriptedModel

WORKER = Path(__file__).with_name("worker.py")


def count(counter: Path, name: str) -> int:
    p = Path(f"{counter}.{name}")
    return len(p.read_text()) if p.exists() else 0


async def all_facts(store, sid="s1"):
    return [
        f
        for _, line in await store.read_lines(sid, 0, 10_000)
        for f in json.loads(line).get("facts", [])
    ]


async def wait_settled(store, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        f = await all_facts(store)
        if any(x["type"] == "turn.settled" for x in f):
            return f
        await asyncio.sleep(0.02)
    raise AssertionError(f"not settled: {[x['type'] for x in await all_facts(store)]}")


def run_worker(store, failpoint: str, scenario: str, counter: Path) -> None:
    if isinstance(store, PostgresStore):
        args = ["postgres", store.dsn, store.schema]
    else:
        args = ["sqlite", store.path, "-"]
    env = {**os.environ, "EVE_FAILPOINTS": f"{failpoint}=exit"}
    p = subprocess.run(
        [sys.executable, str(WORKER), *args, scenario, str(counter)],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert p.returncode == 137, (p.returncode, p.stdout, p.stderr[-2000:])


async def survivor(store, *, tools=(), idempotent=frozenset(), steps=("Done.",)):
    @ai.tool
    async def charge(amount: int) -> str:
        """Charge a card."""
        raise AssertionError("a non-idempotent tool must not run again")

    @ai.tool
    async def lookup(key: str) -> str:
        """Read-only lookup."""
        return "value-again"

    model = ScriptedModel(list(steps))
    actor = Actor(
        store,
        Agent("a", "Test.", model, tools=[charge, lookup], idempotent=frozenset({"lookup"})),
        sweep_s=0.05,
    )
    return actor, model


@pytest.fixture
async def crash_store(store):
    # SQLite: the worker process needs the file to itself.
    if not isinstance(store, PostgresStore):
        await store.close()
    yield store


async def reopen(store):
    if not isinstance(store, PostgresStore):
        await store.open()


async def test_R3_killed_after_claim_before_drive(crash_store, tmp_path):
    store = crash_store
    run_worker(store, "drive.start", "R3", tmp_path / "c")
    await reopen(store)
    actor, model = await survivor(store, steps=["Hello."])
    t0 = time.monotonic()
    await actor.start()
    f = await wait_settled(store)
    took = time.monotonic() - t0
    await actor.stop()
    assert [x["type"] for x in f].count("turn.settled") == 1 and model.calls == 1
    assert took < 1.0, f"recovery took {took:.2f}s"


async def test_M3_reply_complete_before_commit(crash_store, tmp_path):
    store = crash_store
    run_worker(store, "commit.before", "M3", tmp_path / "c")
    assert count(tmp_path / "c", "model") == 1
    await reopen(store)
    actor, model = await survivor(store, steps=["Hello."])
    await actor.start()
    f = await wait_settled(store)
    await actor.stop()
    types = [x["type"] for x in f]
    # the model call is paid twice; the log shows one run
    assert model.calls == 1 and types.count("model.requested") == 1
    assert types.count("turn.settled") == 1


async def test_T2_killed_while_tool_runs(crash_store, tmp_path):
    store = crash_store
    run_worker(store, "tool.before", "T2", tmp_path / "c")
    await reopen(store)
    actor, model = await survivor(store, steps=["Done."])
    await actor.start()
    f = await wait_settled(store)
    await actor.stop()
    settled = [x for x in f if x["type"] == "call.settled"]
    # eve settles a call whose outcome a crash made unknown as interrupted, and tells the model.
    assert len(settled) == 1 and settled[0]["data"]["outcome"] == "interrupted"
    assert count(tmp_path / "c", "charge") == 0  # killed before the body; never re-run
    note = model.requests[-1][-1]
    assert note.role == "user" and "interrupted your previous attempt" in note.text
    assert "charge" in note.text


@pytest.mark.xfail(
    strict=True,
    reason="idempotent tools are settled interrupted like eve; running them again on recovery "
    "is plan v4 decision 4, not ported yet (docs/review/phase1-review.md)",
)
async def test_T2_idempotent_tool_runs_again(crash_store, tmp_path):
    store = crash_store
    run_worker(store, "tool.after", "T2-idempotent", tmp_path / "c")
    assert count(tmp_path / "c", "lookup") == 1
    await reopen(store)
    actor, model = await survivor(store, steps=["Done."])
    await actor.start()
    f = await wait_settled(store)
    await actor.stop()
    settled = [x for x in f if x["type"] == "call.settled"]
    assert len(settled) == 1 and settled[0]["data"]["outcome"] == "completed"
    assert settled[0]["data"]["output"] == "value-again"


async def test_T6_zombie_tool_result_is_discarded(store):
    """A worker paused past its lease finishes a tool after the next owner settled it."""
    if not isinstance(store, PostgresStore):
        pytest.skip("needs two workers on one store at once")
    release = asyncio.Event()
    ran = []

    @ai.tool
    async def charge(amount: int) -> str:
        """Charge a card."""
        ran.append(1)
        await release.wait()
        return "charged"

    from eve_python.store.port import Delivery
    from eve_python.testing import Call, Step

    zombie = Actor(
        store,
        Agent(
            "a", "T.", ScriptedModel([Step(calls=[Call("charge", {"amount": 5})])]), tools=[charge]
        ),
        sweep_s=0.05,
    )
    await zombie.start()
    await zombie.accept("s1", Delivery("d1", "message", {"message": "go"}, turn_policy="steer"))
    while not ran:
        await asyncio.sleep(0.01)
    # Pause the zombie: no heartbeats, no sweeps. Its liveness lock stays held, so the
    # survivor must wait for the lease (1 s) to expire.
    for t in zombie._bg:
        t.cancel()
    other_store = PostgresStore(store.dsn, schema=store.schema, lease_s=1.0, pool_size=4)
    await other_store.open()
    actor, model = await survivor(other_store, steps=["Done."])
    await actor.start()
    f = await wait_settled(other_store)
    release.set()
    await asyncio.sleep(0.2)
    await actor.stop()
    await other_store.close()
    zombie._bg = []
    await zombie.stop()
    settled = [x for x in await all_facts(store) if x["type"] == "call.settled"]
    assert len(settled) == 1 and settled[0]["data"]["outcome"] == "interrupted"
    assert len(ran) == 1
    assert [x["type"] for x in f].count("turn.settled") == 1
