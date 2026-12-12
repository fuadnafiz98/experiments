"""Reading interactions back out of a session view: open requests, sign-ins, the prompt queue.

Port of ``protocol/session-projection/reader.ts`` (upstream-eve/packages/eve/src).
"""

from collections.abc import Callable
from typing import Any, NotRequired, TypedDict

from eve_python.protocol.projection.selectors import answered_interaction_ids, open_interactions
from eve_python.protocol.projection.tables import Row, SessionView

SUPERSEDED_BY_MESSAGE = "superseded-by-message"


class AskedCall(TypedDict):
    """The call an interaction asks about."""

    callId: str
    name: str
    input: NotRequired[Any]


def asked_call(view: SessionView, row: Row) -> AskedCall | None:
    origin = row.get("origin")
    if origin is not None:
        call: AskedCall = origin["call"]
        return call
    if "callId" not in row["subject"]:
        return None
    found = view["calls"].get(row["subject"]["callId"])
    if found is None:
        return None
    if "input" not in found:
        return {"callId": found["callId"], "name": found["capability"]["name"]}
    return {"callId": found["callId"], "input": found["input"], "name": found["capability"]["name"]}


def open_requests(view: SessionView | None) -> list[Row]:
    if view is None:
        return []
    return [row for row in open_interactions(view) if row["request"]["kind"] != "sign-in"]


def open_sign_ins(view: SessionView | None) -> list[Row]:
    return [] if view is None else open_interactions(view, kind="sign-in")


def prompt_queue_head(
    view: SessionView, answered: Callable[[str], bool] = lambda _id: False
) -> Row | None:
    admitted = answered_interaction_ids(view)
    open = [
        row
        for row in open_requests(view)
        if not answered(row["interactionId"]) and row["interactionId"] not in admitted
    ]
    for row in open:
        if row["request"]["kind"] == "budget":
            return row
    return open[0] if open else None
