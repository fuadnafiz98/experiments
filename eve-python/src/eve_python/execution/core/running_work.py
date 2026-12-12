"""The session-state record of work that keeps running between steps.

Port of ``execution/core/running-work.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, TypedDict

RUNNING_WORK_STATE_KEY = "eve.work"
RUNNING_WORK_VERSION = 1


class RunningWork(TypedDict):
    calls: list[Any]
    tasks: list[Any]


def read_running_work(state: Mapping[str, Any] | None) -> RunningWork:
    raw = None if state is None else state.get(RUNNING_WORK_STATE_KEY)
    if raw is None:
        return {"calls": [], "tasks": []}
    if (
        not isinstance(raw, Mapping)
        or raw.get("version") != RUNNING_WORK_VERSION
        or isinstance(raw.get("version"), bool)
        or ("calls" in raw and not isinstance(raw["calls"], list))
        or ("tasks" in raw and not isinstance(raw["tasks"], list))
    ):
        raise ValueError("Corrupt running-work record: invalid version or shape.")
    return {
        "calls": list(raw["calls"]) if isinstance(raw.get("calls"), list) else [],
        "tasks": list(raw["tasks"]) if isinstance(raw.get("tasks"), list) else [],
    }


def write_running_work(
    state: Mapping[str, Any] | None,
    *,
    calls: Sequence[Any] | None = None,
    tasks: Sequence[Any] | None = None,
) -> dict[str, Any] | None:
    """``writeRunningWork(state, part)``: ``calls``/``tasks`` left ``None`` keep their value."""
    current = read_running_work(state)
    next_calls = current["calls"] if calls is None else list(calls)
    next_tasks = current["tasks"] if tasks is None else list(tasks)
    if len(next_calls) == 0 and len(next_tasks) == 0:
        rest = {key: value for key, value in (state or {}).items() if key != RUNNING_WORK_STATE_KEY}
        return None if len(rest) == 0 else rest
    record: dict[str, Any] = {"version": RUNNING_WORK_VERSION}
    if len(next_calls) > 0:
        record["calls"] = next_calls
    if len(next_tasks) > 0:
        record["tasks"] = next_tasks
    return {**(state or {}), RUNNING_WORK_STATE_KEY: record}
