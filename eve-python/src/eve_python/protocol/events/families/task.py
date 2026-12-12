"""The ``task`` family: work a call started that runs on its own, such as a subagent.

Port of ``protocol/session-events/families/task.ts`` (upstream-eve/packages/eve/src).

Lifecycle, keyed by ``taskId``:

- ``task.started`` introduces it, with the call that started it (``startedBy``), its ``kind``
  (``agent`` for a subagent, ``tool`` for an authored tool; open) and ``name``. The starting call
  also gets ``call.started {taskId}``.
- ``task.ended`` ends it once with an outcome: ``completed``, ``failed`` or ``cancelled``. The
  calls it serves settle separately with ``call.settled``; no ``call.started`` may name an ended
  task. ``reason`` is open (``task-cancel``, ``turn-cancelled``, ``session-ended``).
"""

from typing import Literal, NotRequired, TypedDict

from eve_python.protocol.events.common import conforming, envelope_of, error_info, id, known
from eve_python.protocol.events.envelope import ErrorInfo, Scope, envelope, put
from eve_python.protocol.schema import Obj, Str


class StartedBy(TypedDict):
    callId: str


class TaskStartedData(TypedDict):
    taskId: str
    startedBy: StartedBy
    kind: str
    name: str


TaskOutcome = Literal["completed", "failed", "cancelled"]


class TaskEndedData(TypedDict):
    taskId: str
    outcome: TaskOutcome
    reason: NotRequired[str]
    error: NotRequired[ErrorInfo]


class TaskStarted(TypedDict):
    type: Literal["task.started"]
    scope: NotRequired[Scope]
    data: TaskStartedData


class TaskEnded(TypedDict):
    type: Literal["task.ended"]
    scope: NotRequired[Scope]
    data: TaskEndedData


type TaskFact = TaskStarted | TaskEnded


def task_started(
    *, task_id: str, started_by: str, kind: str, name: str, scope: Scope | None = None
) -> TaskStarted:
    """``task.started``. ``started_by`` is the call id, written as ``{callId}``."""
    data = {"kind": kind, "name": name, "startedBy": {"callId": started_by}, "taskId": task_id}
    return envelope("task.started", data, scope)  # type: ignore[return-value]


def task_ended(
    *,
    task_id: str,
    outcome: TaskOutcome,
    reason: str | None = None,
    error: ErrorInfo | None = None,
    scope: Scope | None = None,
) -> TaskEnded:
    """``task.ended``: terminal."""
    data: dict[str, object] = {}
    put(data, "error", error)
    data["outcome"] = outcome
    put(data, "reason", reason)
    data["taskId"] = task_id
    return envelope("task.ended", data, scope)  # type: ignore[return-value]


TASK_SCHEMAS = {
    "task.ended": envelope_of(
        "task.ended",
        conforming(
            TaskEndedData,
            Obj(
                {
                    "error": error_info.optional(),
                    "outcome": known(),
                    "reason": Str().optional(),
                    "taskId": id,
                }
            ),
        ),
    ),
    "task.started": envelope_of(
        "task.started",
        conforming(
            TaskStartedData,
            Obj(
                {
                    "kind": Str(),
                    "name": Str(),
                    "startedBy": Obj({"callId": id}),
                    "taskId": id,
                }
            ),
        ),
    ),
}
