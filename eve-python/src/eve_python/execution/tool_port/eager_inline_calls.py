"""Starting inline tool calls while the model is still streaming.

Port of ``execution/tool-port/eager-inline-calls.ts`` (upstream-eve/packages/eve/src). Each
observed call gets an ``asyncio`` task (eve's promise) that decides approval and, when cleared,
runs the call through ``run_cleared_tool_call``; the batch executor later ``take``s it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.execution.tool_port.call_executor import (
    CallOutcome,
    Publish,
    _consume,
    race_abort,
    run_cleared_tool_call,
    settle_failed_call,
)
from eve_python.execution.tool_port.tool_call_input_errors import is_invalid_tool_call
from eve_python.harness.session_stream_write_error import (
    SessionStreamWriteError,
    find_session_stream_write_error,
    throw_if_session_stream_dead,
)
from eve_python.harness.tools import decide_approval, is_runnable_tool
from eve_python.harness.turn_cancellation import throw_if_turn_aborted
from eve_python.shared.abort import AbortController, AbortSignal
from eve_python.shared.missing import MISSING
from eve_python.tools.task_handoff import PromotedTaskCall, cancel_promoted_tasks


class EagerCallResolution(TypedDict):
    """``{"kind": "executed", "outcome"}``, ``{"kind": "decided", "decision"}``,
    ``{"kind": "aborted"}`` or ``{"kind": "error", "error"}``."""

    kind: Literal["executed", "decided", "aborted", "error"]
    outcome: NotRequired[CallOutcome]
    decision: NotRequired[dict[str, Any]]
    error: NotRequired[Any]


@dataclass
class EagerInlineCallEntry:
    call: Mapping[str, Any]
    promise: asyncio.Future[EagerCallResolution]
    _state: dict[str, bool] = field(default_factory=lambda: {"started": False}, repr=False)

    @property
    def started(self) -> bool:
        return self._state["started"]


class SettledEagerCall(TypedDict):
    call: Mapping[str, Any]
    outcome: CallOutcome


class SettledEagerWork(TypedDict):
    calls: list[SettledEagerCall]
    hasSignIn: bool


def settled_eager_calls_to_interrupted(
    calls: Sequence[SettledEagerCall],
) -> dict[str, dict[str, Any]]:
    interrupted: dict[str, dict[str, Any]] = {}
    for entry in calls:
        call, outcome = entry["call"], entry["outcome"]
        settled = outcome["settled"]
        output_type = settled[-1]["part"]["output"]["type"] if settled else None
        failed = output_type in ("error-text", "error-json")
        record: dict[str, Any] = {}
        if call.get("input", MISSING) is not MISSING:
            record["input"] = call["input"]
        record.update(
            {
                "name": call["toolName"],
                "outcome": "failed" if failed else "completed",
                "started": True,
            }
        )
        interrupted[call["toolCallId"]] = record
    return interrupted


def _is_eager_eligible(definition: Any) -> bool:
    return is_runnable_tool(definition) and (
        definition.ends_turn is None or definition.ends_turn is False
    )


def _collect_promoted(results: Sequence[Any]) -> list[PromotedTaskCall]:
    promoted: list[PromotedTaskCall] = []
    for result in results:
        if (
            not isinstance(result, BaseException)
            and result["kind"] == "executed"
            and "promoted" in result["outcome"]
        ):
            promoted.append(result["outcome"]["promoted"])
    return promoted


class EagerInlineCalls:
    def __init__(
        self,
        *,
        abort_signal: AbortSignal | None,
        approval_memory: Any,
        before_execute: Callable[[], None],
        ctx: Any,
        messages: Sequence[dict[str, Any]],
        model_call_id: Callable[[], str | None],
        tools: Any,
        before_tool_start: Callable[[], Any] | None = None,
        telemetry: Mapping[str, Any] | None = None,
    ) -> None:
        self._input_abort = abort_signal
        self._approval_memory = approval_memory
        self._before_execute = before_execute
        self._before_tool_start = before_tool_start
        self._ctx = ctx
        self._messages = messages
        self._model_call_id = model_call_id
        self._telemetry = telemetry
        self._tools = tools
        self._entries: dict[str, EagerInlineCallEntry] = {}
        self._attempt_abort = AbortController()
        self._gate_abort = AbortController()
        self._execution_signal = (
            self._attempt_abort.signal
            if abort_signal is None
            else AbortSignal.any([abort_signal, self._attempt_abort.signal])
        )
        self._gate_signal = AbortSignal.any([self._execution_signal, self._gate_abort.signal])
        self._abandoned = False
        self._dead_stream_error: SessionStreamWriteError | None = None

    def _is_gate_closed(self) -> bool:
        if self._dead_stream_error is not None:
            raise self._dead_stream_error
        return self._gate_signal.aborted or self._abandoned

    def _mark_stream_dead(self, error: Any) -> None:
        dead = find_session_stream_write_error(error)
        if dead is None:
            return
        if self._dead_stream_error is None:
            self._dead_stream_error = dead
        self._abandoned = True
        if not self._gate_abort.signal.aborted:
            self._gate_abort.abort(dead)
        if not self._attempt_abort.signal.aborted:
            self._attempt_abort.abort(dead)

    def observe(self, tool_call: Mapping[str, Any], stream_publish: Publish) -> None:
        if self._abandoned or self._gate_signal.aborted:
            return
        if tool_call.get("providerExecuted") is True or is_invalid_tool_call(tool_call):
            return
        call_id: str = tool_call["toolCallId"]
        if call_id in self._entries:
            return
        definition = self._tools.get(tool_call["toolName"])
        if not _is_eager_eligible(definition):
            return

        async def guarded_publish(publication: Any, published_messages: Any = None) -> None:
            if self._dead_stream_error is not None:
                raise self._dead_stream_error
            if self._abandoned:
                return
            try:
                if published_messages is None:
                    await stream_publish(publication)
                else:
                    await stream_publish(publication, published_messages)
            except Exception as error:
                self._mark_stream_dead(error)
                raise

        state = {"started": False}

        def on_started() -> None:
            state["started"] = True

        async def run() -> EagerCallResolution:
            try:
                if self._is_gate_closed():
                    return {"kind": "aborted"}
                decision = await race_abort(
                    decide_approval(
                        definition,
                        abort_signal=self._gate_signal,
                        approval_memory=self._approval_memory,
                        call_id=call_id,
                        input=tool_call.get("input"),
                    ),
                    self._gate_signal,
                )
                if self._is_gate_closed():
                    return {"kind": "aborted"}
                if decision.get("awaitsPerson") is True or decision["denied"]:
                    return {"decision": dict(decision), "kind": "decided"}
                clearance = decision.get("clearance")
                if clearance is None:
                    raise Exception(f'Call "{call_id}" has no clearance to run.')
                outcome = await run_cleared_tool_call(
                    {
                        "callId": call_id,
                        "input": tool_call.get("input"),
                        "toolName": tool_call["toolName"],
                    },
                    "evaluate",
                    clearance,
                    abort_signal=self._execution_signal,
                    allow_task_promotion=True,
                    before_execute=self._before_execute,
                    before_tool_start=self._before_tool_start,
                    ctx=self._ctx,
                    definition=definition,
                    messages=self._messages,
                    model_call_id=self._model_call_id(),
                    on_started=on_started,
                    publish=guarded_publish,
                    telemetry=self._telemetry,
                )
                if self._dead_stream_error is not None:
                    raise self._dead_stream_error
                if not state["started"] and (self._execution_signal.aborted or self._abandoned):
                    return {"kind": "aborted"}
                return {"kind": "executed", "outcome": outcome}
            except Exception as error:
                self._mark_stream_dead(error)
                throw_if_session_stream_dead(error)
                if self._dead_stream_error is not None:
                    raise self._dead_stream_error from error
                signal = self._execution_signal if state["started"] else self._gate_signal
                if signal.aborted or self._abandoned:
                    return {"kind": "aborted"}
                return {"error": error, "kind": "error"}

        promise = asyncio.ensure_future(run())
        promise.add_done_callback(_consume)
        self._entries[call_id] = EagerInlineCallEntry(call=tool_call, promise=promise, _state=state)

    def take(self, call_id: str) -> EagerInlineCallEntry | None:
        return self._entries.pop(call_id, None)

    def has_started(self) -> bool:
        return any(entry.started for entry in self._entries.values())

    async def settle_started(self, fallback_publish: Publish) -> SettledEagerWork:
        if not self._gate_abort.signal.aborted:
            self._gate_abort.abort(Exception("Model stream stopped."))
        remaining = list(self._entries.values())
        self._entries.clear()
        if not remaining:
            return {"calls": [], "hasSignIn": False}
        settled = await asyncio.gather(
            *(entry.promise for entry in remaining), return_exceptions=True
        )
        promoted = _collect_promoted(settled)
        if promoted:
            await cancel_promoted_tasks(promoted)
        calls: list[SettledEagerCall] = []
        has_sign_in = False
        for entry, result in zip(remaining, settled, strict=True):
            if isinstance(result, BaseException):
                failure: Any = result
            elif result["kind"] == "error":
                failure = result["error"]
            else:
                failure = MISSING
            if failure is not MISSING:
                throw_if_session_stream_dead(failure)
                throw_if_turn_aborted(self._input_abort)
                if not entry.started:
                    continue
                calls.append(
                    {
                        "call": entry.call,
                        "outcome": await settle_failed_call(
                            {
                                "callId": entry.call["toolCallId"],
                                "toolName": entry.call["toolName"],
                            },
                            failure,
                            fallback_publish,
                        ),
                    }
                )
                continue
            assert not isinstance(result, BaseException)
            if result["kind"] == "executed":
                outcome = result["outcome"]
                if "promoted" in outcome:
                    calls.append(
                        {
                            "call": entry.call,
                            "outcome": await settle_failed_call(
                                {
                                    "callId": entry.call["toolCallId"],
                                    "toolName": entry.call["toolName"],
                                },
                                "The background task was cancelled because the model response "
                                "ended early.",
                                fallback_publish,
                            ),
                        }
                    )
                    continue
                if "signIn" in outcome:
                    has_sign_in = True
                calls.append({"call": entry.call, "outcome": outcome})
        return {"calls": calls, "hasSignIn": has_sign_in}

    async def abort(self, reason: Any) -> SessionStreamWriteError | None:
        self._abandoned = True
        remaining = list(self._entries.values())
        self._entries.clear()
        if not remaining:
            return self._dead_stream_error
        if not self._gate_abort.signal.aborted:
            self._gate_abort.abort(reason)
        if not self._attempt_abort.signal.aborted:
            self._attempt_abort.abort(reason)
        settled = await asyncio.gather(
            *(entry.promise for entry in remaining), return_exceptions=True
        )
        promoted = _collect_promoted(settled)
        stream_error = self._dead_stream_error
        for result in settled:
            if isinstance(result, BaseException) and stream_error is None:
                stream_error = find_session_stream_write_error(result)
        if promoted:
            await cancel_promoted_tasks(promoted)
        return stream_error


def create_eager_inline_calls(
    *,
    abort_signal: AbortSignal | None,
    approval_memory: Any,
    before_execute: Callable[[], None],
    ctx: Any,
    messages: Sequence[dict[str, Any]],
    model_call_id: Callable[[], str | None],
    tools: Any,
    before_tool_start: Callable[[], Any] | None = None,
    telemetry: Mapping[str, Any] | None = None,
) -> EagerInlineCalls:
    return EagerInlineCalls(
        abort_signal=abort_signal,
        approval_memory=approval_memory,
        before_execute=before_execute,
        before_tool_start=before_tool_start,
        ctx=ctx,
        messages=messages,
        model_call_id=model_call_id,
        telemetry=telemetry,
        tools=tools,
    )
