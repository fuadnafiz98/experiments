"""The ``usage`` family: tokens and cost spent.

Port of ``protocol/session-events/families/usage.ts`` (upstream-eve/packages/eve/src).

``usage.recorded`` is a record with no lifecycle. ``owner`` names what spent it (``{runId}``,
``{callId}`` for a delegated child's usage, ``{changeId}``), and is absent for usage nothing
owns. ``kind`` is open: ``model`` today (eve also writes ``delegated-late``). eve writes a run's
usage right after its ``model.settled``, in the same commit.
"""

from typing import Literal, NotRequired, TypedDict

from eve_python.protocol.events.common import conforming, envelope_of, id
from eve_python.protocol.events.common import usage as usage_schema
from eve_python.protocol.events.envelope import Scope, Usage, envelope, put
from eve_python.protocol.schema import Obj, Str, Union


class RunUsageOwner(TypedDict):
    runId: str


class CallUsageOwner(TypedDict):
    callId: str


class ChangeUsageOwner(TypedDict):
    changeId: str


type UsageOwner = RunUsageOwner | CallUsageOwner | ChangeUsageOwner


class UsageRecordedData(TypedDict):
    owner: NotRequired[UsageOwner]
    kind: str
    usage: Usage


class UsageRecorded(TypedDict):
    type: Literal["usage.recorded"]
    scope: NotRequired[Scope]
    data: UsageRecordedData


type UsageFact = UsageRecorded


def usage_recorded(
    *,
    usage: Usage,
    kind: str = "model",
    owner: UsageOwner | None = None,
    scope: Scope | None = None,
) -> UsageRecorded:
    """``usage.recorded``. Build ``usage`` with :func:`eve_python.protocol.events.usage`."""
    data: dict[str, object] = {"kind": kind}
    put(data, "owner", owner)
    data["usage"] = usage
    return envelope("usage.recorded", data, scope)  # type: ignore[return-value]


USAGE_SCHEMAS = {
    "usage.recorded": envelope_of(
        "usage.recorded",
        conforming(
            UsageRecordedData,
            Obj(
                {
                    "kind": Str(),
                    "owner": Union(
                        Obj({"runId": id}), Obj({"callId": id}), Obj({"changeId": id})
                    ).optional(),
                    "usage": usage_schema,
                }
            ),
        ),
    ),
}
