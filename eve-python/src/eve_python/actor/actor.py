"""The actor: accepts deliveries, claims sessions, drives them, keeps leases.

Port of the shape of eve's fenced host (`hosts/fenced/fenced-actor.ts`) onto
the SQL store. docs/design/actor-runtime.md describes it in full. In short:

- **Accept and claim** are one store call. If it claimed, this process
  drives the session in a task of its own; the HTTP route has already
  answered.
- **Drive** loops `engine.step` until the session parks or goes idle,
  then releases the lease in one statement that keeps the session runnable
  if input arrived meanwhile.
- **Lease keeper**: one heartbeat statement per worker every `lease_s / 3`.
  A session missing from its result was lost: its driver is cancelled and
  writes nothing more (every write is fenced anyway). New input and cancel
  requests seen on the heartbeat wake the driver; that is the cross-node
  fallback when a notification is lost.
- **Sweeper**: every `sweep_s`, and on every `wake` notification, claims
  sessions that need a driver: runnable and free, timer due, or owned by a
  dead worker.

Not yet here (roadmap 2.x): the lease keeper in its own thread, the
watchdog, graceful handover on SIGTERM, back-pressure beyond `capacity`.
"""

from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import json
import logging
import time
import uuid
from collections.abc import Callable, Sequence
from typing import Any

from eve_python import failpoints
from eve_python.agent.spec import Agent
from eve_python.bus.memory import MemoryBus
from eve_python.engine.core import SCHEMA_VERSION, Engine, Input, LeaseLost, Session
from eve_python.store.port import Commit, Delivery, NewSession, Store

log = logging.getLogger(__name__)


def _now_iso() -> str:
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t * 1000) % 1000:03d}Z"


def encode_line(facts: Sequence[dict[str, Any]]) -> str:
    return json.dumps({"at": _now_iso(), "facts": list(facts)}, separators=(",", ":"))


@dataclasses.dataclass
class _Driving:
    session_id: str
    fence: int
    task: asyncio.Task[None] | None = None
    interrupt: asyncio.Event = dataclasses.field(default_factory=asyncio.Event)
    cancel: asyncio.Event = dataclasses.field(default_factory=asyncio.Event)
    inbox_seq: int = -1
    lost: bool = False


class _StepHost:
    """What the engine sees of the actor for one session (`engine.core.Host`)."""

    def __init__(
        self,
        actor: Actor,
        d: _Driving,
        session: Session,
        version: int,
        next_line: int,
        history_len: int,
    ) -> None:
        self.actor = actor
        self.d = d
        self.session = session
        self.version = version
        self.lines_committed = next_line
        self.history_len = history_len
        self.interrupt = d.interrupt
        self.cancel = d.cancel
        self._lock = asyncio.Lock()
        self._progress: list[dict[str, Any]] = []
        self._flusher: asyncio.Task[None] | None = None

    async def _flush_locked(self) -> None:
        """Store buffered progress as lines; adjacent deltas of one part are
        merged into one record. Called with the lock held."""
        if not self._progress:
            return
        merged: list[dict[str, Any]] = []
        for rec in self._progress:
            prev = merged[-1] if merged else None
            if (
                prev is not None
                and rec.get("type") == "content.delta"
                and prev.get("type") == "content.delta"
                and prev.get("scope") == rec.get("scope")
                and prev["data"]["partId"] == rec["data"]["partId"]
                and "kind" not in rec["data"]
            ):
                delta = prev["data"]["delta"] + rec["data"]["delta"]
                prev["data"] = {**prev["data"], "delta": delta}
            else:
                merged.append({**rec, "data": dict(rec["data"])})
        self._progress.clear()
        if self.d.lost:
            raise LeaseLost(self.d.session_id)
        lines = [json.dumps({"progress": r}, separators=(",", ":")) for r in merged]
        base = await self.actor.store.append_progress(
            self.d.session_id, self.d.fence, self.actor.worker_id, lines
        )
        if base is None:
            self.d.lost = True
            raise LeaseLost(self.d.session_id)
        self.lines_committed += len(lines)

    async def _flush_later(self) -> None:
        await asyncio.sleep(self.actor.progress_flush_s)
        async with self._lock:
            if self._flusher is asyncio.current_task():
                self._flusher = None
            with contextlib.suppress(LeaseLost):
                await self._flush_locked()

    async def close(self) -> None:
        flusher, self._flusher = self._flusher, None
        if flusher is not None:
            flusher.cancel()
            await asyncio.gather(flusher, return_exceptions=True)
        self._progress.clear()

    async def commit(
        self,
        lines: Sequence[Sequence[dict[str, Any]]],
        *,
        history_append: Sequence[dict[str, Any]] = (),
        consumed: Sequence[str] = (),
        taken: Sequence[str] = (),
    ) -> None:
        # One committer per session: concurrent tool results queue here.
        async with self._lock:
            await self._flush_locked()
            encoded = [encode_line(f) for f in lines if f]
            failpoints.hit("commit.before")
            res = await self.actor.store.commit(
                Commit(
                    session_id=self.d.session_id,
                    fence=self.d.fence,
                    owner=self.actor.worker_id,
                    version=self.version,
                    state=self.session.state,
                    context={},
                    lines=encoded,
                    history_append=list(history_append),
                    history_len=self.history_len + len(history_append),
                    consumed=list(consumed),
                    taken=list(taken),
                    runnable=True,
                    keep_lease=True,
                    commit_id=uuid.uuid4().hex,
                )
            )
            if res is None:
                self.d.lost = True
                raise LeaseLost(self.d.session_id)
            failpoints.hit("commit.after")
            self.version = res.version
            self.lines_committed += len(encoded)
            self.history_len += len(history_append)
            self.session.history.extend(history_append)

    def progress(self, record: dict[str, Any]) -> None:
        """Buffer a progress record; it is stored within `progress_flush_s`,
        or before the next commit, whichever comes first."""
        rec = record.get("progress", record)
        self._progress.append(rec)
        self.actor.bus.publish(self.d.session_id, record)
        if self._flusher is None:
            self._flusher = asyncio.get_running_loop().create_task(self._flush_later())


