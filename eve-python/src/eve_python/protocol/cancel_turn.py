"""The result of cancelling a turn, as eve's ``Session.cancel`` reports it.

Port of ``protocol/cancel-turn.ts`` (upstream-eve/packages/eve/src). The HTTP cancel route answers
with a delivery receipt instead (see ``docs/design/http-contract.md``); this shape is the
in-process result.
"""

from typing import Literal, TypedDict

from eve_python.protocol.schema import Lit, Obj, Str, Union


class CancelAccepted(TypedDict):
    sessionId: str
    status: Literal["accepted"]


class CancelNoActiveTurn(TypedDict):
    status: Literal["no_active_turn"]


type CancelTurnResult = CancelAccepted | CancelNoActiveTurn

CANCEL_TURN_RESPONSE_SCHEMA = Union(
    Obj(
        {"ok": Lit(True), "sessionId": Str(min_length=1), "status": Lit("accepted")},
        strict=True,
    ),
    Obj({"ok": Lit(True), "status": Lit("no_active_turn")}, strict=True),
)
"""``{ok: true}`` with a :data:`CancelTurnResult`; no other keys."""
