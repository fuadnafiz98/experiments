"""The actor: accepts deliveries, claims sessions, drives them, keeps leases.

Port of the shape of eve's fenced host (`hosts/fenced/fenced-actor.ts`) onto
the SQL store. docs/design/actor-runtime.md describes it in full. In short:

- **Accept and claim** are one store call. If it claimed, this process
  drives the session in a task of its own; the HTTP route has already
  answered.
- **Drive** runs eve's core step (`execution/core/core_step.py`) slice by
  slice (`actor/slice.py`) until the session parks or goes idle,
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
from collections.abc import Callable, Mapping, Sequence
from typing import Any, cast

from eve_python import failpoints
from eve_python.actor.slice import (
    DEFAULT_MAX_STEPS_PER_SLICE,
    SCHEMA_VERSION,
    SlicePlan,
    active_turn_id,
    can_admit_during_active_turn,
    harness_session,
    history_change,
    is_ended,
    new_state,
    plan_slice,
    step_input,
    stored_state,
    turn_steps_after,
)
from eve_python.agent.spec import Agent
from eve_python.bus.memory import MemoryBus
from eve_python.embed.core_agent import CoreAgent, create_core_agent
from eve_python.execution.core.core_step import run_core_step
from eve_python.execution.model_port.semantic_errors import register_semantic_error_rules
from eve_python.execution.model_port.semantic_errors.rules.sandbox import SANDBOX_RULES
from eve_python.execution.tool_port.call_executor import running_step_checkpoint
from eve_python.harness.publication import events_of
from eve_python.protocol.lines import lines_of
from eve_python.shared.abort import AbortController
from eve_python.store.port import Commit, Delivery, InboxRow, LeaseLost, NewSession, Store
from eve_python.tools.ai_python import harness_tool_definitions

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
    #: Set when new input or a cancel arrived for this session.
    interrupt: asyncio.Event = dataclasses.field(default_factory=asyncio.Event)
    cancel: asyncio.Event = dataclasses.field(default_factory=asyncio.Event)
    inbox_seq: int = -1
    lost: bool = False


def _merge_progress(queue: list[dict[str, Any]], record: dict[str, Any]) -> None:
    """Append a progress record, merging it into an adjacent delta of the same part."""
    prev = queue[-1] if queue else None
    if (
        prev is not None
        and "progress" in prev
        and record.get("type") == "content.delta"
        and prev["progress"].get("type") == "content.delta"
        and prev["progress"].get("scope") == record.get("scope")
        and prev["progress"]["data"].get("partId") == record["data"].get("partId")
        and "kind" not in record["data"]
        and isinstance(prev["progress"]["data"].get("delta"), str)
        and isinstance(record["data"].get("delta"), str)
    ):
        data = prev["progress"]["data"]
        prev["progress"] = {
            **prev["progress"],
            "data": {**data, "delta": data["delta"] + record["data"]["delta"]},
        }
        return
    queue.append({"progress": record})


class _SliceHost:
    """The writes of one driven session: eve's fenced-actor ``commit`` and ``onEvent``.

    Lines are kept in publication order. Commits (facts) are written with the next fenced
    commit; progress is written within ``progress_flush_s`` through ``append_progress``,
    unless facts are waiting, in which case it waits for them and an opening checkpoint is
    scheduled, as eve's ``createOpeningCheckpointScheduler`` does.
    """

    def __init__(self, actor: Actor, d: _Driving, cp: Any) -> None:
        self.actor = actor
        self.d = d
        self.version: int = cp.version
        self.history: list[Any] = list(cp.history)
        self.lines_committed: int = cp.next_line
        self.queue: list[dict[str, Any]] = []
        self.consumed: list[str] = []
        self.stored: dict[str, Any] = dict(cp.state)
        self._lock = asyncio.Lock()
        self._flusher: asyncio.Task[None] | None = None
        self._opening: asyncio.Task[None] | None = None
        self._open = False
        #: The turn the running slice started, from its published facts.
        self.live_turn_id: str | None = None

    # -- publications ------------------------------------------------------------------------
    def on_event(self, publication: Any, _messages: Any = None) -> None:
        if not self._open:
            return
        if isinstance(publication, list):
            at = _now_iso()
            for line in cast(list[dict[str, Any]], lines_of(events_of(publication), at)):
                if "facts" in line:
                    for fact in line["facts"]:
                        if fact.get("type") == "turn.started":
                            self.live_turn_id = fact["data"].get("turnId")
                    self.queue.append({"at": line["at"], "facts": list(line["facts"])})
                else:
                    _merge_progress(self.queue, line["progress"])
            return
        record = dict(publication)
        self.actor.bus.publish(self.d.session_id, {"progress": record})
        _merge_progress(self.queue, record)
        if any("facts" in entry for entry in self.queue) or self._lock.locked():
            opener = running_step_checkpoint()
            if opener is not None and self._opening is None:
                self._opening = asyncio.get_running_loop().create_task(self._open_soon(opener))
            return
        if self._flusher is None:
            self._flusher = asyncio.get_running_loop().create_task(self._flush_later())

    async def _open_soon(self, opener: Any) -> None:
        try:
            await asyncio.sleep(0)
            if self._open and any("progress" in entry for entry in self.queue):
                await opener()
        except LeaseLost:
            pass
        except Exception:
            log.warning("an opening checkpoint failed for %s", self.d.session_id, exc_info=True)
        finally:
            self._opening = None

    async def _flush_later(self) -> None:
        await asyncio.sleep(self.actor.progress_flush_s)
        async with self._lock:
            if self._flusher is asyncio.current_task():
                self._flusher = None
            if not self.queue or any("facts" in entry for entry in self.queue):
                return
            lines = [_encode(entry) for entry in self.queue]
            self.queue.clear()
            if self.d.lost:
                return
            base = await self.actor.store.append_progress(
                self.d.session_id, self.d.fence, self.actor.worker_id, lines
            )
            if base is None:
                self.d.lost = True
                return
            self.lines_committed += len(lines)

    # -- commits -----------------------------------------------------------------------------
    async def commit(
        self,
        snapshot: Mapping[str, Any],
        *,
        turn_steps: Mapping[str, Any] | None,
        runnable: bool,
        wake_at_ms: int | None = None,
    ) -> None:
        async with self._lock:
            if self.d.lost:
                raise LeaseLost(self.d.session_id)
            session = snapshot["session"]
            ended = is_ended(session)
            entries, self.queue = self.queue, []
            encoded = [_encode(entry) for entry in entries]
            append, new_epoch = history_change(self.history, session["history"])
            state = stored_state(session, turn_steps=turn_steps, runnable=runnable and not ended)
            consumed, self.consumed = self.consumed, []
            failpoints.hit("commit.before")
            res = await self.actor.store.commit(
                Commit(
                    session_id=self.d.session_id,
                    fence=self.d.fence,
                    owner=self.actor.worker_id,
                    version=self.version,
                    state=state,
                    context=dict(snapshot.get("serializedContext") or {}),
                    lines=encoded,
                    history_append=append,
                    history_len=len(self.history) + len(append),
                    history_new_epoch=new_epoch,
                    consumed=consumed,
                    runnable=runnable and not ended,
                    wake_at_ms=None if ended else wake_at_ms,
                    keep_lease=True,
                    ended=ended,
                    lines_closed=ended,
                    commit_id=uuid.uuid4().hex,
                )
            )
            if res is None:
                self.d.lost = True
                raise LeaseLost(self.d.session_id)
            failpoints.hit("commit.after")
            self.version = res.version
            self.lines_committed += len(encoded)
            self.history = list(session["history"])
            self.stored = state

    async def close(self) -> None:
        self._open = False
        for task in (self._flusher, self._opening):
            if task is not None and task is not asyncio.current_task():
                task.cancel()
        await asyncio.gather(
            *(t for t in (self._flusher, self._opening) if t is not None),
            return_exceptions=True,
        )
        self._flusher = self._opening = None


def _encode(entry: Mapping[str, Any]) -> str:
    return json.dumps(entry, separators=(",", ":"))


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
        max_steps_per_slice: int = DEFAULT_MAX_STEPS_PER_SLICE,
    ) -> None:
        self.store = store
        self.agents = {agents.name: agents} if isinstance(agents, Agent) else dict(agents)
        self.cores = {name: core_agent_of(a) for name, a in self.agents.items()}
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
        #: Model steps one core slice may run before it commits (eve's ``maxStepsPerSlice``).
        self.max_steps_per_slice = max_steps_per_slice
        self.driving: dict[str, _Driving] = {}
        self._bg: list[asyncio.Task[None]] = []
        self._stopping = False
        #: Called after each finished drive (tests, metrics).
        self.on_idle: Callable[[str], None] | None = None

    # -- lifecycle ------------------------------------------------------------------
    async def start(self) -> None:
        _register_host_rules()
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
            NewSession(agent=name, state=new_state(session_id), schema_version=SCHEMA_VERSION)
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
            NewSession(agent=name, state=new_state(session_id), schema_version=SCHEMA_VERSION),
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
        """Run core slices until the session parks or goes idle. True if it must be claimed
        again (input arrived while it was being released)."""
        cp = await self.store.load(d.session_id, d.fence)
        if cp is None:
            raise LeaseLost(d.session_id)
        core = self.cores[cp.agent]
        spec = self.agents[cp.agent]
        host = _SliceHost(self, d, cp)
        session: dict[str, Any] = harness_session(d.session_id, cp.state, cp.history)
        context: dict[str, Any] | None = cp.context or None
        try:
            while True:
                d.interrupt.clear()
                seq, rows = await self.store.pending_inbox(d.session_id)
                d.inbox_seq = seq
                plan = plan_slice(session, host.stored, rows, max_steps_per_turn=spec.max_steps)
                host.consumed = list(plan.consumed)
                host.live_turn_id = None
                abort, steering = AbortController(), AbortController()
                watcher = asyncio.create_task(
                    self._watch(
                        d, host, session, plan, {r.delivery_id for r in rows}, abort, steering
                    )
                )
                turn_steps = host.stored.get("turnSteps")

                async def checkpoint(snapshot: Mapping[str, Any], steps: Any = turn_steps) -> None:
                    await host.commit(snapshot, turn_steps=steps, runnable=True)

                host._open = True
                try:
                    result = await run_core_step(
                        abort_signal=abort.signal,
                        agent=core.agent,
                        capabilities={"requestInput": True},
                        checkpoint=checkpoint,
                        control=plan.control,
                        input=None if plan.taken is None else cast(Any, step_input(plan.taken)),
                        max_steps=self.max_steps_per_slice,
                        on_event=host.on_event,
                        resolve_model=core.resolve_model,
                        serialized_context=context,
                        session=session,  # type: ignore[arg-type]
                        steering_signal=steering.signal,
                        stop=plan.stop,
                        tools=core.tools,
                    )
                finally:
                    host._open = False
                    watcher.cancel()
                    await asyncio.gather(watcher, return_exceptions=True)
                if d.lost:
                    raise LeaseLost(d.session_id)
                session = dict(result["session"])
                context = dict(result["serializedContext"] or {})
                outcome = result["outcome"]
                wakes = [
                    w
                    for w in (outcome.get("wakeAt"), result.get("idleWakeAt"))
                    if isinstance(w, int | float)
                ]
                wake_at = int(min(wakes)) if wakes else None
                runnable = outcome["kind"] == "continue"
                await host.commit(
                    result,
                    turn_steps=turn_steps_after(plan, session, result["stepsRun"]),
                    runnable=runnable,
                    wake_at_ms=wake_at,
                )
                if runnable or (not is_ended(session) and _has_deliverable(session, rows, plan)):
                    continue
                still = await self.store.release(
                    d.session_id, d.fence, self.worker_id, seen_inbox_seq=seq, wake_at_ms=wake_at
                )
                if still is None:
                    raise LeaseLost(d.session_id)
                return bool(still)
        finally:
            await host.close()

    async def _watch(
        self,
        d: _Driving,
        host: _SliceHost,
        session: Mapping[str, Any],
        plan: SlicePlan,
        known: set[str],
        abort: AbortController,
        steering: AbortController,
    ) -> None:
        """Stop the running slice for input that arrives while it runs.

        A cancel for the active turn aborts the slice (the turn settles cancelled); input the
        active turn can admit, or a control, steers it: the slice ends at its next boundary
        and the next slice takes the input (eve's ``local.slice`` and ``local.steering``).
        """
        while True:
            await d.interrupt.wait()
            d.interrupt.clear()
            if d.lost:
                abort.abort(LeaseLost(d.session_id))
                return
            _, rows = await self.store.pending_inbox(d.session_id)
            fresh = [r for r in rows if r.delivery_id not in known]
            known.update(r.delivery_id for r in fresh)
            turn_id = plan.turn_id or host.live_turn_id
            if any(
                r.kind == "cancel" and r.payload.get("turnId") in (None, turn_id) for r in fresh
            ):
                abort.abort()
                return
            if any(r.kind == "control" for r in fresh) or (
                turn_id is not None and any(can_admit_during_active_turn(session, r) for r in fresh)
            ):
                steering.abort()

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


def _has_deliverable(session: Mapping[str, Any], rows: Sequence[InboxRow], plan: SlicePlan) -> bool:
    """``computeCommitTransition``'s ``hasDeliverablePending`` over rows this slice left."""
    rest = [r for r in rows if r.delivery_id not in plan.consumed]
    if any(r.kind in ("cancel", "control") for r in rest):
        return True
    if active_turn_id(session) is None:
        return any(r.kind in ("message", "answers") for r in rest)
    return any(can_admit_during_active_turn(session, r) for r in rest)


_host_rules_registered = False


def _register_host_rules() -> None:
    """The semantic error rules of this host (eve's ``register-eve-host``). eve-python uses no
    AI Gateway or Vercel Workflow, so only the sandbox rules apply."""
    global _host_rules_registered
    if not _host_rules_registered:
        register_semantic_error_rules(SANDBOX_RULES)
        _host_rules_registered = True


def core_agent_of(agent: Agent) -> CoreAgent:
    """The core agent (eve's ``createCoreAgent``) for an authored agent."""

    async def resolve_model(_reference: Mapping[str, Any]) -> Any:
        return agent.resolve_model()

    return create_core_agent(
        model=agent.model_id or "model",
        resolve_model=resolve_model,
        id=agent.name,
        name=agent.name,
        instructions=agent.instructions or None,
        tools=harness_tool_definitions(agent.tools, idempotent=agent.idempotent),
    )


__all__ = ["Actor", "core_agent_of", "encode_line"]
