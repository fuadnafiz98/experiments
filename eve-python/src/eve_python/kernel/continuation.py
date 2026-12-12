"""Tool continuations: durable work a turn resumes, cancels on steer, or waits on.

Port of ``kernel/continuation.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.protocol.events.json import JsonValue

type ContinuationSteerPolicy = Literal["cancel", "keep"]


class ContinuationWait(TypedDict, total=False):
    """Either ``wakeAt`` or a non-empty ``hookTokens``, never both."""

    wakeAt: int | float
    hookTokens: list[str]


class ContinuationSummary(TypedDict):
    callId: str
    kind: str
    version: int
    onSteer: ContinuationSteerPolicy
    waiting: NotRequired[ContinuationWait]


class ToolContinuation(ContinuationSummary):
    state: JsonValue


class ContinuationStepDecision(TypedDict):
    action: Literal["cancel", "resume"]
    continuation: Mapping[str, Any]


def is_runnable_continuation(continuation: Mapping[str, Any]) -> bool:
    return continuation.get("waiting") is None


def has_runnable_continuation(continuations: Sequence[Mapping[str, Any]]) -> bool:
    return any(is_runnable_continuation(c) for c in continuations)


def next_continuation_for_step(
    continuations: Sequence[Mapping[str, Any]],
    *,
    steered: bool,
) -> ContinuationStepDecision | None:
    cancellable = (
        next((c for c in continuations if c["onSteer"] == "cancel"), None) if steered else None
    )
    if cancellable is not None:
        return {"action": "cancel", "continuation": cancellable}
    runnable = next((c for c in continuations if is_runnable_continuation(c)), None)
    return None if runnable is None else {"action": "resume", "continuation": runnable}


def continuation_wake_at(continuation: Mapping[str, Any]) -> int | float | None:
    waiting = continuation.get("waiting")
    if waiting is None:
        return None
    hook_tokens = waiting.get("hookTokens")
    if hook_tokens is not None and len(hook_tokens) > 0:
        return None
    wake_at: int | float | None = waiting.get("wakeAt")
    return wake_at


def earliest_wake_at(continuations: Sequence[Mapping[str, Any]]) -> int | float | None:
    earliest: int | float | None = None
    for continuation in continuations:
        wake_at = continuation_wake_at(continuation)
        if wake_at is not None and (earliest is None or wake_at < earliest):
            earliest = wake_at
    return earliest
