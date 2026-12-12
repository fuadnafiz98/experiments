"""The session view a transition reads: the turn state, the projection, and the hitl records.

Port of ``harness/session-machine/view.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Set
from typing import Any, NotRequired, TypedDict

from eve_python.harness.authorization import AuthorizationChallenge
from eve_python.harness.session_machine.state import (
    ApprovalAsk,
    ApprovedCall,
    Batch,
    StepCoordinates,
    TurnState,
    Work,
    WorkPhase,
    read_turn_state,
)
from eve_python.harness.session_machine.suspended_steps import (
    batch_approval_asks,
    batch_continuations,
    batch_pending_task_tool_calls,
    batch_running_tasks,
)
from eve_python.harness.types import HarnessStepInput
from eve_python.kernel.session_state import SESSION_STATE_KEYS
from eve_python.protocol.projection import (
    SessionProjection,
    active_turn_id_of,
    initial_session_projection,
    open_run_of,
    turn_coordinates,
)
from eve_python.protocol.projection.reader import open_requests
from eve_python.protocol.projection.selectors import interaction_owner
from eve_python.protocol.task_calls import TaskToolCall

__all__ = [
    "SESSION_PROJECTION_STATE_KEY",
    "ApprovalAsk",
    "ApprovedCall",
    "Batch",
    "RuntimeWait",
    "SessionView",
    "StepCoordinates",
    "TurnPosition",
    "TurnState",
    "TurnView",
    "Work",
    "WorkPhase",
    "active_turn_id",
    "batch_approval_asks",
    "batch_continuations",
    "batch_for_request",
    "committed_ending_step",
    "ending_step_keys",
    "is_between_turns",
    "own_open_request_ids",
    "queued_input",
    "runtime_wait",
    "stored_projection",
    "suspended_steps",
    "turn_position",
]

SESSION_PROJECTION_STATE_KEY = SESSION_STATE_KEYS["sessionProjection"]


class TurnView(TurnState):
    continuations: NotRequired[list[dict[str, Any]]]


class SessionView(TypedDict):
    turn: TurnView
    projection: SessionProjection
    relayedRequestIds: Set[str]
    responders: dict[str, Any]
    responderContext: NotRequired[dict[str, list[str]]]
    signIns: list[AuthorizationChallenge]


def stored_projection(state: Mapping[str, Any] | None) -> SessionProjection:
    stored = None if state is None else state.get(SESSION_PROJECTION_STATE_KEY)
    if stored is None:
        return initial_session_projection()
    initial = initial_session_projection()
    view = stored.get("view")
    projection: dict[str, Any] = {
        "counters": stored.get("counters") or initial["counters"],
        "view": initial["view"]
        if view is None
        else ({**view, "data": []} if view.get("data") is None else view),
    }
    if "usageWindow" in stored:
        projection["usageWindow"] = stored["usageWindow"]
    if stored.get("outputStarted") is not None:
        projection["outputStarted"] = stored["outputStarted"]
    out: SessionProjection = projection  # type: ignore[assignment]
    return out


class TurnPosition(TypedDict):
    sessionStarted: bool
    sequence: int
    stepIndex: int
    turnId: str
    assistantOutputStarted: NotRequired[bool]
    runId: NotRequired[str]


def turn_position(projection: SessionProjection) -> TurnPosition:
    coordinates = turn_coordinates(projection)
    turn_id = active_turn_id_of(projection)
    position: TurnPosition = {
        "sessionStarted": projection["view"]["session"]["status"] != "new",
        "sequence": coordinates["sequence"],
        "stepIndex": coordinates["stepIndex"],
        "turnId": "" if turn_id is None else turn_id,
    }
    if turn_id is None:
        return position
    if projection.get("outputStarted") == turn_id:
        position["assistantOutputStarted"] = True
    run_id = open_run_of(projection, turn_id)
    if run_id is not None:
        position["runId"] = run_id
    return position


def active_turn_id(position: Mapping[str, Any]) -> str:
    turn_id: str = position["turnId"]
    return f"turn_{position['sequence']}" if turn_id == "" else turn_id


def is_between_turns(projection: SessionProjection) -> bool:
    return active_turn_id_of(projection) is None


def queued_input(state: Mapping[str, Any] | None) -> HarnessStepInput | None:
    return read_turn_state(state).get("queued")


def suspended_steps(state: Mapping[str, Any] | None) -> list[Batch]:
    """Each parked batch with ``tasks``: its running tasks."""
    return [
        {**batch, "tasks": batch_running_tasks(batch)}  # type: ignore[typeddict-unknown-key]
        for batch in read_turn_state(state)["batches"]
    ]


class RuntimeWait(TypedDict):
    event: StepCoordinates
    callIds: list[str]
    tasks: list[dict[str, Any]]
    taskToolCalls: list[TaskToolCall]


def runtime_wait(state: Mapping[str, Any] | None) -> RuntimeWait | None:
    waiting = []
    for batch in read_turn_state(state)["batches"]:
        tasks = batch_running_tasks(batch)
        task_tool_calls = batch_pending_task_tool_calls(batch)
        if len(tasks) == 0 and len(task_tool_calls) == 0:
            continue
        waiting.append((batch, tasks, task_tool_calls))
    if len(waiting) == 0:
        return None
    tasks = [task for _, entry, _ in waiting for task in entry]
    task_tool_calls = [call for _, _, entry in waiting for call in entry]
    return {
        "callIds": [
            *(task["callId"] for task in tasks),
            *(call["callId"] for call in task_tool_calls),
        ],
        "event": waiting[0][0]["key"],
        "taskToolCalls": task_tool_calls,
        "tasks": tasks,
    }


class BatchRequest(TypedDict):
    batch: Batch
    callId: str
    work: Work


def batch_for_request(view: SessionView, interaction_id: str) -> BatchRequest | None:
    for batch in view["turn"]["batches"]:
        for call_id, work in batch["work"].items():
            if (
                work["phase"]["kind"] == "awaiting_approval"
                and work["phase"]["approval"]["interactionId"] == interaction_id
            ):
                return {"batch": batch, "callId": call_id, "work": work}
    return None


def own_open_request_ids(view: Mapping[str, Any]) -> set[str]:
    tables = view["projection"]["view"]
    return {
        row["interactionId"]
        for row in open_requests(tables)
        if (
            row.get("origin") is None
            or ("callId" in row["subject"] and row["origin"]["sessionId"] not in tables["children"])
        )
        and interaction_owner(tables, row).get("taskId") is None
        and row["interactionId"] not in view["relayedRequestIds"]
    }


def ending_step_keys(view: SessionView) -> set[str]:
    return {
        _step_coordinates_key(batch["key"])
        for batch in view["turn"]["batches"]
        if batch.get("endsTurn") is True
    }


def committed_ending_step(view: SessionView, ending: Set[str]) -> bool:
    if len(ending) == 0:
        return False
    waiting = {_step_coordinates_key(batch["key"]) for batch in view["turn"]["batches"]}
    return any(key not in waiting for key in ending)


def _step_coordinates_key(event: Mapping[str, Any]) -> str:
    return f"{event['turnId']}:{event['sequence']}:{event['stepIndex']}"
