"""Relaying a child session's interactions to its parent, and answers back.

Port of ``kernel/relay.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, TypedDict

from eve_python.kernel.admission import is_session_limit_continuation_request_id
from eve_python.protocol.projection.tables import Row, SessionView


class RelayTarget(TypedDict):
    callId: str
    childSessionId: str


def _task_id_for_call(tables: SessionView, call_id: str) -> str | None:
    row = tables["calls"].get(call_id)
    if row is not None and row.get("taskId") is not None:
        task_id: str = row["taskId"]
        return task_id
    for task in tables["tasks"].values():
        if task["startedBy"].get("callId") == call_id:
            found: str = task["taskId"]
            return found
    return None


def _child_owns_call(tables: SessionView, child: Row, call_id: str) -> bool:
    owner = child["owner"]
    deliveries: Sequence[Mapping[str, Any]] | None = child.get("deliveries")
    if "callId" in owner and owner["callId"] == call_id:
        return True
    if deliveries is not None and any(d["callId"] == call_id for d in deliveries):
        return True
    task_id = _task_id_for_call(tables, call_id)
    if "taskId" in owner:
        if task_id == owner["taskId"]:
            return True
        owner_task = tables["tasks"].get(owner["taskId"])
        if owner_task is not None and owner_task["startedBy"].get("callId") == call_id:
            return True
    if task_id is None:
        return False
    if "callId" in owner and _task_id_for_call(tables, owner["callId"]) == task_id:
        return True
    return deliveries is not None and any(
        _task_id_for_call(tables, d["callId"]) == task_id for d in deliveries
    )


def resolve_relay_subject_call_id(tables: SessionView, target: Mapping[str, Any]) -> str | None:
    call_id: str = target["callId"]
    child_session_id = target["childSessionId"]
    served = tables["calls"].get(call_id)

    def is_running_task(task_id: str | None) -> bool:
        if task_id is None:
            return False
        task = tables["tasks"].get(task_id)
        return task is not None and task["status"] == "running"

    if served is not None and served["status"] != "settled":
        return call_id

    child = tables["children"].get(child_session_id)
    if (
        child is not None
        and child.get("deliveries") is not None
        and _child_owns_call(tables, child, call_id)
    ):
        for delivery in reversed(child["deliveries"]):
            candidate: str = delivery["callId"]
            row = tables["calls"].get(candidate)
            if row is not None and (
                row["status"] != "settled" or is_running_task(row.get("taskId"))
            ):
                return candidate

    task_id = _task_id_for_call(tables, call_id)
    if task_id is not None and is_running_task(task_id):
        newest_call_id: str | None = None
        newest_at = served["introducedAt"] if served is not None else -1
        for row in tables["calls"].values():
            if row.get("taskId") == task_id and row["introducedAt"] > newest_at:
                newest_at = row["introducedAt"]
                newest_call_id = row["callId"]
        if newest_call_id is not None:
            return newest_call_id
        return call_id

    return None


def matches_relayed_mirror(tables: SessionView, mirror: Row, target: Mapping[str, Any]) -> bool:
    origin = mirror.get("origin")
    if origin is None or "callId" not in mirror["subject"]:
        return False
    subject_call_id: str = mirror["subject"]["callId"]
    if subject_call_id == target["callId"]:
        return True
    if origin["sessionId"] != target["childSessionId"]:
        return False

    child = tables["children"].get(target["childSessionId"])
    if (
        child is not None
        and _child_owns_call(tables, child, target["callId"])
        and _child_owns_call(tables, child, subject_call_id)
    ):
        return True

    target_task = _task_id_for_call(tables, target["callId"])
    subject_task = _task_id_for_call(tables, subject_call_id)
    return target_task is not None and target_task == subject_task


def is_stale_relayed_or_budget_answer(tables: SessionView, interaction_id: str) -> bool:
    if tables["session"]["status"] == "new":
        return False
    row = tables["interactions"].get(interaction_id)
    if row is not None:
        return bool(row["status"] == "settled" and row["request"]["kind"] == "budget")
    return is_session_limit_continuation_request_id(interaction_id)


def stale_relayed_answer_reason(interaction_ids: Sequence[str], tables: SessionView) -> str:
    if len(interaction_ids) == 1:
        id = interaction_ids[0]
        row = tables["interactions"].get(id)
        return (
            f'Interaction "{id}" is already settled.'
            if row is not None and row["status"] == "settled"
            else f'Interaction "{id}" is no longer open.'
        )
    return "The answered interactions are no longer open."


def has_deliverable_parent_content(payload: Mapping[str, Any] | None) -> bool:
    if payload is None:
        return False
    return (
        "message" in payload
        or len(payload.get("answers") or []) > 0
        or len(payload.get("history") or []) > 0
    )
