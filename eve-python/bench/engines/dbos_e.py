"""DBOS on Postgres: one workflow per turn, started through a queue.

Model and tool calls are async steps. Approval is `recv` on a topic. DBOS
cannot cancel one step and continue; steering here cancels the workflow,
and the model step is `preemptible` so it stops with it.
"""

import asyncio
import os
import sys

from dbos import DBOS, DBOSClient, EnqueueOptions

import common

DB = os.environ.get("DBOS_DB", "postgresql://postgres:pg@localhost:5432/dbos_bench")
POLL = float(os.environ.get("DBOS_QUEUE_POLL", "0.05"))


@DBOS.step(retries_allowed=True, max_attempts=5, interval_seconds=0.1, preemptible=True)
async def model_step(sid: str, step: int, tokens: int, delay: float, native: bool) -> dict:
    if not native:
        return await common.fake_model(sid, step, tokens, delay)
    import json
    import time

    out = await common.fake_model(sid, step, tokens, 0)  # bus side
    for k in range(tokens):  # engine stream side
        await DBOS.write_stream_async("deltas", json.dumps({"k": k, "t": time.time()}))
        if delay:
            await asyncio.sleep(delay)
    return out


@DBOS.step(retries_allowed=True, max_attempts=5, interval_seconds=0.1)
async def tool_step(sid: str, step: int) -> str:
    return await common.fake_tool(sid, step)


@DBOS.workflow()
async def turn(a: dict) -> dict:
    last = None
    for i in range(a["steps"]):
        last = await model_step(a["sid"], i, a["tokens"], a["delay"], a.get("native_stream", False))
        if a["approval"] and i == 0:
            await DBOS.recv_async("approval", timeout_seconds=3600)
        await tool_step(a["sid"], i)
    return {"done": True, "last_model": last}


class Engine:
    name = "dbos"

    async def connect(self) -> None:
        self.client = DBOSClient(system_database_url=DB, use_listen_notify=True, system_database_pool_size=60)

    async def start(self, a: common.TurnArgs) -> None:
        opts: EnqueueOptions = {"queue_name": "eve", "workflow_name": "turn", "workflow_id": a.sid}
        await self.client.enqueue_async(opts, a.dict())

    async def result(self, sid: str) -> dict:
        h = await self.client.retrieve_workflow_async(sid)
        try:
            return await h.get_result()
        except Exception as e:
            return {"error": type(e).__name__, "last_model": {"error": type(e).__name__}}

    async def approve(self, sid: str) -> None:
        await self.client.send_async(sid, True, topic="approval")

    async def steer(self, sid: str) -> None:
        await self.client.cancel_workflow_async(sid)

    async def native_stream(self, sid: str, n: int) -> dict:
        import json
        import time

        lat = []
        async for v in self.client.read_stream_async(sid, "deltas"):
            lat.append(time.time() - json.loads(v)["t"])
            if len(lat) == n:
                break
        return common.summary_ms(lat)

    async def close(self) -> None:
        self.client.destroy()


async def worker() -> None:
    DBOS(config={
        "name": "eve-bench",
        "system_database_url": DB,
        "notification_coalesce_sec": 0.001,
        "notification_listener_polling_interval_sec": 0.05,
        "sys_db_pool_size": 60,
    })
    DBOS.launch()
    await DBOS.register_queue_async("eve", polling_interval_sec=POLL, worker_concurrency=1000)
    await common.r().set(f"ready:dbos:{os.getpid()}", 1)
    await asyncio.Event().wait()


if __name__ == "__main__" and sys.argv[1:] == ["worker"]:
    asyncio.run(worker())
