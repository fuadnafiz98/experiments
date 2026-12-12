"""The Postgres store. The only module that imports asyncpg.

Hot-path statements are single round trips (docs/design/storage.md,
section 3). Liveness: each worker holds `pg_advisory_lock(NS, lock_key)` on
a dedicated connection for its whole life; when the process dies, Postgres
drops the lock and `claim` may take the worker's sessions at once instead of
waiting for the lease to expire (docs/design/actor-runtime.md, section 3).
"""

from __future__ import annotations

import json
import logging
import random
from collections.abc import Sequence
from importlib import resources
from typing import Any

import asyncpg

from eve_python.store.hub import Hub
from eve_python.store.port import (
    AcceptResult,
    Checkpoint,
    Claim,
    Commit,
    CommitResult,
    Delivery,
    InboxRow,
    LeaseState,
    NewSession,
    OutboxRow,
    SessionInfo,
)

log = logging.getLogger(__name__)

#: Advisory lock namespace (classid) for worker liveness locks.
LIVENESS_NS = 0x6576  # "ev"
#: Advisory lock key for migrations.
MIGRATE_LOCK = (0x6576, 0)

_LIVE_OWNER = f"""
  exists (select 1 from eve_workers w join pg_locks l
            on l.locktype = 'advisory' and l.classid = {LIVENESS_NS} and l.objid = w.lock_key
           and l.objsubid = 2 and l.granted
          where w.id = s.owner_id)
"""

_ACCEPT_SQL = """
with ins as (
  insert into eve_inbox (session_id, delivery_id, kind, turn_policy, payload, auth)
  select $1, $2, $3, $4, $5::jsonb, $6::jsonb
   where exists (select 1 from eve_sessions where id = $1 and not ended)
  on conflict (session_id, delivery_id) do nothing
  returning 1
), upd as (
  update eve_sessions s
     set inbox_seq = inbox_seq + 1,
         runnable = true,
         cancel_requested = cancel_requested or $3 = 'cancel',
         fence = case when $7::text is not null and (owner_id is null or lease_until < now())
                      then fence + 1 else fence end,
         lease_until = case when $7::text is not null and (owner_id is null or lease_until < now())
                      then now() + make_interval(secs => $8) else lease_until end,
         owner_id = case when $7::text is not null and (owner_id is null or lease_until < now())
                      then $7 else owner_id end,
         updated_at = now()
   where id = $1 and exists (select 1 from ins)
  returning fence, version, owner_id
)
select (select count(*) from ins) as inserted, upd.fence, upd.version, upd.owner_id,
       pg_notify('eve_wake', $1)
  from (select 1) one left join upd on true
"""

_COMMIT_SQL = """
with s as (
  update eve_sessions
     set state = $5::jsonb, context = $6::jsonb, version = version + 1, commit_id = $7,
         next_line = next_line + cardinality($8::text[]),
         history_len = $10,
         runnable = $12, wake_at = case when $13::bigint is null then null
                                        else to_timestamp($13::bigint / 1000.0) end,
         cancel_requested = $14,
         owner_id = case when $15 then owner_id end,
         lease_until = case when $15 then now() + make_interval(secs => $19) end,
         ended = $16, lines_closed = $17,
         updated_at = now()
   where id = $1 and fence = $2 and owner_id = $3 and version = $4
  returning next_line - cardinality($8::text[]) as base, version, history_epoch
), l as (
  insert into eve_lines (session_id, seq, fence, line)
  select $1, s.base + t.ord - 1, $2, t.line
    from s, unnest($8::text[]) with ordinality as t(line, ord)
), h as (
  insert into eve_history (session_id, epoch, idx, message)
  select $1, s.history_epoch, $9 + t.ord - 1, t.msg
    from s, unnest($11::jsonb[]) with ordinality as t(msg, ord)
), o as (
  insert into eve_outbox (session_id, channel, address, dedupe_key, op, payload)
  select $1, x->>'channel', x->>'address', x->>'dedupe_key', x->>'op', x->'payload'
    from s, unnest($18::jsonb[]) as x
  on conflict (dedupe_key) do nothing
), ic as (
  update eve_inbox set status = 'done'
   where session_id = $1 and delivery_id = any($20::text[]) and exists (select 1 from s)
), it as (
  update eve_inbox set status = 'taken', taken_fence = $2
   where session_id = $1 and delivery_id = any($21::text[]) and status = 'pending'
     and not (delivery_id = any($20::text[]))
     and exists (select 1 from s)
)
select s.version, s.base,
       case when cardinality($8::text[]) > 0 then pg_notify('eve_lines', $1) end,
       case when not $15 and $12 then pg_notify('eve_wake', $1) end
  from s
"""


