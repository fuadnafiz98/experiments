"""Temporal: one workflow per turn, model and tool calls as activities.

Input (approval, steering) arrives as signals. Steering cancels the running
model activity; the activity learns of it on its next heartbeat.
"""

import asyncio
import os
import sys
from datetime import timedelta

from temporalio import activity, workflow
from temporalio.client import Client
from temporalio.common import RetryPolicy
from temporalio.exceptions import ActivityError

with workflow.unsafe.imports_passed_through():
    import common

ADDR = os.environ.get("TEMPORAL_ADDR", "localhost:7233")
QUEUE = "eve-bench"


@activity.defn
async def model_step(sid: str, step: int, tokens: int, delay: float) -> dict:
    return await common.fake_model(sid, step, tokens, delay, heartbeat=None if os.environ.get('T_NOHB') else (lambda k: activity.heartbeat(k)))


@activity.defn
async def tool_step(sid: str, step: int) -> str:
    return await common.fake_tool(sid, step)


@workflow.defn
class Turn:
    def __init__(self) -> None:
        self.approved: bool | None = None
        self.steered = False

    @workflow.signal
    def approve(self, ok: bool) -> None:
        self.approved = ok

    @workflow.signal
    def steer(self) -> None:
        self.steered = True

    @workflow.run
    async def run(self, a: dict) -> dict:
        partial = None
        for i in range(a["steps"]):
            if a.get("local") and not a["steerable"]:
                partial = await workflow.execute_local_activity(
                    model_step, args=[a["sid"], i, a["tokens"], a["delay"]],
                    start_to_close_timeout=timedelta(seconds=120),
                    retry_policy=RetryPolicy(maximum_attempts=5, initial_interval=timedelta(milliseconds=100)),
                )
                if a["approval"] and i == 0:
                    await workflow.wait_condition(lambda: self.approved is not None)
                await workflow.execute_local_activity(
                    tool_step, args=[a["sid"], i], start_to_close_timeout=timedelta(seconds=30),
                    retry_policy=RetryPolicy(maximum_attempts=5, initial_interval=timedelta(milliseconds=100)),
                )
                continue
            handle = workflow.start_activity(
                model_step,
                args=[a["sid"], i, a["tokens"], a["delay"]],
                start_to_close_timeout=timedelta(seconds=120),
                heartbeat_timeout=timedelta(seconds=a["heartbeat"]),
                retry_policy=RetryPolicy(maximum_attempts=5, initial_interval=timedelta(milliseconds=100)),
                cancellation_type=workflow.ActivityCancellationType.WAIT_CANCELLATION_COMPLETED,
            )
            if a["steerable"]:
                await workflow.wait_condition(lambda: self.steered or handle.done())
                if not handle.done():
                    handle.cancel()
            try:
                out = await handle
                partial = out
            except ActivityError as e:
                partial = {"error": type(e.cause).__name__ if e.cause else "ActivityError"}
            if a["approval"] and i == 0:
                await workflow.wait_condition(lambda: self.approved is not None)
            await workflow.execute_activity(
                tool_step,
                args=[a["sid"], i],
                start_to_close_timeout=timedelta(seconds=30),
                retry_policy=RetryPolicy(maximum_attempts=5, initial_interval=timedelta(milliseconds=100)),
            )
        return {"done": True, "last_model": partial}


class Engine:
    name = "temporal"

    async def connect(self) -> None:
        self.client = await Client.connect(ADDR)

    async def start(self, a: common.TurnArgs) -> None:
        d = a.dict()
        d["local"] = bool(os.environ.get("TEMPORAL_LOCAL"))
        await self.client.start_workflow(Turn.run, d, id=a.sid, task_queue=QUEUE)

    async def result(self, sid: str) -> dict:
        return await self.client.get_workflow_handle(sid).result()

    async def approve(self, sid: str) -> None:
        await self.client.get_workflow_handle(sid).signal(Turn.approve, True)

    async def steer(self, sid: str) -> None:
        await self.client.get_workflow_handle(sid).signal(Turn.steer)

    async def close(self) -> None:
        pass


async def worker() -> None:
    from temporalio.worker import Worker

    client = await Client.connect(ADDR)
    w = Worker(
        client,
        task_queue=QUEUE,
        workflows=[Turn],
        activities=[model_step, tool_step],
        max_concurrent_activities=1000,
        max_concurrent_workflow_tasks=500,
        max_cached_workflows=5000,
    )
    await common.r().set(f"ready:temporal:{os.getpid()}", 1)
    await w.run()


if __name__ == "__main__" and sys.argv[1:] == ["worker"]:
    asyncio.run(worker())
