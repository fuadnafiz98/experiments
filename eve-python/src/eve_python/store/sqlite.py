"""The SQLite store: one process, for development, tests and small installs.

Same port and same fence rules as Postgres (docs/design/storage.md, section
4). Differences:

- One connection, WAL mode, `synchronous = FULL`; every write is one
  `BEGIN IMMEDIATE` transaction.
- Liveness is an exclusive `flock` on `<db>.lock`, held for the life of the
  process. Holding it proves no other process uses the file, so every lease
  held by an owner that is not a worker of this process is dead and can be
  taken over at once.
- Notifications go straight to the in-process hub.
"""

from __future__ import annotations

import asyncio
import contextlib
import fcntl
import json
import os
import sqlite3
import time
from collections.abc import Coroutine, Sequence
from importlib import resources
from typing import Any, TypeVar

import aiosqlite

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

_T = TypeVar("_T")


def _now() -> int:
    return int(time.time() * 1000)


def _j(v: Any) -> str | None:
    return None if v is None else json.dumps(v, separators=(",", ":"))


class SQLiteStore:
    def __init__(self, path: str, *, lease_s: float = 5.0) -> None:
        self.path = path
        self.lease_s = lease_s
        self.hub = Hub()
        self._db: aiosqlite.Connection | None = None
        self._lock_fd: int | None = None
        self._workers: set[str] = set()
        self._wlock = asyncio.Lock()

    @property
    def lease_ms(self) -> int:
        return int(self.lease_s * 1000)

    async def open(self) -> None:
        if self.path != ":memory:":
            fd = os.open(self.path + ".lock", os.O_CREAT | os.O_RDWR, 0o644)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                raise RuntimeError(
                    f"{self.path} is in use by another process; SQLite mode is one process only"
                ) from None
            self._lock_fd = fd
        self._db = await aiosqlite.connect(self.path, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        await self._db.execute("pragma journal_mode = wal")
        await self._db.execute("pragma synchronous = full")
        await self._db.execute("pragma foreign_keys = on")
        await self._db.execute("pragma busy_timeout = 5000")

    async def close(self) -> None:
        if self._db is not None:
            await self._db.close()
            self._db = None
        if self._lock_fd is not None:
            fcntl.flock(self._lock_fd, fcntl.LOCK_UN)
            os.close(self._lock_fd)
            self._lock_fd = None

    @property
    def db(self) -> aiosqlite.Connection:
        assert self._db is not None, "store is not open"
        return self._db

    async def _fetch(self, sql: str, args: tuple[Any, ...] = ()) -> list[sqlite3.Row]:
        """A read. Takes the lock: with one connection, a read must never run
        inside another task's open transaction and see its uncommitted rows."""
        async with self._wlock:
            return list(await self.db.execute_fetchall(sql, args))

    async def migrate(self) -> None:
        await self.db.execute(
            "create table if not exists eve_migrations (version integer primary key,"
            " name text not null, applied_at integer not null)"
        )
        done = {r[0] for r in await self.db.execute_fetchall("select version from eve_migrations")}
        root = resources.files("eve_python.store.migrations").joinpath("sqlite")
        for entry in sorted(root.iterdir(), key=lambda e: e.name):
            if not entry.name.endswith(".sql"):
                continue
            version = int(entry.name.split("_", 1)[0])
            if version in done:
                continue
            await self.db.executescript(
                "begin immediate;\n"
                + entry.read_text()
                + f"\ninsert into eve_migrations values ({version}, '{entry.name}', {_now()});\ncommit;"
            )

    # -- workers ---------------------------------------------------------------------
    async def register_worker(self, worker_id: str, *, build: str, capacity: int) -> None:
        self._workers.add(worker_id)
        async with self._wlock:
            await self.db.execute(
                "insert or replace into eve_workers (id, lock_key, build, capacity, started_at)"
                " values (?, 0, ?, ?, ?)",
                (worker_id, build, capacity, _now()),
            )

    async def unregister_worker(self, worker_id: str) -> None:
        self._workers.discard(worker_id)
        async with self._wlock:
            await self.db.execute("delete from eve_workers where id = ?", (worker_id,))

    def _owner_dead(self, owner: str | None, lease_until: int | None) -> bool:
        return owner is None or owner not in self._workers or (lease_until or 0) < _now()

    # -- hot path ----------------------------------------------------------------------
    async def create(self, session_id: str, new: NewSession) -> bool:
        now = _now()
        async with self._wlock:
            cur = await self.db.execute(
                "insert or ignore into eve_sessions (id, root_id, parent_id, parent_call_id,"
                " kind, agent, schema_version, state, context, created_at, updated_at)"
                " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    session_id,
                    new.root_id or session_id,
                    new.parent_id,
                    new.parent_call_id,
                    new.kind,
                    new.agent,
                    new.schema_version,
                    _j(new.state),
                    _j(new.context),
                    now,
                    now,
                ),
            )
            return cur.rowcount == 1

    async def accept(
        self, session_id: str, delivery: Delivery, *, owner: str | None, create: NewSession | None
    ) -> AcceptResult:
        return await _uncancellable(self._accept(session_id, delivery, owner=owner, create=create))

    async def _accept(
        self, session_id: str, delivery: Delivery, *, owner: str | None, create: NewSession | None
    ) -> AcceptResult:
        now = _now()
        async with self._wlock:
            db = self.db
            try:
                await db.execute("begin immediate")
                created = False
                if create is not None:
                    cur = await db.execute(
                        "insert or ignore into eve_sessions (id, root_id, parent_id, parent_call_id,"
                        " kind, agent, schema_version, state, context, created_at, updated_at)"
                        " values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            session_id,
                            create.root_id or session_id,
                            create.parent_id,
                            create.parent_call_id,
                            create.kind,
                            create.agent,
                            create.schema_version,
                            _j(create.state),
                            _j(create.context),
                            now,
                            now,
                        ),
                    )
                    created = cur.rowcount == 1
                rows: list[sqlite3.Row] = await db.execute_fetchall(  # type: ignore[assignment]
                    "select fence, version, owner_id, lease_until, ended, inbox_seq"
                    " from eve_sessions where id = ?",
                    (session_id,),
                )
                if not rows or rows[0]["ended"]:
                    await db.execute("rollback")
                    return AcceptResult(False, created, False, 0, 0, accepted=False)
                s = rows[0]
                cur = await db.execute(
                    "insert or ignore into eve_inbox (session_id, seq, delivery_id, kind,"
                    " turn_policy, payload, auth, received_at) values (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        session_id,
                        s["inbox_seq"] + 1,
                        delivery.delivery_id,
                        delivery.kind,
                        delivery.turn_policy,
                        _j(delivery.payload),
                        _j(delivery.auth),
                        now,
                    ),
                )
                if cur.rowcount == 0:
                    await db.execute("rollback")
                    return AcceptResult(True, created, False, s["fence"], s["version"])
                fence, cur_owner = s["fence"], s["owner_id"]
                acquired = False
                lease_until = s["lease_until"]
                if owner is not None and (cur_owner is None or (lease_until or 0) < now):
                    fence, cur_owner, lease_until, acquired = (
                        fence + 1,
                        owner,
                        now + self.lease_ms,
                        True,
                    )
                await db.execute(
                    "update eve_sessions set inbox_seq = inbox_seq + 1, runnable = 1,"
                    " cancel_requested = cancel_requested or ?, fence = ?, owner_id = ?,"
                    " lease_until = ?, updated_at = ? where id = ?",
                    (delivery.kind == "cancel", fence, cur_owner, lease_until, now, session_id),
                )
                await db.execute("commit")
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    await db.execute("rollback")
                raise
        self.hub.publish("wake", session_id)
        return AcceptResult(False, created, acquired, fence, s["version"])

    async def claim(
        self, session_id: str, owner: str, agents: Sequence[str] | None = None
    ) -> Claim | None:
        now = _now()
        async with self._wlock:
            rows: list[sqlite3.Row] = await self.db.execute_fetchall(  # type: ignore[assignment]
                "select fence, version, owner_id, lease_until, ended, agent from eve_sessions"
                " where id = ?",
                (session_id,),
            )
            if not rows or rows[0]["ended"]:
                return None
            if agents is not None and rows[0]["agent"] not in agents:
                return None
            s = rows[0]
            if not self._owner_dead(s["owner_id"], s["lease_until"]):
                return None
            cur = await self.db.execute(
                "update eve_sessions set fence = fence + 1, owner_id = ?, lease_until = ?,"
                " updated_at = ? where id = ? and fence = ?",
                (owner, now + self.lease_ms, now, session_id, s["fence"]),
            )
            if cur.rowcount != 1:
                return None
            return Claim(session_id, s["fence"] + 1, s["version"])

    async def load(self, session_id: str, fence: int) -> Checkpoint | None:
        rows = await self._fetch("select * from eve_sessions where id = ?", (session_id,))
        if not rows or rows[0]["fence"] != fence:
            return None
        r = rows[0]
        hist = await self._fetch(
            "select message from eve_history where session_id = ? and epoch = ? and idx < ?"
            " order by idx",
            (session_id, r["history_epoch"], r["history_len"]),
        )
        return Checkpoint(
            session_id=session_id,
            agent=r["agent"],
            fence=r["fence"],
            version=r["version"],
            schema_version=r["schema_version"],
            state=json.loads(r["state"]),
            context=json.loads(r["context"]),
            history=[json.loads(h["message"]) for h in hist],
            history_epoch=r["history_epoch"],
            next_line=r["next_line"],
            lines_closed=bool(r["lines_closed"]),
            cancel_requested=bool(r["cancel_requested"]),
            inbox_seq=r["inbox_seq"],
            ended=bool(r["ended"]),
        )

    async def pending_inbox(self, session_id: str) -> tuple[int, list[InboxRow]]:
        seq_rows = await self._fetch(
            "select inbox_seq from eve_sessions where id = ?", (session_id,)
        )
        seq = seq_rows[0]["inbox_seq"] if seq_rows else 0
        rows = await self._fetch(
            "select seq, delivery_id, kind, payload, turn_policy, auth from eve_inbox"
            " where session_id = ? and status in ('pending', 'taken') order by seq",
            (session_id,),
        )
        return seq, [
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
        return await _uncancellable(self._commit(c))

    async def _commit(self, c: Commit) -> CommitResult | None:
        now = _now()
        async with self._wlock:
            db = self.db
            try:
                await db.execute("begin immediate")
                rows: list[sqlite3.Row] = await db.execute_fetchall(  # type: ignore[assignment]
                    "select next_line, history_epoch from eve_sessions"
                    " where id = ? and fence = ? and owner_id = ? and version = ?",
                    (c.session_id, c.fence, c.owner, c.version),
                )
                if not rows:
                    await db.execute("rollback")
                    return None
                base, epoch = rows[0]["next_line"], rows[0]["history_epoch"]
                if c.history_new_epoch is not None:
                    epoch += 1
                    await db.executemany(
                        "insert into eve_history (session_id, epoch, idx, message) values (?, ?, ?, ?)",
                        [
                            (c.session_id, epoch, i, _j(m))
                            for i, m in enumerate(c.history_new_epoch)
                        ],
                    )
                    history_len = len(c.history_new_epoch)
                else:
                    first = c.history_len - len(c.history_append)
                    await db.executemany(
                        "insert into eve_history (session_id, epoch, idx, message) values (?, ?, ?, ?)",
                        [
                            (c.session_id, epoch, first + i, _j(m))
                            for i, m in enumerate(c.history_append)
                        ],
                    )
                    history_len = c.history_len
                await db.executemany(
                    "insert into eve_lines (session_id, seq, fence, at, line) values (?, ?, ?, ?, ?)",
                    [
                        (c.session_id, base + i, c.fence, now, line)
                        for i, line in enumerate(c.lines)
                    ],
                )
                await db.executemany(
                    "insert or ignore into eve_outbox (session_id, channel, address, dedupe_key, op,"
                    " payload, next_attempt_at, created_at) values (?, ?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            c.session_id,
                            s.channel,
                            s.address,
                            s.dedupe_key,
                            s.op,
                            _j(s.payload),
                            now,
                            now,
                        )
                        for s in c.sends
                    ],
                )
                if c.consumed:
                    await db.executemany(
                        "update eve_inbox set status = 'done' where session_id = ? and delivery_id = ?",
                        [(c.session_id, d) for d in c.consumed],
                    )
                if c.taken:
                    await db.executemany(
                        "update eve_inbox set status = 'taken', taken_fence = ?"
                        " where session_id = ? and delivery_id = ? and status = 'pending'",
                        [(c.fence, c.session_id, d) for d in c.taken],
                    )
                await db.execute(
                    "update eve_sessions set state = ?, context = ?, version = version + 1,"
                    " commit_id = ?, next_line = ?, history_epoch = ?, history_len = ?,"
                    " runnable = ?, wake_at = ?, cancel_requested = ?, owner_id = ?,"
                    " lease_until = ?, ended = ?, lines_closed = ?, updated_at = ? where id = ?",
                    (
                        _j(c.state),
                        _j(c.context),
                        c.commit_id,
                        base + len(c.lines),
                        epoch,
                        history_len,
                        c.runnable,
                        c.wake_at_ms,
                        c.cancel_requested,
                        c.owner if c.keep_lease else None,
                        now + self.lease_ms if c.keep_lease else None,
                        c.ended,
                        c.lines_closed,
                        now,
                        c.session_id,
                    ),
                )
                await db.execute("commit")
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    await db.execute("rollback")
                raise
        if c.lines:
            self.hub.publish("lines", c.session_id)
        if not c.keep_lease and c.runnable:
            self.hub.publish("wake", c.session_id)
        return CommitResult(c.version + 1, base)

    async def heartbeat(self, owner: str, session_ids: Sequence[str]) -> list[LeaseState]:
        if not session_ids:
            return []
        now = _now()
        out = []
        async with self._wlock:
            for sid in session_ids:
                cur = await self.db.execute(
                    "update eve_sessions set lease_until = ? where id = ? and owner_id = ?",
                    (now + self.lease_ms, sid, owner),
                )
                if cur.rowcount == 1:
                    rows: list[sqlite3.Row] = await self.db.execute_fetchall(  # type: ignore[assignment]
                        "select fence, inbox_seq, cancel_requested from eve_sessions where id = ?",
                        (sid,),
                    )
                    r = rows[0]
                    out.append(
                        LeaseState(sid, r["fence"], r["inbox_seq"], bool(r["cancel_requested"]))
                    )
        return out

    async def release(
        self,
        session_id: str,
        fence: int,
        owner: str,
        *,
        seen_inbox_seq: int | None,
        wake_at_ms: int | None = None,
    ) -> bool | None:
        async with self._wlock:
            rows: list[sqlite3.Row] = await self.db.execute_fetchall(  # type: ignore[assignment]
                "select inbox_seq, cancel_requested from eve_sessions"
                " where id = ? and fence = ? and owner_id = ?",
                (session_id, fence, owner),
            )
            if not rows:
                return None
            runnable = (
                seen_inbox_seq is None
                or rows[0]["inbox_seq"] != seen_inbox_seq
                or bool(rows[0]["cancel_requested"])
            )
            await self.db.execute(
                "update eve_sessions set owner_id = null, lease_until = null, runnable = ?,"
                " wake_at = ?, updated_at = ? where id = ?",
                (runnable, wake_at_ms, _now(), session_id),
            )
        if runnable:
            self.hub.publish("wake", session_id)
        return runnable

    async def sweep(self, owner: str, limit: int, agents: Sequence[str] | None = None) -> list[str]:
        now = _now()
        rows = await self._fetch(
            "select id, owner_id, lease_until, agent from eve_sessions where ended = 0 and"
            " ((runnable = 1) or (wake_at <= ? and owner_id is null)) order by updated_at limit ?",
            (now, limit * 4),
        )
        return [
            r["id"]
            for r in rows
            if self._owner_dead(r["owner_id"], r["lease_until"])
            and (agents is None or r["agent"] in agents)
        ][:limit]

    async def request_cancel(self, session_id: str) -> None:
        async with self._wlock:
            await self.db.execute(
                "update eve_sessions set cancel_requested = 1 where id = ?", (session_id,)
            )

    async def info(self, session_id: str) -> SessionInfo | None:
        rows = await self._fetch(
            "select agent, next_line, lines_closed, ended, owner_id, runnable from eve_sessions"
            " where id = ?",
            (session_id,),
        )
        if not rows:
            return None
        r = rows[0]
        return SessionInfo(
            session_id,
            r["agent"],
            r["next_line"],
            bool(r["lines_closed"]),
            bool(r["ended"]),
            r["owner_id"],
            bool(r["runnable"]),
        )

    async def append_progress(
        self, session_id: str, fence: int, owner: str, lines: Sequence[str]
    ) -> int | None:
        return await _uncancellable(self._append_progress(session_id, fence, owner, lines))

    async def _append_progress(
        self, session_id: str, fence: int, owner: str, lines: Sequence[str]
    ) -> int | None:
        now = _now()
        async with self._wlock:
            db = self.db
            try:
                await db.execute("begin immediate")
                rows: list[sqlite3.Row] = await db.execute_fetchall(  # type: ignore[assignment]
                    "select next_line from eve_sessions where id = ? and fence = ? and owner_id = ?",
                    (session_id, fence, owner),
                )
                if not rows:
                    await db.execute("rollback")
                    return None
                base = rows[0]["next_line"]
                await db.executemany(
                    "insert into eve_lines (session_id, seq, fence, at, line) values (?, ?, ?, ?, ?)",
                    [(session_id, base + i, fence, now, line) for i, line in enumerate(lines)],
                )
                await db.execute(
                    "update eve_sessions set next_line = ? where id = ?",
                    (base + len(lines), session_id),
                )
                await db.execute("commit")
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    await db.execute("rollback")
                raise
        self.hub.publish("lines", session_id)
        return int(base)

    async def read_lines(self, session_id: str, start: int, limit: int) -> list[tuple[int, str]]:
        rows = await self._fetch(
            "select seq, line from eve_lines where session_id = ? and seq >= ? order by seq limit ?",
            (session_id, start, limit),
        )
        return [(r["seq"], r["line"]) for r in rows]

    async def claim_outbox(self, owner: str, limit: int) -> list[OutboxRow]:
        now = _now()
        async with self._wlock:
            rows: list[sqlite3.Row] = await self.db.execute_fetchall(  # type: ignore[assignment]
                "select id, session_id, channel, address, dedupe_key, op, payload, attempts"
                " from eve_outbox where status in ('pending', 'sending') and next_attempt_at <= ?"
                " and (locked_until is null or locked_until < ?) order by id limit ?",
                (now, now, limit),
            )
            for r in rows:
                await self.db.execute(
                    "update eve_outbox set status = 'sending', locked_by = ?, locked_until = ?,"
                    " attempts = attempts + 1 where id = ?",
                    (owner, now + 30_000, r["id"]),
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
                r["attempts"] + 1,
            )
            for r in rows
        ]

    async def settle_outbox(
        self, row_id: int, *, ok: bool, provider_id: str | None = None, error: str | None = None
    ) -> None:
        now = _now()
        async with self._wlock:
            if ok:
                await self.db.execute(
                    "update eve_outbox set status = 'sent', sent_at = ?, provider_id = ?,"
                    " locked_by = null, locked_until = null where id = ?",
                    (now, provider_id, row_id),
                )
            else:
                rows: list[sqlite3.Row] = await self.db.execute_fetchall(  # type: ignore[assignment]
                    "select attempts from eve_outbox where id = ?", (row_id,)
                )
                attempts = rows[0]["attempts"] if rows else 0
                await self.db.execute(
                    "update eve_outbox set last_error = ?, locked_by = null, locked_until = null,"
                    " status = ?, next_attempt_at = ? where id = ?",
                    (
                        error,
                        "dead" if attempts >= 8 else "pending",
                        now + min(300, 2**attempts) * 1000,
                        row_id,
                    ),
                )


async def _uncancellable(coro: Coroutine[Any, Any, _T]) -> _T:
    """Run a write transaction to its end even if the caller is cancelled.

    aiosqlite runs each statement in its thread whatever happens to the
    awaiting task, so a cancel between `BEGIN` and `COMMIT` would leave the one
    connection inside an open transaction and wedge every later write. The
    caller still sees the cancel, after the transaction committed or rolled
    back.
    """
    task = asyncio.ensure_future(coro)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        with contextlib.suppress(BaseException):
            await task
        raise