_PROGRESS_SQL = """
with s as (
  update eve_sessions set next_line = next_line + cardinality($4::text[])
   where id = $1 and fence = $2 and owner_id = $3
  returning next_line - cardinality($4::text[]) as base
), l as (
  insert into eve_lines (session_id, seq, fence, line)
  select $1, s.base + t.ord - 1, $2, t.line
    from s, unnest($4::text[]) with ordinality as t(line, ord)
)
select s.base, pg_notify('eve_lines', $1) from s
"""


def _j(v: Any) -> str | None:
    return None if v is None else json.dumps(v, separators=(",", ":"))


class PostgresStore:
    def __init__(
        self,
        dsn: str,
        *,
        schema: str = "eve",
        lease_s: float = 5.0,
        pool_size: int = 20,
    ) -> None:
        self.dsn = dsn
        self.schema = schema
        self.lease_s = lease_s
        self.pool_size = pool_size
        self.hub = Hub()
        self._pool: asyncpg.Pool | None = None
        self._listen: asyncpg.Connection | None = None
        #: One dedicated connection per registered worker, holding its liveness lock.
        self._liveness: dict[str, asyncpg.Connection] = {}

    # -- lifecycle ----------------------------------------------------------------
    async def open(self) -> None:
        settings = {"search_path": self.schema}
        self._pool = await asyncpg.create_pool(
            self.dsn, min_size=2, max_size=self.pool_size, server_settings=settings
        )
        self._listen = await asyncpg.connect(self.dsn, server_settings=settings)
        for chan, name in (("eve_wake", "wake"), ("eve_lines", "lines")):
            await self._listen.add_listener(
                chan, lambda _c, _p, _ch, payload, name=name: self.hub.publish(name, payload)
            )

    async def close(self) -> None:
        for conn in (self._listen, *self._liveness.values()):
            if conn is not None:
                await conn.close()
        self._listen = None
        self._liveness = {}
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @property
    def pool(self) -> asyncpg.Pool:
        assert self._pool is not None, "store is not open"
        return self._pool

    async def migrate(self) -> None:
        conn: asyncpg.Connection = await asyncpg.connect(self.dsn)
        try:
            await conn.execute(f'create schema if not exists "{self.schema}"')
            await conn.execute(f'set search_path to "{self.schema}"')
            await conn.execute("select pg_advisory_lock($1, $2)", *MIGRATE_LOCK)
            try:
                await conn.execute(
                    "create table if not exists eve_migrations (version integer primary key,"
                    " name text not null, applied_at timestamptz not null default now())"
                )
                done = {
                    r["version"] for r in await conn.fetch("select version from eve_migrations")
                }
                for version, name, sql in _migrations("postgres"):
                    if version in done:
                        continue
                    async with conn.transaction():
                        await conn.execute(sql)
                        await conn.execute(
                            "insert into eve_migrations (version, name) values ($1, $2)",
                            version,
                            name,
                        )
            finally:
                await conn.execute("select pg_advisory_unlock($1, $2)", *MIGRATE_LOCK)
        finally:
            await conn.close()

    # -- workers -------------------------------------------------------------------
    async def register_worker(self, worker_id: str, *, build: str, capacity: int) -> None:
        conn = await asyncpg.connect(self.dsn, server_settings={"search_path": self.schema})
        self._liveness[worker_id] = conn
        for _ in range(100):
            key = random.randint(1, 2**31 - 1)
            if await conn.fetchval("select pg_try_advisory_lock($1, $2)", LIVENESS_NS, key):
                break
        else:  # pragma: no cover - 100 collisions in 2**31
            raise RuntimeError("could not take a liveness lock")
        await self.pool.execute(
            "insert into eve_workers (id, lock_key, build, capacity) values ($1, $2, $3, $4)"
            " on conflict (id) do update set lock_key = excluded.lock_key, seen_at = now()",
            worker_id,
            key,
            build,
            capacity,
        )

    async def unregister_worker(self, worker_id: str) -> None:
        await self.pool.execute("delete from eve_workers where id = $1", worker_id)
        conn = self._liveness.pop(worker_id, None)
        if conn is not None:
            await conn.close()

    # -- hot path --------------------------------------------------------------------
    async def create(self, session_id: str, new: NewSession) -> bool:
        return bool(
            await self.pool.fetchval(
                "insert into eve_sessions (id, root_id, parent_id, parent_call_id, kind, agent,"
                " schema_version, state, context) values ($1, $2, $3, $4, $5, $6, $7, $8::jsonb,"
                " $9::jsonb) on conflict (id) do nothing returning true",
                session_id,
                new.root_id or session_id,
                new.parent_id,
                new.parent_call_id,
                new.kind,
                new.agent,
                new.schema_version,
                _j(new.state),
                _j(new.context),
            )
        )

    async def accept(
        self, session_id: str, delivery: Delivery, *, owner: str | None, create: NewSession | None
    ) -> AcceptResult:
        created = False
        if create is not None:
            created = await self.create(session_id, create)
        row = await self.pool.fetchrow(
            _ACCEPT_SQL,
            session_id,
            delivery.delivery_id,
            delivery.kind,
            delivery.turn_policy,
            _j(delivery.payload),
            _j(delivery.auth),
            owner,
            self.lease_s,
        )
        assert row is not None
        if row["inserted"] == 0:
            exists = await self.pool.fetchrow(
                "select ended, fence, version from eve_sessions where id = $1", session_id
            )
            if exists is None or exists["ended"]:
                return AcceptResult(False, created, False, 0, 0, accepted=False)
            return AcceptResult(True, created, False, exists["fence"], exists["version"])
        acquired = owner is not None and row["owner_id"] == owner
        return AcceptResult(False, created, acquired, row["fence"], row["version"])

    async def claim(
        self, session_id: str, owner: str, agents: Sequence[str] | None = None
    ) -> Claim | None:
        row = await self.pool.fetchrow(
            f"""update eve_sessions s
                   set fence = fence + 1, owner_id = $2,
                       lease_until = now() + make_interval(secs => $3), updated_at = now()
                 where id = $1 and not ended
                   and ($4::text[] is null or agent = any($4::text[]))
                   and (owner_id is null or lease_until < now() or not {_LIVE_OWNER})
                returning fence, version""",
            session_id,
            owner,
            self.lease_s,
            None if agents is None else list(agents),
        )
        return None if row is None else Claim(session_id, row["fence"], row["version"])

    async def load(self, session_id: str, fence: int) -> Checkpoint | None:
        async with self.pool.acquire() as conn:
            row = await conn.fetchrow("select * from eve_sessions where id = $1", session_id)
            if row is None or row["fence"] != fence:
                return None
            hist = await conn.fetch(
                "select message from eve_history where session_id = $1 and epoch = $2"
                " and idx < $3 order by idx",
                session_id,
                row["history_epoch"],
                row["history_len"],
            )
        return Checkpoint(
            session_id=session_id,
            agent=row["agent"],
            fence=row["fence"],
            version=row["version"],
            schema_version=row["schema_version"],
            state=json.loads(row["state"]),
            context=json.loads(row["context"]),
            history=[json.loads(h["message"]) for h in hist],
            history_epoch=row["history_epoch"],
            next_line=row["next_line"],
            lines_closed=row["lines_closed"],
            cancel_requested=row["cancel_requested"],
            inbox_seq=row["inbox_seq"],
            ended=row["ended"],
        )

    async def pending_inbox(self, session_id: str) -> tuple[int, list[InboxRow]]:
        seq = await self.pool.fetchval(
            "select inbox_seq from eve_sessions where id = $1", session_id
        )
        rows = await self.pool.fetch(
            "select seq, delivery_id, kind, payload, turn_policy, auth from eve_inbox"
            " where session_id = $1 and status in ('pending', 'taken') order by seq",
            session_id,
        )
        return seq or 0, [
            InboxRow(
                r["seq"],
                r["delivery_id"],
                r["kind"],
                json.loads(r["payload"]),
                r["turn_policy"],
                None if r["auth"] is None else json.loads(r["auth"]),
            )
            for r in rows
        ]

    async def commit(self, c: Commit) -> CommitResult | None:
        if c.history_new_epoch is not None:
            return await self._commit_new_epoch(c)
        sends = [
            _j(
                {
                    "channel": s.channel,
                    "address": s.address,
                    "dedupe_key": s.dedupe_key,
                    "op": s.op,
                    "payload": s.payload,
                }
            )
            for s in c.sends
        ]
        row = await self.pool.fetchrow(
            _COMMIT_SQL,
            c.session_id,
            c.fence,
            c.owner,
            c.version,
            _j(c.state),
            _j(c.context),
            c.commit_id,
            list(c.lines),
            c.history_len - len(c.history_append),
            c.history_len,
            [_j(m) for m in c.history_append],
            c.runnable,
            c.wake_at_ms,
            c.cancel_requested,
            c.keep_lease,
            c.ended,
            c.lines_closed,
            sends,
            self.lease_s,
            list(c.consumed),
            list(c.taken),
        )
        return None if row is None else CommitResult(row["version"], row["base"])

    async def append_progress(
        self, session_id: str, fence: int, owner: str, lines: Sequence[str]
    ) -> int | None:
        row = await self.pool.fetchrow(_PROGRESS_SQL, session_id, fence, owner, list(lines))
        return None if row is None else int(row["base"])

    async def _commit_new_epoch(self, c: Commit) -> CommitResult | None:
        """Compaction and clear: write a new history epoch, then the normal commit."""
        assert c.history_new_epoch is not None
        async with self.pool.acquire() as conn, conn.transaction():
            epoch = await conn.fetchval(
                "update eve_sessions set history_epoch = history_epoch + 1"
                " where id = $1 and fence = $2 and owner_id = $3 and version = $4"
                " returning history_epoch",
                c.session_id,
                c.fence,
                c.owner,
                c.version,
            )
            if epoch is None:
                return None
            await conn.executemany(
                "insert into eve_history (session_id, epoch, idx, message) values ($1, $2, $3, $4)",
                [(c.session_id, epoch, i, _j(m)) for i, m in enumerate(c.history_new_epoch)],
            )
            sends = [
                _j(
                    {
                        "channel": s.channel,
                        "address": s.address,
                        "dedupe_key": s.dedupe_key,
                        "op": s.op,
                        "payload": s.payload,
                    }
                )
                for s in c.sends
            ]
            row = await conn.fetchrow(
                _COMMIT_SQL,
                c.session_id,
                c.fence,
                c.owner,
                c.version,
                _j(c.state),
                _j(c.context),
                c.commit_id,
                list(c.lines),
                0,
                len(c.history_new_epoch),
                [],
                c.runnable,
                c.wake_at_ms,
                c.cancel_requested,
                c.keep_lease,
                c.ended,
                c.lines_closed,
                sends,
                self.lease_s,
                list(c.consumed),
                list(c.taken),
            )
            return None if row is None else CommitResult(row["version"], row["base"])

    async def heartbeat(self, owner: str, session_ids: Sequence[str]) -> list[LeaseState]:
        rows = await self.pool.fetch(
            "update eve_sessions set lease_until = now() + make_interval(secs => $3)"
            " where owner_id = $1 and id = any($2::text[])"
            " returning id, fence, inbox_seq, cancel_requested",
            owner,
            list(session_ids),
            self.lease_s,
        )
        return [
            LeaseState(r["id"], r["fence"], r["inbox_seq"], r["cancel_requested"]) for r in rows
        ]

    async def release(
        self,
        session_id: str,
        fence: int,
        owner: str,
        *,
        seen_inbox_seq: int | None,
        wake_at_ms: int | None = None,
    ) -> bool | None:
        row = await self.pool.fetchrow(
            """with s as (
                 update eve_sessions set owner_id = null, lease_until = null,
                        runnable = ($4::bigint is null or inbox_seq <> $4 or cancel_requested),
                        wake_at = case when $5::bigint is null then null
                                       else to_timestamp($5::bigint / 1000.0) end,
                        updated_at = now()
                  where id = $1 and fence = $2 and owner_id = $3
                 returning runnable)
               select runnable, case when runnable then pg_notify('eve_wake', $1) end from s""",
            session_id,
            fence,
            owner,
            seen_inbox_seq,
            wake_at_ms,
        )
        return None if row is None else bool(row["runnable"])

    async def sweep(self, owner: str, limit: int, agents: Sequence[str] | None = None) -> list[str]:
        rows = await self.pool.fetch(
            f"""(select id from eve_sessions s
                  where runnable and not ended
                    and ($2::text[] is null or agent = any($2::text[]))
                    and (owner_id is null or lease_until < now() or not {_LIVE_OWNER})
                  order by updated_at limit $1)
                union
                (select id from eve_sessions s
                  where wake_at <= now() and owner_id is null and not ended
                    and ($2::text[] is null or agent = any($2::text[])) limit $1)""",
            limit,
            None if agents is None else list(agents),
        )
        return [r["id"] for r in rows]

    async def request_cancel(self, session_id: str) -> None:
        await self.pool.execute(
            "update eve_sessions set cancel_requested = true where id = $1", session_id
        )

    # -- reading ----------------------------------------------------------------------
    async def info(self, session_id: str) -> SessionInfo | None:
        r = await self.pool.fetchrow(
            "select agent, next_line, lines_closed, ended, owner_id, runnable from eve_sessions"
            " where id = $1",
            session_id,
        )
        if r is None:
            return None
        return SessionInfo(
            session_id,
            r["agent"],
            r["next_line"],
            r["lines_closed"],
            r["ended"],
            r["owner_id"],
            r["runnable"],
        )

    async def read_lines(self, session_id: str, start: int, limit: int) -> list[tuple[int, str]]:
        rows = await self.pool.fetch(
            "select seq, line from eve_lines where session_id = $1 and seq >= $2"
            " order by seq limit $3",
            session_id,
            start,
            limit,
        )
        return [(r["seq"], r["line"]) for r in rows]

    # -- outbox -------------------------------------------------------------------------
    async def claim_outbox(self, owner: str, limit: int) -> list[OutboxRow]:
        rows = await self.pool.fetch(
            """update eve_outbox o set status = 'sending', locked_by = $1,
                      locked_until = now() + interval '30 seconds', attempts = attempts + 1
                where id in (select id from eve_outbox
                              where status in ('pending', 'sending') and next_attempt_at <= now()
                                and (locked_until is null or locked_until < now())
                              order by id limit $2 for update skip locked)
               returning id, session_id, channel, address, dedupe_key, op, payload, attempts""",
            owner,
            limit,
        )
        return [
            OutboxRow(
                r["id"],
                r["session_id"],
                r["channel"],
                r["address"],
                r["dedupe_key"],
                r["op"],
                json.loads(r["payload"]),
                r["attempts"],
            )
            for r in rows
        ]

    async def settle_outbox(
        self, row_id: int, *, ok: bool, provider_id: str | None = None, error: str | None = None
    ) -> None:
        if ok:
            await self.pool.execute(
                "update eve_outbox set status = 'sent', sent_at = now(), provider_id = $2,"
                " locked_by = null, locked_until = null where id = $1",
                row_id,
                provider_id,
            )
        else:
            await self.pool.execute(
                """update eve_outbox set last_error = $2, locked_by = null, locked_until = null,
                          status = case when attempts >= 8 then 'dead' else 'pending' end,
                          next_attempt_at = now() + make_interval(secs => least(300, 2 ^ attempts))
                    where id = $1""",
                row_id,
                error,
            )

    async def drop_schema(self) -> None:
        """Tests only."""
        conn = await asyncpg.connect(self.dsn)
        try:
            await conn.execute(f'drop schema if exists "{self.schema}" cascade')
        finally:
            await conn.close()


def _migrations(kind: str) -> list[tuple[int, str, str]]:
    out = []
    root = resources.files("eve_python.store.migrations").joinpath(kind)
    for entry in sorted(root.iterdir(), key=lambda e: e.name):
        if entry.name.endswith(".sql"):
            version = int(entry.name.split("_", 1)[0])
            out.append((version, entry.name, entry.read_text()))
    return out
