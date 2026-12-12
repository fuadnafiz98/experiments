"""The ``session`` family: the stream itself.

Port of ``protocol/session-events/families/session.ts`` (upstream-eve/packages/eve/src).

Lifecycle: ``session.started`` is the first fact of every stream and introduces the session.
``session.ended`` is terminal: no fact or progress record may follow it, and every entity still
open when it is written must be closed in the same commit. It has no id field: a stream holds
exactly one session.

Outcomes of ``session.ended``: ``completed``, ``failed``. A failed session names what failed in
``cause`` (such as the ``{turnId}`` it failed in) and carries the ``error``; that turn settles
``cancelled`` without an error of its own.
"""

from typing import Literal, NotRequired, TypedDict

from eve_python.protocol.events.common import cause as cause_schema
from eve_python.protocol.events.common import conforming, envelope_of, error_info, id, known
from eve_python.protocol.events.envelope import Cause, ErrorInfo, Scope, envelope, put
from eve_python.protocol.schema import Num, Obj, Str


class RuntimeBuild(TypedDict, total=False):
    deployedAt: str
    gitBranch: str
    gitSha: str


class RuntimeIdentity(TypedDict):
    """The eve instance serving a session, for eval reporters."""

    agentId: str
    agentName: NotRequired[str]
    eveVersion: str
    build: NotRequired[RuntimeBuild]


class TraceContext(TypedDict):
    """W3C trace coordinates."""

    traceId: str
    spanId: str
    traceFlags: int


class SessionParent(TypedDict):
    sessionId: str
    callId: str


class SessionPredecessor(TypedDict):
    sessionId: str


class SessionStartedData(TypedDict):
    parent: NotRequired[SessionParent]
    predecessor: NotRequired[SessionPredecessor]
    runtime: NotRequired[RuntimeIdentity]
    trace: NotRequired[TraceContext]


SessionOutcome = Literal["completed", "failed"]


class SessionEndedData(TypedDict):
    outcome: SessionOutcome
    cause: NotRequired[Cause]
    error: NotRequired[ErrorInfo]


class SessionStarted(TypedDict):
    type: Literal["session.started"]
    scope: NotRequired[Scope]
    data: SessionStartedData


class SessionEnded(TypedDict):
    type: Literal["session.ended"]
    scope: NotRequired[Scope]
    data: SessionEndedData


type SessionFact = SessionStarted | SessionEnded


def runtime_identity(
    *,
    agent_id: str,
    eve_version: str,
    agent_name: str | None = None,
    deployed_at: str | None = None,
    git_branch: str | None = None,
    git_sha: str | None = None,
) -> RuntimeIdentity:
    out: dict[str, object] = {"agentId": agent_id}
    put(out, "agentName", agent_name)
    build: dict[str, object] = {}
    put(build, "deployedAt", deployed_at)
    put(build, "gitBranch", git_branch)
    put(build, "gitSha", git_sha)
    if build:
        out["build"] = build
    out["eveVersion"] = eve_version
    return out  # type: ignore[return-value]


def trace_context(*, trace_id: str, span_id: str, trace_flags: int) -> TraceContext:
    return {"spanId": span_id, "traceFlags": trace_flags, "traceId": trace_id}


def session_started(
    *,
    parent: SessionParent | None = None,
    predecessor: SessionPredecessor | None = None,
    runtime: RuntimeIdentity | None = None,
    trace: TraceContext | None = None,
    scope: Scope | None = None,
) -> SessionStarted:
    """``session.started``. ``parent`` is ``{sessionId, callId}`` for a child session."""
    data: dict[str, object] = {}
    put(data, "parent", parent)
    put(data, "predecessor", predecessor)
    put(data, "runtime", runtime)
    put(data, "trace", trace)
    return envelope("session.started", data, scope)  # type: ignore[return-value]


def session_ended(
    *,
    outcome: SessionOutcome,
    cause: Cause | None = None,
    error: ErrorInfo | None = None,
    scope: Scope | None = None,
) -> SessionEnded:
    """``session.ended``: terminal for the whole stream."""
    data: dict[str, object] = {}
    put(data, "cause", cause)
    put(data, "error", error)
    data["outcome"] = outcome
    return envelope("session.ended", data, scope)  # type: ignore[return-value]


trace_context_schema = conforming(
    TraceContext, Obj({"spanId": Str(), "traceFlags": Num(integer=True), "traceId": Str()})
)

_session_started_data = conforming(
    SessionStartedData,
    Obj(
        {
            "parent": Obj({"callId": id, "sessionId": id}).optional(),
            "predecessor": Obj({"sessionId": id}).optional(),
            "runtime": conforming(
                RuntimeIdentity,
                Obj(
                    {
                        "agentId": Str(),
                        "agentName": Str().optional(),
                        "build": Obj(
                            {
                                "deployedAt": Str().optional(),
                                "gitBranch": Str().optional(),
                                "gitSha": Str().optional(),
                            }
                        ).optional(),
                        "eveVersion": Str(),
                    }
                ),
            ).optional(),
            "trace": trace_context_schema.optional(),
        }
    ),
)

_session_ended_data = conforming(
    SessionEndedData,
    Obj(
        {
            "cause": cause_schema.optional(),
            "error": error_info.optional(),
            "outcome": known(),
        }
    ),
)

SESSION_SCHEMAS = {
    "session.ended": envelope_of("session.ended", _session_ended_data),
    "session.started": envelope_of("session.started", _session_started_data),
}
