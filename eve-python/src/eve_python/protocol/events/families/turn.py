"""The ``turn`` family: one unit of the agent's work in answer to input.

Port of ``protocol/session-events/families/turn.ts`` (upstream-eve/packages/eve/src).

Lifecycle, keyed by ``turnId``:

- ``turn.started`` introduces it, with its ``cause`` (usually ``{deliveryId}``) and ``follows``,
  the turn whose context it continues (``null`` for the first turn or after a clear). At most one
  turn is open at a time.
- ``turn.paused`` updates it: the turn waits on the interactions in ``awaiting``, each open and
  under the turn. Written in the commit that leaves the turn waiting, and again when someone new
  is asked. Nothing announces the turn going on: its next model run or consumed delivery does.
- ``turn.settled`` ends it with an outcome: ``completed``, ``failed`` or ``cancelled``. ``reply``
  lists the content parts that answer the turn. Every run, call, change, interaction and
  delivery under the turn must be closed by the same commit.
"""

from typing import Literal, NotRequired, TypedDict

from eve_python.protocol.events.common import cause as cause_schema
from eve_python.protocol.events.common import conforming, envelope_of, error_info, id, known
from eve_python.protocol.events.envelope import Cause, ErrorInfo, Scope, envelope, put
from eve_python.protocol.events.families.session import TraceContext, trace_context_schema
from eve_python.protocol.schema import Arr, Obj


class TurnStartedData(TypedDict):
    turnId: str
    cause: Cause
    follows: str | None
    trace: NotRequired[TraceContext]


class Awaited(TypedDict):
    interactionId: str


class TurnPausedData(TypedDict):
    turnId: str
    awaiting: list[Awaited]


TurnOutcome = Literal["completed", "failed", "cancelled"]


class TurnSettledData(TypedDict):
    turnId: str
    outcome: TurnOutcome
    reply: NotRequired[list[str]]
    cause: NotRequired[Cause]
    error: NotRequired[ErrorInfo]


class TurnStarted(TypedDict):
    type: Literal["turn.started"]
    scope: NotRequired[Scope]
    data: TurnStartedData


class TurnPaused(TypedDict):
    type: Literal["turn.paused"]
    scope: NotRequired[Scope]
    data: TurnPausedData


class TurnSettled(TypedDict):
    type: Literal["turn.settled"]
    scope: NotRequired[Scope]
    data: TurnSettledData


type TurnFact = TurnStarted | TurnPaused | TurnSettled


def turn_started(
    *,
    turn_id: str,
    cause: Cause,
    follows: str | None,
    trace: TraceContext | None = None,
    scope: Scope | None = None,
) -> TurnStarted:
    """``turn.started``. ``follows`` is always written; ``None`` becomes ``null``."""
    data: dict[str, object] = {"cause": cause, "follows": follows}
    put(data, "trace", trace)
    data["turnId"] = turn_id
    return envelope("turn.started", data, scope)  # type: ignore[return-value]


def turn_paused(
    *, turn_id: str, awaiting: list[str], scope: Scope | None = None
) -> TurnPaused:
    """``turn.paused``. ``awaiting`` lists interaction ids; each becomes ``{interactionId}``."""
    data = {"awaiting": [{"interactionId": i} for i in awaiting], "turnId": turn_id}
    return envelope("turn.paused", data, scope)  # type: ignore[return-value]


def turn_settled(
    *,
    turn_id: str,
    outcome: TurnOutcome,
    reply: list[str] | None = None,
    cause: Cause | None = None,
    error: ErrorInfo | None = None,
    scope: Scope | None = None,
) -> TurnSettled:
    """``turn.settled``: terminal. eve writes ``reply`` only when it is non-empty."""
    data: dict[str, object] = {}
    put(data, "cause", cause)
    put(data, "error", error)
    data["outcome"] = outcome
    put(data, "reply", reply)
    data["turnId"] = turn_id
    return envelope("turn.settled", data, scope)  # type: ignore[return-value]


TURN_SCHEMAS = {
    "turn.paused": envelope_of(
        "turn.paused",
        conforming(
            TurnPausedData,
            Obj({"awaiting": Arr(Obj({"interactionId": id})), "turnId": id}),
        ),
    ),
    "turn.settled": envelope_of(
        "turn.settled",
        conforming(
            TurnSettledData,
            Obj(
                {
                    "cause": cause_schema.optional(),
                    "error": error_info.optional(),
                    "outcome": known(),
                    "reply": Arr(id).optional(),
                    "turnId": id,
                }
            ),
        ),
    ),
    "turn.started": envelope_of(
        "turn.started",
        conforming(
            TurnStartedData,
            Obj(
                {
                    "cause": cause_schema,
                    "follows": id.nullable(),
                    "trace": trace_context_schema.optional(),
                    "turnId": id,
                }
            ),
        ),
    ),
}
