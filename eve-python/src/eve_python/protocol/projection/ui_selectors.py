"""Selectors that readers use to show a session: what it is doing, whether it is idle.

Partial port of ``protocol/session-projection/ui-selectors.ts`` (upstream-eve/packages/eve/src):
``waiting`` (re-exported), ``queue``, ``is_working``, ``idle``, ``call_label``,
``shows_activity``, ``activity`` and ``call_task``. The rest of the file (conversation, reply,
interaction views, call places) is not ported yet.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.protocol.projection.display_name import display_title
from eve_python.protocol.projection.selectors import Waiting, active_turn, call_turn, waiting
from eve_python.protocol.projection.tables import Row, SessionView
from eve_python.protocol.projection.tree import Ref, owner_of

__all__ = [
    "Waiting",
    "activity",
    "call_label",
    "call_task",
    "idle",
    "is_working",
    "queue",
    "shows_activity",
    "waiting",
]


def is_working(view: SessionView, task_id: str) -> bool:
    if (
        view["session"].get("status") == "ended"
        or (view["tasks"].get(task_id) or {}).get("status") != "running"
    ):
        return False
    return any(
        row.get("status") != "settled" and call_task(view, row) == task_id
        for row in view["calls"].values()
    )


def queue(view: SessionView) -> list[Row]:
    if view["session"].get("status") == "ended":
        return []
    return sorted(
        (row for row in view["deliveries"].values() if row.get("status") == "admitted"),
        key=lambda row: row["introducedAt"],
    )


def idle(view: SessionView) -> bool:
    if view["session"].get("status") == "ended":
        return True
    active = active_turn(view)
    if active is not None:
        waits = waiting(view, active["turnId"])
        if waits is None or waits["on"] != "interaction":
            return False
    if any(row.get("status") == "running" for row in view["changes"].values()):
        return False
    if len(queue(view)) > 0:
        return False
    return not any(is_working(view, task_id) for task_id in view["tasks"])


def call_label(row: Mapping[str, Any], preview: Mapping[str, Any] | None = None) -> str:
    if row.get("label") is not None:
        return str(row["label"])
    if row.get("status") != "settled" and preview is not None and preview.get("label") is not None:
        return str(preview["label"])
    capability = row["capability"]
    if capability.get("label") is not None:
        return str(capability["label"])
    return display_title(capability["name"])


def shows_activity(call: Mapping[str, Any]) -> bool:
    """Whether readers showing activity show a call, from its capability or observation: not
    eve's task controls, and not a call whose tool set ``label: false``."""
    return call.get("kind") != "control" and call.get("hidden") is not True


type Activity = dict[str, Any]
"""``{"kind": "idle"}``, ``{"kind": "thinking"}``, ``{"kind": "calling", "names"}``,
``{"kind": "waiting-on-interaction", "interactions"}``, ``{"kind": "waiting-on-tasks", "tasks"}``
or ``{"kind": "compacting"}``."""


def activity(view: SessionView, *, turn_id: str | None = None) -> Activity:
    row = active_turn(view) if turn_id is None else view["turns"].get(turn_id)
    compacting = any(
        change.get("status") == "running"
        and change.get("kind") == "compaction"
        and (row is None or change.get("turnId") is None or change.get("turnId") == row["turnId"])
        for change in view["changes"].values()
    )
    if compacting:
        return {"kind": "compacting"}
    if row is None or row.get("status") == "settled":
        return {"kind": "idle"}

    waits: Any = waiting(view, row["turnId"])
    if waits is not None and waits["on"] == "interaction":
        return {"interactions": waits["interactions"], "kind": "waiting-on-interaction"}
    if waits is not None and waits["on"] == "work":
        working = []
        for task in waits["tasks"]:
            starter = view["calls"].get(task["startedBy"]["callId"])
            if starter is None or shows_activity(starter["capability"]):
                working.append(task)
        if len(working) > 0:
            return {"kind": "waiting-on-tasks", "tasks": working}
        shown = [entry for entry in waits["calls"] if shows_activity(entry["capability"])]
        if len(shown) == 0 and len(waits["calls"]) > 0:
            return {"kind": "thinking"}
        return {"kind": "calling", "names": [call_label(entry) for entry in shown]}
    running = [
        entry
        for entry in view["calls"].values()
        if entry.get("status") == "running"
        and shows_activity(entry["capability"])
        and call_task(view, entry) is None
        and call_turn(view, entry) == row["turnId"]
    ]
    if len(running) > 0:
        return {"kind": "calling", "names": [call_label(entry) for entry in running]}
    return {"kind": "thinking"}


def call_task(view: SessionView, entry: Mapping[str, Any]) -> str | None:
    return owner_of(view, Ref("call", entry["callId"]), "task")
