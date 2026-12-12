"""The receipt of an accepted command, and the schema of the HTTP body that carries it.

Port of ``protocol/delivery.ts`` (upstream-eve/packages/eve/src).
"""

from typing import NotRequired, TypedDict

from eve_python.protocol.schema import Lit, Obj, Str


class DeliveryReceipt(TypedDict):
    """The data-only part of an accepted command."""

    sessionId: str
    deliveryId: str
    inbox: NotRequired[str]
    """Opaque; a client stores it with the session and sends it back as ``inbox``."""


DELIVERY_RESPONSE_SCHEMA = Obj(
    {"ok": Lit(True), "sessionId": Str(min_length=1), "deliveryId": Str(min_length=1)}
)
"""What eve's client accepts from a control route (cancel, clear, compact, end). Extra keys,
such as ``inbox``, are allowed."""