class Actor:
    def __init__(
        self,
        store: Store,
        agents: dict[str, Agent] | Agent,
        *,
        bus: MemoryBus | None = None,
        worker_id: str | None = None,
        capacity: int = 1000,
        sweep_s: float = 0.25,
        build: str = "dev",
        retry_s: float = 5.0,
        progress_flush_s: float = 0.03,
    ) -> None:
        self.store = store
        self.agents = {agents.name: agents} if isinstance(agents, Agent) else dict(agents)
        self.engines = {name: Engine(a) for name, a in self.agents.items()}
        self.bus = bus or MemoryBus()
        self.worker_id = worker_id or f"w_{uuid.uuid4().hex[:10]}"
        self.capacity = capacity
        self.sweep_s = sweep_s
        self.build = build
        self.retry_s = retry_s
        #: Consecutive failed drives per session, for the retry backoff.
        self._failures: dict[str, int] = {}
        #: How long token progress may wait before it is stored as a line.
        self.progress_flush_s = progress_flush_s
        self.driving: dict[str, _Driving] = {}
        self._bg: list[asyncio.Task[None]] = []
        self._stopping = False
        #: Called after each finished drive (tests, metrics).
        self.on_idle: Callable[[str], None] | None = None

    # -- lifecycle ------------------------------------------------------------------
    async def start(self) -> None:
        await self.store.register_worker(self.worker_id, build=self.build, capacity=self.capacity)
        self._bg = [
            asyncio.create_task(self._lease_keeper(), name="eve-lease-keeper"),
            asyncio.create_task(self._sweeper(), name="eve-sweeper"),
            asyncio.create_task(self._wake_listener(), name="eve-wake"),
        ]

    async def stop(self) -> None:
        """Stop driving. Sessions are released runnable, so another worker continues them."""
        self._stopping = True
        for t in self._bg:
            t.cancel()
        await asyncio.gather(*self._bg, return_exceptions=True)
        for d in list(self.driving.values()):
            if d.task is not None:
                d.task.cancel()
        await asyncio.gather(
            *(d.task for d in self.driving.values() if d.task), return_exceptions=True
        )
        await self.store.unregister_worker(self.worker_id)

    # -- accept -----------------------------------------------------------------------
    async def accept(
        self, session_id: str, delivery: Delivery, *, agent: str | None = None, create: bool = True
    ) -> dict[str, Any]:
        name = agent or next(iter(self.agents))
        new = (
            NewSession(agent=name, state=Session.new_state(), schema_version=SCHEMA_VERSION)
            if create
            else None
        )
        local = self.driving.get(session_id)
        owner = (
            None
            if (self._stopping or len(self.driving) >= self.capacity or local)
            else self.worker_id
        )
        res = await self.store.accept(session_id, delivery, owner=owner, create=new)
        if not res.accepted:
            return {"accepted": False}
        if res.acquired:
            self._spawn(session_id, res.fence)
        elif local is not None and not res.duplicate:
            local.interrupt.set()
            if delivery.kind == "cancel":
                local.cancel.set()
        return {"accepted": True, "duplicate": res.duplicate, "created": res.created}

    async def create(self, session_id: str, agent: str | None = None) -> bool:
        """Create an idle session with no input (eve's message-free create)."""
        name = agent or next(iter(self.agents))
        return await self.store.create(
            session_id,
            NewSession(agent=name, state=Session.new_state(), schema_version=SCHEMA_VERSION),
        )

    # -- driving ------------------------------------------------------------------------
    def _spawn(self, session_id: str, fence: int) -> None:
        d = _Driving(session_id, fence)
        self.driving[session_id] = d
        d.task = asyncio.create_task(self._drive(d), name=f"eve-drive-{session_id}")

    async def _try_claim(self, session_id: str) -> None:
        if session_id in self.driving or self._stopping or len(self.driving) >= self.capacity:
            return
        c = await self.store.claim(session_id, self.worker_id, list(self.agents))
        if c is not None and session_id not in self.driving:
            self._spawn(session_id, c.fence)

    async def _drive(self, d: _Driving) -> None:
        failpoints.hit("drive.start")
        try:
            while True:
                again = await self._drive_once(d)
                self._failures.pop(d.session_id, None)
                if not again:
                    return
                c = await self.store.claim(d.session_id, self.worker_id, list(self.agents))
                if c is None:
                    return
                d.fence = c.fence
                d.lost = False
        except LeaseLost:
            log.info("lease lost for %s", d.session_id)
        except asyncio.CancelledError:
            # Shutdown: hand the session to the next worker at its next step.
            with contextlib.suppress(Exception):
                await asyncio.shield(
                    self.store.release(d.session_id, d.fence, self.worker_id, seen_inbox_seq=None)
                )
            raise
        except Exception:
            # Back off exponentially: the session wakes again later, not in a hot loop.
            n = self._failures.get(d.session_id, 0)
            self._failures[d.session_id] = n + 1
            delay = min(self.retry_s * 2**n, 300.0)
            log.exception("driving %s failed (%d); retrying in %.1fs", d.session_id, n + 1, delay)
            with contextlib.suppress(Exception):
                await self.store.release(
                    d.session_id,
                    d.fence,
                    self.worker_id,
                    seen_inbox_seq=d.inbox_seq,
                    wake_at_ms=int((time.time() + delay) * 1000),
                )
        finally:
            if self.driving.get(d.session_id) is d:
                del self.driving[d.session_id]
            if self.on_idle is not None:
                self.on_idle(d.session_id)

    async def _drive_once(self, d: _Driving) -> bool:
        """Drive until the session parks or goes idle. True if it must be claimed again."""
        cp = await self.store.load(d.session_id, d.fence)
        if cp is None:
            raise LeaseLost(d.session_id)
        engine = self.engines[cp.agent]
        session = Session(d.session_id, cp.state, cp.history)
        host = _StepHost(self, d, session, cp.version, cp.next_line, len(cp.history))
        if cp.cancel_requested:
            d.cancel.set()
        try:
            while True:
                d.interrupt.clear()
                seq, rows = await self.store.pending_inbox(d.session_id)
                d.inbox_seq = seq
                inputs = [
                    Input(
                        r.delivery_id,
                        r.kind,
                        r.payload,
                        r.turn_policy,
                        admitted=_admitted(session.state, r.delivery_id),
                    )
                    for r in rows
                ]
                # The cancel flag only says "look at the inbox": it is set while a
                # cancel row is pending and cleared once the inbox shows none.
                if any(i.kind == "cancel" and not i.admitted for i in inputs):
                    d.cancel.set()
                else:
                    d.cancel.clear()
                outcome = await engine.step(session, inputs, host)
                if any(i.kind == "cancel" for i in inputs):
                    # Every commit writes cancel_requested = false; the cancel row is now consumed.
                    d.cancel.clear()
                if outcome == "continue":
                    continue
                if outcome in ("park", "idle", "ended"):
                    still = await self.store.release(
                        d.session_id, d.fence, self.worker_id, seen_inbox_seq=seq
                    )
                    if still is None:
                        raise LeaseLost(d.session_id)
                    return bool(still)
        finally:
            await host.close()

    # -- background loops ------------------------------------------------------------------
    async def _lease_keeper(self) -> None:
        period = self.store.lease_s / 3
        while True:
            await asyncio.sleep(period)
            ids = list(self.driving)
            if not ids:
                continue
            try:
                states = {s.session_id: s for s in await self.store.heartbeat(self.worker_id, ids)}
            except Exception:
                log.exception("heartbeat failed")
                continue
            for sid in ids:
                d = self.driving.get(sid)
                if d is None:
                    continue
                st = states.get(sid)
                if st is None or st.fence != d.fence:
                    d.lost = True
                    if d.task is not None:
                        d.task.cancel()
                    continue
                if d.inbox_seq >= 0 and st.inbox_seq != d.inbox_seq:
                    d.interrupt.set()
                if st.cancel_requested:
                    d.cancel.set()
                    d.interrupt.set()

    async def _sweeper(self) -> None:
        while True:
            await asyncio.sleep(self.sweep_s)
            free = self.capacity - len(self.driving)
            if free <= 0:
                continue
            try:
                for sid in await self.store.sweep(self.worker_id, free, list(self.agents)):
                    await self._try_claim(sid)
            except Exception:
                log.exception("sweep failed")

    async def _wake_listener(self) -> None:
        with contextlib.closing(self.store.hub.subscribe("wake")) as sub:
            async for sid in sub:
                d = self.driving.get(sid)
                if d is not None:
                    d.interrupt.set()
                    continue
                try:
                    await self._try_claim(sid)
                except Exception:
                    log.exception("claim on wake failed")


def _admitted(state: dict[str, Any], delivery_id: str) -> bool:
    if any(q["id"] == delivery_id for q in state.get("queue", [])):
        return True
    turn = state.get("turn")
    return bool(turn and delivery_id in turn.get("deliveries", []))


__all__ = ["Actor", "encode_line"]
