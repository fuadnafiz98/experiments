"""The session-state registry of workflow tool runs a turn waits on.

Port of ``execution/core/workflow-tool-runs.ts`` (upstream-eve/packages/eve/src). The registry is
plain session state, so it is ported whole; starting and resuming workflow tool runs (roadmap
3.x) lives in the continuation drivers, which eve-python does not register.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any, TypedDict

from eve_python.execution.core.running_work import read_running_work, write_running_work
from eve_python.kernel.continuation import ContinuationSummary


class WorkflowToolRunOrigin(TypedDict):
    turnId: str
    stepIndex: int


class WorkflowToolRunAddress(TypedDict):
    runId: str
    hookToken: str


class BlockingWorkflowToolRun(TypedDict):
    callId: str
    toolName: str
    origin: WorkflowToolRunOrigin
    address: WorkflowToolRunAddress


_MAX_SAFE_INTEGER = 2**53 - 1


def _non_empty(value: Any) -> bool:
    return isinstance(value, str) and len(value) > 0


def _is_workflow_tool_run(value: Any) -> bool:
    if not isinstance(value, Mapping):
        return False
    origin = value.get("origin")
    address = value.get("address")
    step_index = origin.get("stepIndex") if isinstance(origin, Mapping) else None
    return (
        _non_empty(value.get("callId"))
        and _non_empty(value.get("toolName"))
        and isinstance(origin, Mapping)
        and _non_empty(origin.get("turnId"))
        and isinstance(step_index, (int, float))
        and not isinstance(step_index, bool)
        and float(step_index).is_integer()
        and abs(step_index) <= _MAX_SAFE_INTEGER
        and step_index >= 0
        and isinstance(address, Mapping)
        and _non_empty(address.get("runId"))
        and _non_empty(address.get("hookToken"))
    )


def _parse_runs(value: Sequence[Any]) -> list[BlockingWorkflowToolRun]:
    if not all(_is_workflow_tool_run(entry) for entry in value):
        raise ValueError("Corrupt workflow tool run registry: invalid run.")
    identities: set[str] = set()
    for entry in value:
        identity = json.dumps([entry["origin"]["turnId"], entry["callId"]])
        if identity in identities:
            raise ValueError("Corrupt workflow tool run registry: Run identities must be unique.")
        identities.add(identity)
    return [_copy_run(entry) for entry in value]


def _copy_run(entry: Mapping[str, Any]) -> BlockingWorkflowToolRun:
    return {  # type: ignore[return-value]
        **entry,  # type: ignore[typeddict-item]
        "origin": {**entry["origin"]},
        "address": {**entry["address"]},
    }


def _read_runs(state: Mapping[str, Any] | None) -> list[BlockingWorkflowToolRun]:
    return _parse_runs(read_running_work(state)["calls"])


def _write_runs(
    state: Mapping[str, Any] | None, runs: Sequence[BlockingWorkflowToolRun]
) -> dict[str, Any] | None:
    return write_running_work(state, calls=_parse_runs(runs))


def _with_state[T: Mapping[str, Any]](session: T, state: Mapping[str, Any] | None) -> T:
    out: Any = {**session, "state": state}
    if state is None:
        # ``{ ...session, state: undefined }``: JSON drops the key.
        del out["state"]
    return out  # type: ignore[no-any-return]


def get_blocking_workflow_tool_runs(
    state: Mapping[str, Any] | None, turn_id: str | None = None
) -> list[BlockingWorkflowToolRun]:
    return [
        entry
        for entry in _read_runs(state)
        if turn_id is None or entry["origin"]["turnId"] == turn_id
    ]


def register_workflow_tool_run[T: Mapping[str, Any]](
    session: T, entry: BlockingWorkflowToolRun
) -> T:
    runs = list(_read_runs(session.get("state")))
    index = next(
        (
            i
            for i, candidate in enumerate(runs)
            if candidate["origin"]["turnId"] == entry["origin"]["turnId"]
            and candidate["callId"] == entry["callId"]
        ),
        -1,
    )
    previous = runs[index] if index >= 0 else None
    if previous is not None and previous["toolName"] != entry["toolName"]:
        raise ValueError("Replayed invocation changed its tool identity.")
    if previous is None:
        runs.append(entry)
    else:
        runs[index] = {  # type: ignore[typeddict-item]
            **previous,
            **entry,
            "origin": previous["origin"],
            "address": {**previous["address"], **entry["address"]},
        }
    return _with_state(session, _write_runs(session.get("state"), runs))


def remove_blocking_workflow_tool_runs[T: Mapping[str, Any]](
    session: T, turn_id: str, call_id: str | None = None
) -> T:
    entries = _read_runs(session.get("state"))
    remaining = [
        entry
        for entry in entries
        if entry["origin"]["turnId"] != turn_id
        or (call_id is not None and entry["callId"] != call_id)
    ]
    if len(remaining) == len(entries):
        return session
    return _with_state(session, _write_runs(session.get("state"), remaining))


def find_blocking_workflow_tool_run(
    state: Mapping[str, Any] | None, call_id: str, turn_id: str | None = None
) -> BlockingWorkflowToolRun | None:
    candidates = [
        entry
        for entry in get_blocking_workflow_tool_runs(state, turn_id)
        if entry["callId"] == call_id
    ]
    return candidates[0] if len(candidates) == 1 else None


def is_inbox_tool_result_from_recorded_workflow_tool_run(
    state: Mapping[str, Any] | None, result: Mapping[str, Any]
) -> bool:
    record = find_blocking_workflow_tool_run(state, result["callId"])
    return record is not None and record["toolName"] == result["toolName"]


def workflow_tool_continuations(
    state: Mapping[str, Any] | None, turn_id: str | None = None
) -> list[ContinuationSummary]:
    return [
        {
            "callId": entry["callId"],
            "kind": "workflow-tool",
            "onSteer": "keep",
            "version": 1,
            "waiting": {"hookTokens": [entry["address"]["hookToken"]]},
        }
        for entry in get_blocking_workflow_tool_runs(state, turn_id)
    ]
