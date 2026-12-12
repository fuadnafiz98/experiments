"""The turn engine: one step of a session at a time.

**Phase-1 slice.** This is a compact engine that keeps eve's semantics for
the paths it covers: turns, model steps, tool calls with approvals,
steering, queued messages, cancel, and crash repair. It emits eve's stream
v27 facts. Roadmap items 1.1 to 1.3 and 1.9 replace it with a port of eve's
kernel and session machine (`kernel/`, `harness/session-machine/`,
`execution/core/core-step.ts`); the boundary below (`Session`, `Host`,
`Outcome`) stays.

The engine imports no store, bus or HTTP. The actor gives it a `Host`:

- `commit(...)` is a fenced write of the facts and history produced so far.
  It raises `LeaseLost` (re-exported from here) when the lease is gone.
- `progress(record)` publishes a lossy progress record (a delta).
- `interrupt` is set when new input or a cancel arrived for this session.

Rules kept from plan v4 (section 5 and docs/design/crash-matrix.md):

- A step with tools is two commits: the model reply together with the
  `call.started` start records, then the results. A tool body runs only
  after its start record is committed.
- A call found started but unsettled after a crash has an unknown outcome.
  An idempotent tool runs again; any other settles `failed` with the
  `outcome-unknown` code and the model is told so.
- A model call is at least once: nothing about it is committed until it
  finishes, so a crash mid-call reruns it.
- Steering: new input stops the model call only before output starts;
  once output streams, the input is taken at the next step boundary.
- Cancel stops the model call at once and keeps what streamed as an
  interrupted part.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
import time
from collections.abc import Sequence
from typing import Any, Literal, Protocol

import ai
import pydantic
from ai.types import events as ev
from ai.types import messages as messages_

from eve_python import failpoints
from eve_python.agent.spec import Agent

SCHEMA_VERSION = 1

Outcome = Literal["continue", "park", "idle", "ended"]


class LeaseLost(Exception):
    """Raised by `Host.commit` when the driver no longer holds the session."""


@dataclasses.dataclass(frozen=True, slots=True)
class Input:
    """One inbox row as the engine sees it."""

    delivery_id: str
    kind: str
    payload: dict[str, Any]
    turn_policy: str | None
    #: True when an earlier commit already admitted it (status 'taken').
    admitted: bool


@dataclasses.dataclass
class Session:
    session_id: str
    state: dict[str, Any]
    history: list[dict[str, Any]]

    @classmethod
    def new_state(cls) -> dict[str, Any]:
        return {
            "v": SCHEMA_VERSION,
            "started": False,
            "n": {},
            "latest_turn": None,
            "turn": None,
            "queue": [],
        }


class Host(Protocol):
    interrupt: asyncio.Event
    cancel: asyncio.Event

    async def commit(
        self,
        lines: Sequence[Sequence[dict[str, Any]]],
        *,
        history_append: Sequence[dict[str, Any]] = (),
        consumed: Sequence[str] = (),
        taken: Sequence[str] = (),
    ) -> None: ...

    def progress(self, record: dict[str, Any]) -> None: ...


def _now_iso() -> str:
    t = time.time()
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(t)) + f".{int(t * 1000) % 1000:03d}Z"


def fact(type_: str, data: dict[str, Any], scope: dict[str, str] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"type": type_, "data": {k: v for k, v in data.items() if v is not None}}
    if scope:
        out["scope"] = scope
    return out


def _err(code: str, message: str, name: str | None = None) -> dict[str, Any]:
    e = {"code": code, "message": message}
    if name:
        e["name"] = name
    return e


class Engine:
    """Runs one step of a session per `step()` call."""

    def __init__(self, agent: Agent) -> None:
        self.agent = agent

    # -- ids ---------------------------------------------------------------------
    @staticmethod
    def _id(state: dict[str, Any], kind: str) -> str:
        n = state["n"].get(kind, 0)
        state["n"][kind] = n + 1
        return f"{kind}_{n}"

    # -- the step --------------------------------------------------------------------
    async def step(self, s: Session, inputs: Sequence[Input], host: Host) -> Outcome:
        st = s.state
        line: list[dict[str, Any]] = []
        consumed: list[str] = []
        taken: list[str] = []
        history_append: list[dict[str, Any]] = []

        if not st["started"]:
            st["started"] = True
            line.append(fact("session.started", {}))

        cancel_turn: str | bool = False
        for inp in inputs:
            if inp.admitted:
                continue
            if inp.kind == "message":
                line.append(
                    fact(
                        "delivery.admitted",
                        {"deliveryId": inp.delivery_id, "source": {"channel": "http"}},
                    )
                )
                st["queue"].append(
                    {
                        "id": inp.delivery_id,
                        "parts": _parts(inp.payload),
                        "policy": inp.turn_policy or "steer",
                    }
                )
                taken.append(inp.delivery_id)
            elif inp.kind == "cancel":
                line.append(
                    fact(
                        "delivery.admitted",
                        {"deliveryId": inp.delivery_id, "source": {"control": "cancel"}},
                    )
                )
                consumed.append(inp.delivery_id)
                guard = inp.payload.get("turnId") if isinstance(inp.payload, dict) else None
                current = st["turn"]
                if current is not None and not cancel_turn and guard in (None, current["id"]):
                    # Settled after the turn, with the turn's cause naming it.
                    cancel_turn = inp.delivery_id
                else:
                    line.append(
                        fact(
                            "delivery.settled",
                            {
                                "deliveryId": inp.delivery_id,
                                "outcome": "ignored",
                                "reason": "no-active-turn" if current is None or cancel_turn
                                else "turn-mismatch",
                            },
                        )
                    )
            elif inp.kind == "answers":
                consumed.append(inp.delivery_id)
                line.extend(self._apply_answers(st, inp))
            else:
                line.append(
                    fact(
                        "delivery.admitted",
                        {"deliveryId": inp.delivery_id, "source": {"control": inp.kind}},
                    )
                )
                line.append(
                    fact(
                        "delivery.settled",
                        {
                            "deliveryId": inp.delivery_id,
                            "outcome": "refused",
                            "reason": "unsupported",
                        },
                    )
                )
                consumed.append(inp.delivery_id)

        # Recovery comes before any input is applied (eve's settleInterruptedCalls).
        current = st["turn"]
        if current is not None:
            # A model run a crash left open (its start and some tokens are stored,
            # its result is not). Model calls are at-least-once: it is abandoned
            # and the step runs again.
            open_run = current.pop("open_run", None)
            if open_run is not None:
                line.append(
                    fact(
                        "model.settled",
                        {"runId": open_run, "outcome": "abandoned"},
                        {"turnId": current["id"], "runId": open_run},
                    )
                )
            # A run the previous step stopped for a cancel: close it now.
            stopped = current.pop("interrupted_run", None)
            if stopped is not None:
                line.extend(stopped["facts"])
                history_append.extend(stopped["history"])

        if cancel_turn:
            assert isinstance(cancel_turn, str)
            turn_id = st["turn"]["id"]
            line.extend(self._cancel_turn(st, s, history_append, cause=cancel_turn))
            line.append(
                fact(
                    "delivery.settled",
                    {"deliveryId": cancel_turn, "outcome": "applied", "turnId": turn_id},
                )
            )
            await host.commit([line], history_append=history_append, consumed=consumed, taken=taken)
            return "continue" if st["queue"] else "idle"

        turn = st["turn"]
        # Start a turn from the queue, or take queued input into the running turn
        # at this step boundary (steering).
        if turn is None and st["queue"]:
            d = st["queue"].pop(0)
            turn_id = self._id(st, "turn")
            st["turn"] = turn = {
                "id": turn_id,
                "deliveries": [d["id"]],
                "calls": {},
                "reply": [],
                "steps": 0,
                "awaiting": [],
            }
            line.append(
                fact(
                    "turn.started",
                    {
                        "turnId": turn_id,
                        "cause": {"deliveryId": d["id"]},
                        "follows": st["latest_turn"],
                    },
                )
            )
            line.append(
                fact(
                    "delivery.consumed",
                    {"deliveryId": d["id"], "turnId": turn_id, "parts": d["parts"]},
                    {"turnId": turn_id},
                )
            )
            history_append.append(_user_message(d["parts"]))
            consumed.append(d["id"])
        elif turn is not None and st["queue"] and not turn["awaiting"] and not _open_calls(turn):
            if st["queue"][0]["policy"] == "steer":
                # Tool results must follow the assistant message that made the
                # calls, so they go into history before the steering input.
                _flush_results(turn, history_append)
            while st["queue"] and st["queue"][0]["policy"] == "steer":
                d = st["queue"].pop(0)
                turn["deliveries"].append(d["id"])
                line.append(
                    fact(
                        "delivery.consumed",
                        {"deliveryId": d["id"], "turnId": turn["id"], "parts": d["parts"]},
                        {"turnId": turn["id"]},
                    )
                )
                history_append.append(_user_message(d["parts"]))
                consumed.append(d["id"])

        if turn is None:
            if line or consumed or taken:
                await host.commit([line] if line else [], consumed=consumed, taken=taken)
            return "idle"

        # Recovery: calls a crash left started but unsettled.
        repair = self._repair_unknown(turn)
        line.extend(repair)

        # Calls cleared to run (no approval needed, or approved) that have not started.
        if turn["awaiting"]:
            if line or consumed or taken or history_append:
                await host.commit(
                    [line], history_append=history_append, consumed=consumed, taken=taken
                )
            return "park"

        ready = [c for c in turn["calls"].values() if c["status"] == "cleared"]
        rerun = [c for c in turn["calls"].values() if c["status"] == "rerun"]
        if ready or rerun:
            for c in ready:
                c["status"] = "started"
                line.append(
                    fact(
                        "call.started",
                        {"callId": c["id"], "clearedBy": c.get("cleared_by")},
                        {"turnId": turn["id"]},
                    )
                )
            for c in rerun:
                c["status"] = "started"
            await host.commit([line], history_append=history_append, consumed=consumed, taken=taken)
            await self._run_calls(s, turn, ready + rerun, host)
            return "continue"

        if not _open_calls(turn):
            # every call settled: hand the results to the model
            _flush_results(turn, history_append)

        return await self._model_step(s, turn, line, history_append, consumed, taken, host)

    # -- the model step ----------------------------------------------------------------
    async def _model_step(
        self,
        s: Session,
        turn: dict[str, Any],
        line: list[dict[str, Any]],
        history_append: list[dict[str, Any]],
        consumed: list[str],
        taken: list[str],
        host: Host,
    ) -> Outcome:
        st = s.state
        if turn["steps"] >= self.agent.max_steps:
            line.extend(
                self._settle_turn(
                    st,
                    "failed",
                    error=_err(
                        "max-steps", f"The turn reached its limit of {self.agent.max_steps} steps."
                    ),
                )
            )
            await host.commit([line], history_append=history_append, consumed=consumed, taken=taken)
            return "continue" if st["queue"] else "idle"

        run_id = self._id(st, "run")
        turn_id = turn["id"]
        scope = {"turnId": turn_id, "runId": run_id}
        try:
            model = self.agent.resolve_model()
            messages = [ai.system_message(self.agent.instructions)] + [
                messages_.Message.model_validate(m) for m in (*s.history, *history_append)
            ]
            tools = [t.tool for t in self.agent.tools]
        except Exception as exc:
            # A model that cannot be built or a history that no longer loads
            # fails the turn instead of being retried for ever (review F8).
            st["n"]["run"] -= 1
            error = _err("step-failed", str(exc) or type(exc).__name__, type(exc).__name__)
            line.extend(self._settle_turn(st, "failed", error=error))
            await host.commit([line], history_append=history_append, consumed=consumed, taken=taken)
            return "continue" if st["queue"] else "idle"
        part_id = self._id(st, "part")
        text: list[str] = []
        started_output = False
        announced = False
        message: messages_.Message | None = None
        finish: str | None = None
        attempt = 0
        cancelled = False
        head = [
            fact(
                "model.requested",
                {"runId": run_id, "owner": {"turnId": turn_id}},
                {"turnId": turn_id},
            ),
            fact(
                "model.started",
                {"runId": run_id, "modelId": getattr(model, "id", "model"), "attempt": attempt},
                scope,
            ),
        ]
        open_fut: asyncio.Future[None] | None = None

        async def open_run() -> None:
            # Output has started: store the run's start (and what the step
            # decided so far) so the token progress lines that follow refer
            # to an open run, as eve's stream contract requires.
            turn["open_run"] = run_id
            await host.commit(
                [[*line, *head]],
                history_append=list(history_append),
                consumed=list(consumed),
                taken=list(taken),
            )
            line.clear()
            history_append.clear()
            consumed.clear()
            taken.clear()

        async def opened() -> None:
            nonlocal open_fut
            if open_fut is None:
                # Shielded: a cancel must never interrupt a commit in flight.
                open_fut = asyncio.ensure_future(open_run())
            await asyncio.shield(open_fut)

        async def consume() -> None:
            nonlocal started_output, announced, message, finish
            async with ai.stream(
                model, messages, tools=tools, max_retries=self.agent.max_retries
            ) as stream:
                async for event in stream:
                    if isinstance(event, ev.TextDelta):
                        started_output = True
                        await opened()
                        text.append(event.chunk)
                        rec = {"partId": part_id, "delta": event.chunk}
                        if not announced:
                            rec["kind"] = "text"
                            announced = True
                        host.progress(
                            {"progress": {"type": "content.delta", "scope": scope, "data": rec}}
                        )
                    elif isinstance(event, ev.ToolStart):
                        started_output = True
                        await opened()
                    elif isinstance(event, ev.StreamEnd):
                        finish = event.finish_reason
                message = stream.message

        task = asyncio.create_task(consume())
        waiter: asyncio.Task[Any] | None = None
        try:
            while True:
                waiter = asyncio.create_task(host.interrupt.wait())
                done, _ = await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
                if task in done:
                    waiter.cancel()
                    break
                # new input or a cancel arrived while the model runs
                host.interrupt.clear()
                if host.cancel.is_set():
                    cancelled = True
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    break
                if not started_output:
                    # steer before output: drop this attempt; the next step takes the input
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
                    st["n"]["run"] -= 1
                    st["n"]["part"] -= 1
                    # Keep what this step already decided (a started turn, admitted input).
                    if line or history_append or consumed or taken:
                        await host.commit(
                            [line] if line else [],
                            history_append=history_append,
                            consumed=consumed,
                            taken=taken,
                        )
                    return "continue"
                # output has started: keep going, the input waits for the step boundary
        finally:
            # The model call never outlives its step: a cancelled drive (lease
            # lost, shutdown) stops it here (review F9).
            if waiter is not None:
                waiter.cancel()
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

        if open_fut is not None:
            await open_fut  # raises LeaseLost if the opening commit lost the lease
            head = []
        turn.pop("open_run", None)
        if cancelled:
            # The partial text is kept. The turn is settled by the next step, in
            # the commit that consumes the cancel's inbox row, so the cancel is
            # applied exactly once and names the turn it ended (review F5, F11).
            closure = list(head)
            stopped_history = []
            if text:
                closure.append(
                    fact(
                        "content.completed",
                        {
                            "partId": part_id,
                            "runId": run_id,
                            "kind": "text",
                            "value": "".join(text),
                            "phase": "narration",
                            "interrupted": True,
                        },
                        scope,
                    )
                )
                stopped_history.append(ai.assistant_message("".join(text)).model_dump(mode="json"))
            closure.append(fact("model.settled", {"runId": run_id, "outcome": "interrupted"}, scope))
            turn["interrupted_run"] = {"facts": closure, "history": stopped_history}
            await host.commit([line] if line else [], history_append=history_append,
                              consumed=consumed, taken=taken)
            return "continue"

        exc = task.exception()
        if exc is not None:
            line.extend(head)
            if text:
                line.append(
                    fact(
                        "content.completed",
                        {
                            "partId": part_id,
                            "runId": run_id,
                            "kind": "text",
                            "value": "".join(text),
                            "phase": "narration",
                            "interrupted": True,
                        },
                        scope,
                    )
                )
            error = _err("model-failed", str(exc) or type(exc).__name__, type(exc).__name__)
            line.append(
                fact("model.settled", {"runId": run_id, "outcome": "failed", "error": error}, scope)
            )
            line.extend(self._settle_turn(st, "failed", error=error))
            await host.commit([line], history_append=history_append, consumed=consumed, taken=taken)
            return "continue" if st["queue"] else "idle"

        assert message is not None
        turn["steps"] += 1
        calls = message.tool_calls
        line.extend(head)
        reply_text = message.text
        if reply_text:
            line.append(
                fact(
                    "content.completed",
                    {
                        "partId": part_id,
                        "runId": run_id,
                        "kind": "text",
                        "value": reply_text,
                        "phase": "narration" if calls else "reply",
                    },
                    scope,
                )
            )
            if not calls:
                turn["reply"].append(part_id)
        msg_json = message.model_dump(mode="json")
        history_append.append(msg_json)

        awaiting: list[str] = []
        for part in calls:
            call_id = self._id(st, "call")
            tool = self.agent.tool(part.tool_name)
            c = {
                "id": call_id,
                "tool_call_id": part.tool_call_id,
                "name": part.tool_name,
                "args": part.tool_args,
                "status": "requested",
            }
            turn["calls"][call_id] = c
            input_value, input_error = _parse_input(part.tool_args)
            data: dict[str, Any] = {
                "callId": call_id,
                "owner": {"runId": run_id},
                "capability": {"kind": "tool", "name": part.tool_name},
                "input": input_value,
            }
            if tool is None:
                input_error = _err("unknown-tool", f"No tool named {part.tool_name!r}.")
            elif input_error is None:
                input_error = _validate(tool, input_value)
            if input_error is not None:
                data["inputError"] = input_error
                line.append(fact("call.requested", data, scope))
                c.update(
                    status="settled", outcome="failed", output=None, error=input_error["message"]
                )
                line.append(
                    fact(
                        "call.settled",
                        {"callId": call_id, "outcome": "failed", "error": input_error},
                        {"turnId": turn_id},
                    )
                )
                continue
            line.append(fact("call.requested", data, scope))
            assert tool is not None
            if tool.require_approval:
                iid = self._id(st, "interaction")
                c["status"] = "awaiting"
                c["interaction"] = iid
                awaiting.append(iid)
                line.append(
                    fact(
                        "interaction.opened",
                        {
                            "interactionId": iid,
                            "subject": {"callId": call_id},
                            "request": {
                                "kind": "approval",
                                "prompt": f"Allow {part.tool_name}?",
                                "options": [
                                    {"id": "approve", "label": "Approve", "style": "primary"},
                                    {"id": "deny", "label": "Deny", "style": "danger"},
                                ],
                                "display": "confirmation",
                            },
                        },
                        {"turnId": turn_id},
                    )
                )
            else:
                c["status"] = "cleared"
        if message.usage is not None:
            u = message.usage
            line.append(
                fact(
                    "usage.recorded",
                    {
                        "owner": {"runId": run_id},
                        "kind": "model",
                        "usage": {
                            "inputTokens": u.input_tokens or 0,
                            "outputTokens": u.output_tokens or 0,
                            "cacheReadTokens": getattr(u, "cache_read_tokens", 0) or 0,
                            "cacheWriteTokens": getattr(u, "cache_write_tokens", 0) or 0,
                        },
                    },
                    scope,
                )
            )
        line.append(
            fact(
                "model.settled",
                {
                    "runId": run_id,
                    "outcome": "completed",
                    "finishReason": _finish(finish, bool(calls)),
                },
                scope,
            )
        )

        if not calls:
            line.extend(self._settle_turn(st, "completed"))
            await host.commit([line], history_append=history_append, consumed=consumed, taken=taken)
            return "continue" if st["queue"] else "idle"

        cleared = [c for c in turn["calls"].values() if c["status"] == "cleared"]
        for c in cleared:
            c["status"] = "started"
            line.append(fact("call.started", {"callId": c["id"]}, {"turnId": turn_id}))
        if awaiting:
            turn["awaiting"] = awaiting
            line.append(
                fact(
                    "turn.paused",
                    {"turnId": turn_id, "awaiting": [{"interactionId": i} for i in awaiting]},
                    {"turnId": turn_id},
                )
            )
        # Commit 1: the model reply with the start records. Tools run only after it.
        await host.commit([line], history_append=history_append, consumed=consumed, taken=taken)
        if cleared:
            await self._run_calls(s, turn, cleared, host)
        return "park" if awaiting else "continue"

    # -- tools ----------------------------------------------------------------------------
    async def _run_calls(
        self, s: Session, turn: dict[str, Any], calls: list[dict[str, Any]], host: Host
    ) -> None:
        async def run(c: dict[str, Any]) -> None:
            tool = self.agent.tool(c["name"])
            assert tool is not None
            failpoints.hit("tool.before")
            try:
                kwargs = json.loads(c["args"] or "{}")
                result = tool.fn(**_validated(tool, kwargs))
                if asyncio.iscoroutine(result):
                    result = await result
                out, outcome, error = _jsonable(result), "completed", None
            except asyncio.CancelledError:
                raise
            except Exception as e:  # a tool failure is a result the model sees
                out, outcome, error = (
                    None,
                    "failed",
                    _err("tool-failed", str(e) or type(e).__name__, type(e).__name__),
                )
            failpoints.hit("tool.after")
            c.update(
                status="settled",
                outcome=outcome,
                output=out,
                error=None if error is None else error["message"],
            )
            data: dict[str, Any] = {"callId": c["id"], "outcome": outcome}
            if error is None:
                data["output"] = out
            else:
                data["error"] = error
            # Each result is committed as its tool finishes.
            await host.commit([[fact("call.settled", data, {"turnId": turn["id"]})]])

        tasks = [asyncio.create_task(run(c)) for c in calls]
        try:
            await asyncio.gather(*tasks)
        finally:
            # One result commit that loses the lease stops the sibling tools too.
            for t in tasks:
                if not t.done():
                    t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    def _repair_unknown(self, turn: dict[str, Any]) -> list[dict[str, Any]]:
        out = []
        for c in turn["calls"].values():
            if c["status"] != "started" or c.get("repairing"):
                continue
            if c["name"] in self.agent.idempotent:
                c["status"] = "rerun"
                continue
            msg = (
                "The tool call started but the process stopped before its result was saved. "
                "It may or may not have run."
            )
            c.update(status="settled", outcome="failed", output=None, error=msg)
            out.append(
                fact(
                    "call.settled",
                    {"callId": c["id"], "outcome": "failed", "error": _err("outcome-unknown", msg)},
                    {"turnId": turn["id"]},
                )
            )
        return out

    # -- answers ------------------------------------------------------------------------
    def _apply_answers(self, st: dict[str, Any], inp: Input) -> list[dict[str, Any]]:
        out = [
            fact(
                "delivery.admitted", {"deliveryId": inp.delivery_id, "source": {"channel": "http"}}
            )
        ]
        turn = st["turn"]
        applied = False
        for ans in inp.payload.get("answers", []):
            iid = ans.get("interactionId")
            rid = self._id(st, "response")
            value = {k: ans[k] for k in ("optionId", "text") if k in ans}
            out.append(
                fact(
                    "response.submitted",
                    {
                        "responseId": rid,
                        "interactionId": iid,
                        "deliveryId": inp.delivery_id,
                        "value": value,
                    },
                )
            )
            call = None
            if turn is not None and iid in turn["awaiting"]:
                call = next(
                    (c for c in turn["calls"].values() if c.get("interaction") == iid), None
                )
            if call is None:
                out.append(
                    fact(
                        "response.settled",
                        {"responseId": rid, "outcome": "refused", "reason": "stale"},
                    )
                )
                continue
            assert turn is not None
            # Fail closed: only the explicit "approve" option authorizes the call.
            # A text answer that names no option declines it, and the text is
            # passed to the model as the reason (review F7).
            approved = ans.get("optionId") == "approve"
            out.append(fact("response.admitted", {"responseId": rid}))
            out.append(
                fact(
                    "interaction.settled",
                    {
                        "interactionId": iid,
                        "outcome": "accepted" if approved else "declined",
                        "cause": {"responseId": rid},
                        "response": value,
                    },
                    {"turnId": turn["id"]},
                )
            )
            out.append(fact("response.settled", {"responseId": rid, "outcome": "applied"}))
            turn["awaiting"].remove(iid)
            applied = True
            if approved:
                call.update(status="cleared", cleared_by={"interactionId": iid})
            else:
                msg = "The user declined this tool call."
                if isinstance(ans.get("text"), str) and ans["text"].strip():
                    msg += f" They said: {ans['text'].strip()}"
                call.update(status="settled", outcome="rejected", output=None, error=msg)
                out.append(
                    fact(
                        "call.settled",
                        {
                            "callId": call["id"],
                            "outcome": "rejected",
                            "cause": {"interactionId": iid},
                        },
                        {"turnId": turn["id"]},
                    )
                )
        out.append(
            fact(
                "delivery.settled",
                {
                    "deliveryId": inp.delivery_id,
                    "outcome": "applied" if applied else "refused",
                    **({"turnId": turn["id"]} if turn and applied else {"reason": "stale"}),
                },
            )
        )
        return out

    # -- endings ---------------------------------------------------------------------------
    def _settle_turn(
        self,
        st: dict[str, Any],
        outcome: str,
        error: dict[str, Any] | None = None,
        cause: str | None = None,
    ) -> list[dict[str, Any]]:
        turn = st["turn"]
        out = [
            fact(
                "turn.settled",
                {
                    "turnId": turn["id"],
                    "outcome": outcome,
                    "reply": turn["reply"] or None,
                    "error": error,
                    **({"cause": {"deliveryId": cause}} if cause else {}),
                },
                {"turnId": turn["id"]},
            )
        ]
        d_outcome = {"completed": "handled", "cancelled": "handled", "failed": "failed"}[outcome]
        for d in turn["deliveries"]:
            out.append(
                fact(
                    "delivery.settled",
                    {"deliveryId": d, "outcome": d_outcome, "turnId": turn["id"]},
                )
            )
        st["latest_turn"] = turn["id"]
        st["turn"] = None
        return out

    def _cancel_turn(
        self,
        st: dict[str, Any],
        s: Session,
        history_append: list[dict[str, Any]],
        cause: str | None = None,
    ) -> list[dict[str, Any]]:
        turn = st["turn"]
        out = []
        for iid in list(turn["awaiting"]):
            out.append(
                fact(
                    "interaction.settled",
                    {"interactionId": iid, "outcome": "withdrawn", "reason": "turn-cancelled"},
                    {"turnId": turn["id"]},
                )
            )
        for c in turn["calls"].values():
            if c["status"] in ("requested", "awaiting", "cleared", "started", "rerun"):
                c["status"] = "settled"
                out.append(
                    fact(
                        "call.settled",
                        {"callId": c["id"], "outcome": "interrupted", "reason": "turn-cancelled"},
                        {"turnId": turn["id"]},
                    )
                )
        _flush_results(turn, history_append, cancelled=True)
        out.extend(self._settle_turn(st, "cancelled", cause=cause))
        return out


# -- helpers -----------------------------------------------------------------------------------
def _parts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """The HTTP `message` field (a string, or text and file parts) as wire `UserPart`s."""
    msg = payload.get("message")
    if isinstance(msg, str):
        return [{"kind": "text", "text": msg}]
    if isinstance(msg, list):
        out = []
        for p in msg:
            if isinstance(p, dict) and p.get("type") == "text":
                out.append({"kind": "text", "text": p.get("text", "")})
            elif isinstance(p, dict) and p.get("type") == "file":
                out.append(
                    {
                        "kind": "file",
                        "mediaType": p.get("mediaType", ""),
                        **({"filename": p["filename"]} if "filename" in p else {}),
                        "unavailable": True,
                    }
                )
        return out
    if isinstance(msg, dict) and isinstance(msg.get("text"), str):
        return [{"kind": "text", "text": msg["text"]}]
    if isinstance(payload.get("text"), str):
        return [{"kind": "text", "text": payload["text"]}]
    parts = payload.get("parts")
    if isinstance(parts, list):
        return [p for p in parts if isinstance(p, dict)]
    return []


def _user_message(parts: list[dict[str, Any]]) -> dict[str, Any]:
    text = "\n".join(p.get("text", "") for p in parts if p.get("kind") == "text")
    return ai.user_message(text).model_dump(mode="json")


def _open_calls(turn: dict[str, Any]) -> list[dict[str, Any]]:
    return [c for c in turn["calls"].values() if c["status"] != "settled"]


def _flush_results(
    turn: dict[str, Any], history_append: list[dict[str, Any]], cancelled: bool = False
) -> None:
    """Append one tool message with the results not yet in history. Each call's
    result goes into history exactly once (review F3)."""
    msg = _tool_message(turn, cancelled)
    if msg is not None:
        history_append.append(msg)


def _tool_message(turn: dict[str, Any], cancelled: bool = False) -> dict[str, Any] | None:
    parts = []
    for c in turn["calls"].values():
        if c.get("flushed") or (c["status"] != "settled" and not cancelled):
            continue
        c["flushed"] = True
        if c.get("outcome") == "completed":
            parts.append(
                ai.tool_result_part(c["tool_call_id"], result=c.get("output"), tool_name=c["name"])
            )
        else:
            parts.append(
                ai.tool_result_part(
                    c["tool_call_id"],
                    tool_name=c["name"],
                    is_error=True,
                    result=c.get("error") or "The turn was cancelled before this call finished.",
                )
            )
    if not parts:
        return None
    return messages_.Message(role="tool", parts=parts).model_dump(mode="json")


def _parse_input(args: str) -> tuple[Any, dict[str, Any] | None]:
    try:
        return (json.loads(args) if args else {}), None
    except json.JSONDecodeError as e:
        return None, _err("invalid-input", f"The tool input is not valid JSON: {e}")


def _validate(tool: ai.AgentTool, value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return _err("invalid-input", "The tool input must be a JSON object.")
    try:
        _validated(tool, value)
    except pydantic.ValidationError as e:
        return _err("invalid-input", str(e))
    return None


def _validated(tool: ai.AgentTool, kwargs: dict[str, Any]) -> dict[str, Any]:
    if tool.validator is None:
        return kwargs
    v = tool.validator.model_validate(kwargs)
    return {f: getattr(v, f) for f in type(v).model_fields}


def _jsonable(v: Any) -> Any:
    if isinstance(v, pydantic.BaseModel):
        return v.model_dump(mode="json")
    try:
        json.dumps(v)
        return v
    except TypeError:
        return str(v)


def _finish(reason: str | None, calls: bool) -> str:
    if calls:
        return "tool-calls"
    return {"stop": "stop", "length": "length", "tool_call": "tool-calls"}.get(
        reason or "stop", reason or "stop"
    )


__all__ = ["Engine", "Host", "Input", "LeaseLost", "Outcome", "Session", "fact"]
