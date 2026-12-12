"""Restate: one Virtual Object per session, the turn is an exclusive handler.

Model and tool calls are `ctx.run` blocks. Approval is an awakeable that the
client resolves over the ingress API. Steering cancels the invocation.
"""

import asyncio
import os
import sys
from datetime import timedelta

import httpx
import restate
from restate import ObjectContext, RunOptions

import common

INGRESS = os.environ.get("RESTATE_INGRESS", "http://localhost:8080")
ADMIN = os.environ.get("RESTATE_ADMIN", "http://localhost:9070")
PORT = int(os.environ.get("RESTATE_SERVICE_PORT", "9080"))

session = restate.VirtualObject("session", inactivity_timeout=timedelta(seconds=3))
RETRY = RunOptions(max_attempts=5, initial_retry_interval=timedelta(milliseconds=100))


async def publish_awakeable(sid: str, awk: str) -> None:
    await common.r().set(f"awk:{sid}", awk)


@session.handler()
async def turn(ctx: ObjectContext, a: dict) -> dict:
    sid = a["sid"]
    last = None
    for i in range(a["steps"]):
        try:
            last = await ctx.run_typed("model", common.fake_model, RETRY, sid, i, a["tokens"], a["delay"])
        except restate.TerminalError as e:  # cancelled while the model ran
            last = {"error": f"TerminalError {e.status_code}"}
            await ctx.run_typed("note", common.mark, RunOptions(), sid, f"turn_cancel_seen:{i}")
        if a["approval"] and i == 0:
            awk, fut = ctx.awakeable(type_hint=bool)
            await ctx.run_typed("publish", publish_awakeable, RunOptions(), sid, awk)
            await fut
        await ctx.run_typed("tool", common.fake_tool, RETRY, sid, i)
    return {"done": True, "last_model": last}


app = restate.app(services=[session])


class Engine:
    name = "restate"

    async def connect(self) -> None:
        self.http = httpx.AsyncClient(timeout=300, limits=httpx.Limits(max_connections=200))
        r = await self.http.post(f"{ADMIN}/deployments", json={"uri": f"http://127.0.0.1:{PORT}", "force": True})
        r.raise_for_status()
        self.inv: dict[str, str] = {}

    async def start(self, a: common.TurnArgs) -> None:
        r = await self.http.post(f"{INGRESS}/session/{a.sid}/turn/send", json=a.dict())
        r.raise_for_status()
        self.inv[a.sid] = r.json()["invocationId"]

    async def result(self, sid: str) -> dict:
        r = await self.http.get(f"{INGRESS}/restate/invocation/{self.inv[sid]}/attach")
        if r.status_code >= 400:
            return {"error": r.status_code, "body": r.text[:200]}
        return r.json()

    async def approve(self, sid: str) -> None:
        while not (awk := await common.r().get(f"awk:{sid}")):
            await asyncio.sleep(0.005)
        r = await self.http.post(f"{INGRESS}/restate/awakeables/{awk.decode()}/resolve", json=True)
        r.raise_for_status()

    async def steer(self, sid: str) -> None:
        r = await self.http.patch(f"{ADMIN}/invocations/{self.inv[sid]}/cancel")
        r.raise_for_status()

    async def close(self) -> None:
        await self.http.aclose()


async def worker() -> None:
    from hypercorn.asyncio import serve
    from hypercorn.config import Config

    cfg = Config()
    cfg.bind = [f"127.0.0.1:{PORT}"]
    cfg.loglevel = "WARNING"
    task = asyncio.create_task(serve(app, cfg))
    await asyncio.sleep(0.5)
    await common.r().set(f"ready:restate:{os.getpid()}", 1)
    await task


if __name__ == "__main__" and sys.argv[1:] == ["worker"]:
    asyncio.run(worker())
