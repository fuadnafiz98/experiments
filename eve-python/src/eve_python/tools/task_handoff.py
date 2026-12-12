"""Promoting a running tool call to a background task.

Port of ``tools/task-handoff.ts`` (upstream-eve/packages/eve/src). eve brands a promotion with a
symbol; here it is a ``TaskPromotion`` object. Background tasks are roadmap 3.x; the types and
the cancel path are ported because the call executor handles promotions.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any, NotRequired, TypedDict

from eve_python.harness.clearance import Clearance
from eve_python.shared.json import JsonObject

type TaskPromotionCancel = Callable[[], Awaitable[None] | None]


@dataclass(frozen=True)
class TaskPromotion:
    handoff: JsonObject
    workflow_id: str
    preview: str | None = None
    on_cancel: TaskPromotionCancel | None = None


class PromotedTaskCall(TypedDict):
    callId: str
    clearance: Clearance
    handoff: JsonObject
    input: Any
    toolName: str
    workflowId: str
    onCancel: NotRequired[TaskPromotionCancel]
    preview: NotRequired[str]


def promote_to_task(
    *,
    handoff: JsonObject,
    workflow_id: str,
    on_cancel: TaskPromotionCancel | None = None,
    preview: str | None = None,
) -> Any:
    return TaskPromotion(
        handoff=handoff, workflow_id=workflow_id, preview=preview, on_cancel=on_cancel
    )


def is_task_promotion(value: Any) -> bool:
    return isinstance(value, TaskPromotion) and isinstance(value.workflow_id, str)


def read_task_promotion_cancel(promotion: TaskPromotion) -> TaskPromotionCancel | None:
    return promotion.on_cancel if callable(promotion.on_cancel) else None


async def call_cancel(cancel: TaskPromotionCancel | None) -> None:
    """``await Promise.resolve(cancel?.()).catch(() => {})``."""
    if cancel is None:
        return
    try:
        result = cancel()
        if inspect.isawaitable(result):
            await result
    except Exception:
        pass


async def cancel_promoted_tasks(tasks: Sequence[PromotedTaskCall]) -> None:
    async def one(task: PromotedTaskCall) -> None:
        cancel = task.get("onCancel")
        if cancel is None:
            return
        result = cancel()
        if inspect.isawaitable(result):
            await result

    await asyncio.gather(*(one(task) for task in tasks), return_exceptions=True)
