"""The ``model`` family: model runs, one model step each.

Port of ``protocol/session-events/families/model.ts`` (upstream-eve/packages/eve/src).

Lifecycle, keyed by ``runId``:

- ``model.requested`` introduces a run for its ``owner``: ``{turnId}``, or ``{changeId}`` for a
  context change's summary.
- ``model.started`` updates it once per attempt at the provider call, with the ``modelId`` and
  ``attempt`` (0 for the first; a run that replaces one a retry gave up continues the count).
  Attempts increase strictly.
- ``model.retried`` updates it: ``attempt`` (the current one) failed with ``error`` and the same
  run tries again with a later ``model.started``.
- ``model.settled`` ends it with an outcome: ``completed``, ``failed``, ``interrupted`` or
  ``abandoned`` (the attempt's output is void; readers drop its text). ``finishReason`` is the
  provider's, as an open string.

Content parts and calls a run writes name it (``content.completed.runId``, call owner
``{runId}``); the run's usage is a separate ``usage.recorded`` with owner ``{runId}``.
"""

from typing import Literal, NotRequired, TypedDict

from eve_python.protocol.events.common import conforming, envelope_of, error_info, id, known
from eve_python.protocol.events.envelope import ErrorInfo, Scope, envelope, put
from eve_python.protocol.schema import Num, Obj, Str, Union


class TurnModelOwner(TypedDict):
    turnId: str


class ChangeModelOwner(TypedDict):
    changeId: str


type ModelOwner = TurnModelOwner | ChangeModelOwner


class ModelRequestedData(TypedDict):
    runId: str
    owner: ModelOwner


class ModelStartedData(TypedDict):
    runId: str
    modelId: str
    attempt: int


class ModelRetriedData(TypedDict):
    runId: str
    attempt: int
    error: ErrorInfo


ModelOutcome = Literal["completed", "failed", "interrupted", "abandoned"]


class ModelSettledData(TypedDict):
    runId: str
    outcome: ModelOutcome
    finishReason: NotRequired[str]
    generationId: NotRequired[str]
    error: NotRequired[ErrorInfo]


class ModelRequested(TypedDict):
    type: Literal["model.requested"]
    scope: NotRequired[Scope]
    data: ModelRequestedData


class ModelStarted(TypedDict):
    type: Literal["model.started"]
    scope: NotRequired[Scope]
    data: ModelStartedData


class ModelRetried(TypedDict):
    type: Literal["model.retried"]
    scope: NotRequired[Scope]
    data: ModelRetriedData


class ModelSettled(TypedDict):
    type: Literal["model.settled"]
    scope: NotRequired[Scope]
    data: ModelSettledData


type ModelFact = ModelRequested | ModelStarted | ModelRetried | ModelSettled


def model_requested(
    *, run_id: str, owner: ModelOwner, scope: Scope | None = None
) -> ModelRequested:
    """``model.requested``. ``owner`` is ``{"turnId": ...}`` or ``{"changeId": ...}``."""
    return envelope("model.requested", {"owner": owner, "runId": run_id}, scope)  # type: ignore[return-value]


def model_started(
    *, run_id: str, model_id: str, attempt: int, scope: Scope | None = None
) -> ModelStarted:
    """``model.started``: one attempt at the provider call begins."""
    data = {"attempt": attempt, "modelId": model_id, "runId": run_id}
    return envelope("model.started", data, scope)  # type: ignore[return-value]


def model_retried(
    *, run_id: str, attempt: int, error: ErrorInfo, scope: Scope | None = None
) -> ModelRetried:
    """``model.retried``: ``attempt`` failed and the run tries again."""
    data = {"attempt": attempt, "error": error, "runId": run_id}
    return envelope("model.retried", data, scope)  # type: ignore[return-value]


def model_settled(
    *,
    run_id: str,
    outcome: ModelOutcome,
    finish_reason: str | None = None,
    generation_id: str | None = None,
    error: ErrorInfo | None = None,
    scope: Scope | None = None,
) -> ModelSettled:
    """``model.settled``: terminal."""
    data: dict[str, object] = {}
    put(data, "error", error)
    put(data, "finishReason", finish_reason)
    put(data, "generationId", generation_id)
    data["outcome"] = outcome
    data["runId"] = run_id
    return envelope("model.settled", data, scope)  # type: ignore[return-value]


_attempt = Num(integer=True, nonnegative=True)
_owner = Union(Obj({"turnId": id}), Obj({"changeId": id}))

MODEL_SCHEMAS = {
    "model.requested": envelope_of(
        "model.requested",
        conforming(ModelRequestedData, Obj({"owner": _owner, "runId": id})),
    ),
    "model.retried": envelope_of(
        "model.retried",
        conforming(ModelRetriedData, Obj({"attempt": _attempt, "error": error_info, "runId": id})),
    ),
    "model.settled": envelope_of(
        "model.settled",
        conforming(
            ModelSettledData,
            Obj(
                {
                    "error": error_info.optional(),
                    "finishReason": Str().optional(),
                    "generationId": Str().optional(),
                    "outcome": known(),
                    "runId": id,
                }
            ),
        ),
    ),
    "model.started": envelope_of(
        "model.started",
        conforming(ModelStartedData, Obj({"attempt": _attempt, "modelId": Str(), "runId": id})),
    ),
}
