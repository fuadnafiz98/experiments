"""The ``context`` family: changes to the conversation's context (compaction, clear).

Port of ``protocol/session-events/families/context.ts`` (upstream-eve/packages/eve/src).

Lifecycle, keyed by ``changeId``:

- ``context.started`` introduces a change of ``kind`` ``compaction`` or ``clear`` (open). A
  threshold compaction names the ``turnId`` it ran in and its ``trigger``; a manual change names
  the control delivery in ``cause``. A compaction's summary is a model run owned by
  ``{changeId}``.
- ``context.settled`` ends it with an outcome: ``completed``, ``failed``, ``cancelled`` or
  ``interrupted``. ``selects`` is the effect on the conversation: ``null`` empties it until the
  next turn, ``{turnId}`` selects that turn, absent leaves it unchanged.
"""

from typing import Literal, NotRequired, TypedDict

from eve_python.protocol.events.common import cause as cause_schema
from eve_python.protocol.events.common import conforming, envelope_of, error_info, id, known
from eve_python.protocol.events.envelope import Cause, ErrorInfo, Scope, envelope, put
from eve_python.protocol.schema import Num, Obj, Str

ContextKind = str
"""Open: ``compaction`` and ``clear`` today."""


class Trigger(TypedDict):
    inputTokens: int


class Selection(TypedDict):
    turnId: str


class ContextStartedData(TypedDict):
    changeId: str
    kind: ContextKind
    turnId: NotRequired[str]
    cause: NotRequired[Cause]
    trigger: NotRequired[Trigger]


ContextOutcome = Literal["completed", "failed", "cancelled", "interrupted"]


class ContextSettledData(TypedDict):
    changeId: str
    kind: ContextKind
    outcome: ContextOutcome
    selects: NotRequired[Selection | None]
    error: NotRequired[ErrorInfo]


class ContextStarted(TypedDict):
    type: Literal["context.started"]
    scope: NotRequired[Scope]
    data: ContextStartedData


class ContextSettled(TypedDict):
    type: Literal["context.settled"]
    scope: NotRequired[Scope]
    data: ContextSettledData


type ContextFact = ContextStarted | ContextSettled


class _Unchanged:
    def __repr__(self) -> str:
        return "UNCHANGED"


UNCHANGED = _Unchanged()
"""``context_settled(selects=UNCHANGED)``, the default, leaves ``selects`` out."""


def context_started(
    *,
    change_id: str,
    kind: ContextKind,
    turn_id: str | None = None,
    cause: Cause | None = None,
    trigger_input_tokens: int | None = None,
    scope: Scope | None = None,
) -> ContextStarted:
    """``context.started``. ``trigger_input_tokens`` is written as ``trigger.inputTokens``."""
    data: dict[str, object] = {}
    put(data, "cause", cause)
    data["changeId"] = change_id
    data["kind"] = kind
    if trigger_input_tokens is not None:
        data["trigger"] = {"inputTokens": trigger_input_tokens}
    put(data, "turnId", turn_id)
    return envelope("context.started", data, scope)  # type: ignore[return-value]


def context_settled(
    *,
    change_id: str,
    kind: ContextKind,
    outcome: ContextOutcome,
    selects: Selection | None | _Unchanged = UNCHANGED,
    error: ErrorInfo | None = None,
    scope: Scope | None = None,
) -> ContextSettled:
    """``context.settled``: terminal. ``selects=None`` writes ``null`` (a clear empties the
    conversation); ``{"turnId": ...}`` selects that turn; ``UNCHANGED`` leaves it out."""
    data: dict[str, object] = {"changeId": change_id}
    put(data, "error", error)
    data["kind"] = kind
    data["outcome"] = outcome
    if not isinstance(selects, _Unchanged):
        data["selects"] = selects
    return envelope("context.settled", data, scope)  # type: ignore[return-value]


CONTEXT_SCHEMAS = {
    "context.settled": envelope_of(
        "context.settled",
        conforming(
            ContextSettledData,
            Obj(
                {
                    "changeId": id,
                    "error": error_info.optional(),
                    "kind": Str(),
                    "outcome": known(),
                    "selects": Obj({"turnId": id}).nullable().optional(),
                }
            ),
        ),
    ),
    "context.started": envelope_of(
        "context.started",
        conforming(
            ContextStartedData,
            Obj(
                {
                    "cause": cause_schema.optional(),
                    "changeId": id,
                    "kind": Str(),
                    "trigger": Obj(
                        {"inputTokens": Num(integer=True, nonnegative=True)}
                    ).optional(),
                    "turnId": id.optional(),
                }
            ),
        ),
    ),
}
