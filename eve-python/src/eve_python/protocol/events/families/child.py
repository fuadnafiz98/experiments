"""The ``child`` family: child sessions (subagents, remote agents) this session opened.

Port of ``protocol/session-events/families/child.ts`` (upstream-eve/packages/eve/src).

Lifecycle, keyed by the child's ``sessionId``:

- ``child.opened`` introduces the child, with its ``owner`` (``{callId}`` or ``{taskId}``), its
  ``name``, and ``stream``, the route that serves its stream (its own, or the parent-origin proxy
  for a remote child). The child's own lifecycle lives in its own stream; a child has no
  terminal fact here.
- ``child.sent`` records a delivery the child accepted for one of this session's calls:
  ``childDeliveryId`` is the delivery's id in the child's stream.
"""

from typing import Literal, NotRequired, TypedDict

from eve_python.protocol.events.common import conforming, envelope_of, id
from eve_python.protocol.events.envelope import Scope, envelope
from eve_python.protocol.schema import Obj, Str, Union


class CallChildOwner(TypedDict):
    callId: str


class TaskChildOwner(TypedDict):
    taskId: str


type ChildOwner = CallChildOwner | TaskChildOwner


class ChildOpenedData(TypedDict):
    sessionId: str
    owner: ChildOwner
    name: str
    stream: str


class ChildSentData(TypedDict):
    sessionId: str
    childDeliveryId: str
    callId: str


class ChildOpened(TypedDict):
    type: Literal["child.opened"]
    scope: NotRequired[Scope]
    data: ChildOpenedData


class ChildSent(TypedDict):
    type: Literal["child.sent"]
    scope: NotRequired[Scope]
    data: ChildSentData


type ChildFact = ChildOpened | ChildSent


def child_opened(
    *, session_id: str, owner: ChildOwner, name: str, stream: str, scope: Scope | None = None
) -> ChildOpened:
    """``child.opened``. ``stream`` is a route path such as
    ``/eve/v1/session/<child>/stream``."""
    data = {"name": name, "owner": owner, "sessionId": session_id, "stream": stream}
    return envelope("child.opened", data, scope)  # type: ignore[return-value]


def child_sent(
    *, session_id: str, child_delivery_id: str, call_id: str, scope: Scope | None = None
) -> ChildSent:
    """``child.sent``."""
    data = {"callId": call_id, "childDeliveryId": child_delivery_id, "sessionId": session_id}
    return envelope("child.sent", data, scope)  # type: ignore[return-value]


CHILD_SCHEMAS = {
    "child.opened": envelope_of(
        "child.opened",
        conforming(
            ChildOpenedData,
            Obj(
                {
                    "name": Str(),
                    "owner": Union(Obj({"callId": id}), Obj({"taskId": id})),
                    "sessionId": id,
                    "stream": Str(),
                }
            ),
        ),
    ),
    "child.sent": envelope_of(
        "child.sent",
        conforming(ChildSentData, Obj({"callId": id, "childDeliveryId": id, "sessionId": id})),
    ),
}
