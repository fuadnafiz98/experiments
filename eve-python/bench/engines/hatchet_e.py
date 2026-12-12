"""Hatchet (self-hosted hatchet-lite on Postgres): a durable task per turn.

Model and tool calls are child tasks the durable task runs and awaits.
Approval is a durable wait for an event. Steering cancels the running model
child task. Hatchet's durable streams carry deltas when asked.
"""

import asyncio
import json
import os
import sys
import time
from datetime import timedelta

from pydantic import BaseModel

import common

TOKEN_FILE = "/tmp/claude-0/s/685571608077/scratchpad/hatchet-run/token"
os.environ.setdefault("HATCHET_CLIENT_TOKEN", open(TOKEN_FILE).read().strip())
os.environ.setdefault("HATCHET_CLIENT_TLS_STRATEGY", "none")
os.environ.setdefault("HATCHET_CLIENT_HOST_PORT", "localhost:7077")
os.environ.setdefault("HATCHET_CLIENT_SERVER_URL", "http://localhost:8888")

from hatchet_sdk import Context, DurableContext, Hatchet  # noqa: E402

hatchet = Hatchet()


class StepIn(BaseModel):
    sid: str
    step: int
    tokens: int = 1
    delay: float = 0.0
    native: bool = False


class TurnIn(BaseModel):
    sid: str
    steps: int = 1
    tokens: int = 1
    delay: float = 0.0
    approval: bool = False
    steerable: bool = False
    heartbeat: float = 2.0
    native_stream: bool = False


@hatchet.task(name="model_step", input_validator=StepIn, retries=4, execution_timeout=timedelta(seconds=120))
async def model_step(input: StepIn, ctx: Context) -> dict:
    await common.r().set(f"hrun:{input.sid}:{input.step}", ctx.workflow_run_id)
    if not input.native:
        return await common.fake_model(input.sid, input.step, input.tokens, input.delay)
    out = await common.fake_model(input.sid, input.step, input.tokens, 0)
    for k in range(input.tokens):
        await hatchet.streams.aio_publish(f"deltas-{input.sid}", json.dumps({"k": k, "t": time.time()}))
        if input.delay:
            await asyncio.sleep(input.delay)
    return out


@hatchet.task(name="tool_step", input_validator=StepIn, retries=4, execution_timeout=timedelta(seconds=30))
async def tool_step(input: StepIn, ctx: Context) -> dict:
    return {"out": await common.fake_tool(input.sid, input.step)}


@hatchet.durable_task(name="turn", input_validator=TurnIn, execution_timeout=timedelta(hours=1))
async def turn(input: TurnIn, ctx: DurableContext) -> dict:
    last = None
    for i in range(input.steps):
        try:
            last = await model_step.aio_run(StepIn(sid=input.sid, step=i, tokens=input.tokens, delay=input.delay, native=input.native_stream))
        except Exception as e:
            last = {"error": type(e).__name__}
        if input.approval and i == 0:
            await ctx.aio_wait_for_event(f"approval:{input.sid}")
        await tool_step.aio_run(StepIn(sid=input.sid, step=i))
    return {"done": True, "last_model": last}


class Engine:
    name = "hatchet"

    async def connect(self) -> None:
        self.refs: dict = {}

    async def start(self, a: common.TurnArgs) -> None:
        self.refs[a.sid] = await turn.aio_run(TurnIn(**a.dict()), wait_for_result=False)

    async def result(self, sid: str) -> dict:
        try:
            res = await self.refs[sid].aio_result()
            return res.get("turn", res) if isinstance(res, dict) else res
        except Exception as e:
            return {"error": type(e).__name__, "detail": str(e)[:200]}

    async def approve(self, sid: str) -> None:
        await hatchet.events.aio_push(f"approval:{sid}", {"ok": True})

    async def steer(self, sid: str) -> None:
        run_id = await common.r().get(f"hrun:{sid}:0")
        await hatchet.runs.aio_cancel(run_id.decode())

    async def native_stream(self, sid: str, n: int) -> dict:
        lat = []
        async for ev in hatchet.streams.aio_subscribe(f"deltas-{sid}"):
            lat.append(time.time() - json.loads(ev.payload)["t"])
            if len(lat) == n:
                break
        return common.summary_ms(lat)

    async def close(self) -> None:
        pass


def worker() -> None:
    import redis

    w = hatchet.worker("bench", slots=1000, durable_slots=1000, workflows=[turn, model_step, tool_step])
    redis.Redis.from_url(common.REDIS_URL).set(f"ready:hatchet:{os.getpid()}", 1)
    w.start()


if __name__ == "__main__" and sys.argv[1:] == ["worker"]:
    worker()
