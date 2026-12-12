"""Continuation drivers: the owners of durable tool work a turn resumes or cancels.

Port of ``execution/core/continuation-driver.ts`` (upstream-eve/packages/eve/src). eve-python
registers no drivers yet (continuations and workflow tools are roadmap 3.x), so every helper
takes its "none registered" path; the driver protocol is here so the kernel host and the core
step can pass drivers through unchanged.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any, Protocol, TypedDict

from eve_python.harness.session_machine.suspended_steps import batch_continuations
from eve_python.harness.session_machine.transitions import (
    ContinuationTransitionHooks,
    end_continuation,
    save_continuations,
    settle,
)
from eve_python.harness.types import StepCoordinates, StepResult
from eve_python.kernel.continuation import ContinuationSummary, ToolContinuation

if TYPE_CHECKING:
    from eve_python.execution.core.step_session import SessionStore, StepRuntime


class ContinuationStartInput(TypedDict):
    callId: str
    definition: Any
    event: StepCoordinates
    input: Any
    toolName: str
    excludedTools: list[str]


class ContinuationDriver(ContinuationTransitionHooks, Protocol):
    """``start`` may be absent (``None``); the rest are required."""

    @property
    def start(self) -> Any: ...

    def inspect(
        self, runtime: StepRuntime, store: SessionStore, active_turn_id: str | None
    ) -> Sequence[ContinuationSummary]: ...

    async def resume(
        self, runtime: StepRuntime, store: SessionStore, call_id: str
    ) -> StepResult: ...

    async def cancel(self, runtime: StepRuntime, store: SessionStore, call_id: str) -> None: ...


def start_continuation(
    drivers: Sequence[ContinuationDriver] | None, input: ContinuationStartInput
) -> ToolContinuation | None:
    if drivers is None:
        return None
    for driver in drivers:
        start = getattr(driver, "start", None)
        started = None if start is None else start(input)
        if started is not None:
            return started  # type: ignore[no-any-return]
    return None


def inspect_continuations(
    runtime: StepRuntime, store: SessionStore, active_turn_id: str | None
) -> list[ContinuationSummary]:
    drivers = runtime.config.continuations or []
    owned_kinds = {driver.kind for driver in drivers}
    seen: set[str] = set()
    entries: list[ContinuationSummary] = [
        *(entry for driver in drivers for entry in driver.inspect(runtime, store, active_turn_id)),
    ]
    for batched in batch_continuations(store.view()["turn"]["batches"]):
        if batched["kind"] in owned_kinds:
            continue
        summary: dict[str, Any] = {
            "callId": batched["callId"],
            "kind": batched["kind"],
            "onSteer": batched["onSteer"],
            "version": batched["version"],
        }
        if batched.get("waiting") is not None:
            summary["waiting"] = batched["waiting"]
        entries.append(summary)  # type: ignore[arg-type]
    out: list[ContinuationSummary] = []
    for entry in entries:
        if entry["callId"] in seen:
            continue
        seen.add(entry["callId"])
        out.append(entry)
    return out


def find_continuation(store: SessionStore, call_id: str, kind: str) -> ToolContinuation | None:
    return next(  # type: ignore[return-value]
        (
            entry
            for entry in store.view()["turn"].get("continuations") or []
            if entry["callId"] == call_id and entry["kind"] == kind
        ),
        None,
    )


def continuations_of_kind(store: SessionStore, kind: str) -> list[ContinuationSummary]:
    return [
        {key: value for key, value in entry.items() if key != "state"}  # type: ignore[misc]
        for entry in store.view()["turn"].get("continuations") or []
        if entry["kind"] == kind
    ]


async def replace_continuation(store: SessionStore, updated: ToolContinuation) -> None:
    await store.apply(
        save_continuations(
            store.view(),
            [
                updated if entry["callId"] == updated["callId"] else entry
                for entry in store.view()["turn"].get("continuations") or []
            ],
        )
    )


async def settle_continuation_call(
    runtime: StepRuntime,
    store: SessionStore,
    call_id: str,
    tool_name: str | None,
    output: Mapping[str, Any],
    usage: Mapping[str, Any] | None = None,
    result: Mapping[str, Any] | None = None,
) -> None:
    await store.apply(end_continuation(store.view(), call_id))
    if tool_name is None:
        return
    part = {"output": output, "toolCallId": call_id, "toolName": tool_name, "type": "tool-result"}
    receipt: dict[str, Any] = {"part": part}
    if result is not None:
        receipt["result"] = result
    if usage is not None:
        receipt["usage"] = usage
    await store.apply(
        settle(store.view(), results=[receipt], continuations=runtime.config.continuations)  # type: ignore[list-item]
    )
