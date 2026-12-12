"""A minimal eve-style session actor on plain Postgres (no workflow engine).

This copies the shape of eve's own engine-free host (`hosts/fenced`): one
row per session holds the checkpoint; every step commits with one
compare-and-swap UPDATE on `version`; a lease with a heartbeat says which
worker owns the session; LISTEN/NOTIFY wakes workers; a sweeper revives
sessions whose lease expired. The turn runs inline in the worker that holds
the lease, so there is no queue hop between steps.
"""

import asyncio
import json
import os
import sys
import uuid

import asyncpg

import common

DSN = os.environ.get("PGACTOR_DSN", "postgresql://postgres:pg@localhost:5432/pgactor")
LEASE_S = 3.0

SCHEMA = """
create table if not exists eve_sessions (
  id text primary key,
  version bigint not null default 0,
  status text not null,            -- running | parked | done
  state jsonb not null,
  mailbox jsonb not null default '{}'::jsonb,
  lease_owner text,
  lease_until timestamptz,
  result jsonb
);
"""


class Actor:
    def __init__(self) -> None:
        self.owner = f"w-{os.getpid()}-{uuid.uuid4().hex[:6]}"
        self.driving: dict[str, asyncio.Task] = {}
        self.model_tasks: dict[str, asyncio.Task] = {}

    async def start(self) -> None:
        self.pool = await asyncpg.create_pool(DSN, min_size=10, max_size=60)
        await self.pool.execute(SCHEMA)
        self.listen = await asyncpg.connect(DSN)
        await self.listen.add_listener("eve_wake", lambda *a: self.wake(a[3]))
        await self.listen.add_listener("eve_steer", lambda *a: self.steer(a[3]))
        asyncio.create_task(self.sweeper())

    def wake(self, sid: str) -> None:
        if sid not in self.driving:
            self.driving[sid] = asyncio.create_task(self.drive(sid))
            self.driving[sid].add_done_callback(lambda _: self.driving.pop(sid, None))

    def steer(self, sid: str) -> None:
        t = self.model_tasks.get(sid)
        if t and not t.done():
            t.cancel()

    async def sweeper(self) -> None:
        while True:
            rows = await self.pool.fetch(
                "select id from eve_sessions where status = 'running' and (lease_until is null or lease_until < now())"
            )
            for row in rows:
                self.wake(row["id"])
            await asyncio.sleep(0.5)

    async def drive(self, sid: str) -> None:
        row = await self.pool.fetchrow(
            """update eve_sessions set lease_owner = $1, lease_until = now() + make_interval(secs => $3),
                   version = version + 1
               where id = $2 and status = 'running'
                 and (lease_owner is null or lease_until < now() or lease_owner = $1)
               returning version, state, mailbox""",
            self.owner, sid, LEASE_S,
        )
        if row is None:
            return
        version, state, mailbox = row["version"], json.loads(row["state"]), json.loads(row["mailbox"])
        hb = asyncio.create_task(self.heartbeat(sid))
        try:
            await self.run(sid, version, state, mailbox)
        finally:
            hb.cancel()

    async def heartbeat(self, sid: str) -> None:
        while True:
            await asyncio.sleep(LEASE_S / 3)
            await self.pool.execute(
                "update eve_sessions set lease_until = now() + make_interval(secs => $3) where id = $1 and lease_owner = $2",
                sid, self.owner, LEASE_S,
            )

    async def commit(self, sid: str, version: int, state: dict, status: str = "running", result=None, clear_mail=False) -> int | None:
        return await self.pool.fetchval(
            """update eve_sessions set state = $3, version = version + 1, status = $4, result = $5,
                   mailbox = case when $6 then '{}'::jsonb else mailbox end,
                   lease_owner = case when $4 = 'running' then lease_owner else null end
               where id = $1 and version = $2 and lease_owner = $7 returning version""",
            sid, version, json.dumps(state), status, json.dumps(result) if result is not None else None, clear_mail, self.owner,
        )

    async def run(self, sid: str, version: int, st: dict, mailbox: dict) -> None:
        a = st["a"]
        while True:
            i, phase = st["i"], st["phase"]
            if phase == "model":
                t = asyncio.create_task(common.fake_model(sid, i, a["tokens"], a["delay"]))
                self.model_tasks[sid] = t
                out = await t
                self.model_tasks.pop(sid, None)
                st = {**st, "last": out, "phase": "approve" if (a["approval"] and i == 0) else "tool"}
            elif phase == "approve":
                if "approval" not in mailbox:
                    v = await self.commit(sid, version, st, status="parked")
                    if v is None:  # an approval raced us: read it and go on
                        row = await self.pool.fetchrow("select version, mailbox from eve_sessions where id = $1", sid)
                        version, mailbox = row["version"], json.loads(row["mailbox"])
                        continue
                    return
                st = {**st, "phase": "tool"}
                v = await self.commit(sid, version, st, clear_mail=True)
                if v is None:
                    return
                version, mailbox = v, {}
                continue
            elif phase == "tool":
                await common.fake_tool(sid, i)
                st = {**st, "i": i + 1, "phase": "model"}
                if st["i"] >= a["steps"]:
                    await self.commit(sid, version, st, status="done", result={"done": True, "last_model": st.get("last")})
                    await self.pool.execute("select pg_notify('eve_done', $1)", sid)
                    return
            v = await self.commit(sid, version, st)
            if v is None:  # lost the lease
                return
            version = v


class Engine:
    name = "pgactor"

    async def connect(self) -> None:
        self.pool = await asyncpg.create_pool(DSN, min_size=5, max_size=40)
        self.listen = await asyncpg.connect(DSN)
        self.waiters: dict[str, asyncio.Event] = {}
        await self.listen.add_listener("eve_done", lambda *a: self.waiters.setdefault(a[3], asyncio.Event()).set())

    async def start(self, a: common.TurnArgs) -> None:
        state = {"a": a.dict(), "i": 0, "phase": "model"}
        await self.pool.execute(
            "insert into eve_sessions (id, status, state) values ($1, 'running', $2); ", a.sid, json.dumps(state)
        )
        await self.pool.execute("select pg_notify('eve_wake', $1)", a.sid)

    async def result(self, sid: str) -> dict:
        ev = self.waiters.setdefault(sid, asyncio.Event())
        while True:
            row = await self.pool.fetchrow("select status, result from eve_sessions where id = $1", sid)
            if row["status"] == "done":
                return json.loads(row["result"])
            try:
                await asyncio.wait_for(ev.wait(), 1.0)
            except TimeoutError:
                pass

    async def approve(self, sid: str) -> None:
        await self.pool.execute(
            """update eve_sessions set mailbox = mailbox || '{"approval": true}'::jsonb, version = version + 1,
                   status = case when status = 'parked' then 'running' else status end where id = $1""",
            sid,
        )
        await self.pool.execute("select pg_notify('eve_wake', $1)", sid)

    async def steer(self, sid: str) -> None:
        await self.pool.execute("select pg_notify('eve_steer', $1)", sid)

    async def close(self) -> None:
        await self.listen.close()
        await self.pool.close()


async def worker() -> None:
    actor = Actor()
    await actor.start()
    await common.r().set(f"ready:pgactor:{os.getpid()}", 1)
    await asyncio.Event().wait()


if __name__ == "__main__" and sys.argv[1:] == ["worker"]:
    asyncio.run(worker())
