"""The ``delivery`` family: input the session accepted.

Port of ``protocol/session-events/families/delivery.ts`` (upstream-eve/packages/eve/src).

Lifecycle, keyed by ``deliveryId``:

- ``delivery.admitted`` introduces it, with who sent it (``principal``) and from where
  (``source``: a channel, a control, or a callback).
- ``delivery.consumed`` updates it: a turn took it in, with what the person sent (``parts``) and
  any imported ``history``. Only an ``admitted`` delivery can be consumed.
- ``delivery.settled`` ends it with an outcome: ``handled``, ``awaiting-input``, ``applied``,
  ``ignored``, ``refused`` or ``failed``. ``turnId`` names the turn whose reply answers it.
  ``awaiting-input`` announces that the turn waits on a person, like ``turn.paused``.
"""

from typing import Literal, NotRequired, TypedDict

from eve_python.protocol.events.common import (
    conforming,
    envelope_of,
    id,
    json_object,
    json_value,
    known,
    principal,
    user_part,
)
from eve_python.protocol.events.envelope import Principal, Scope, UserPart, envelope, put
from eve_python.protocol.events.json import JsonObject, JsonValue
from eve_python.protocol.schema import Arr, Lit, Never, Num, Obj, Str, Union


class ChannelSource(TypedDict):
    channel: str
    scheduleId: NotRequired[str]
    hook: NotRequired[str]


class ControlSource(TypedDict):
    control: str


class CallbackSource(TypedDict):
    callback: str


type DeliverySource = ChannelSource | ControlSource | CallbackSource
"""Where a delivery came from. The set is open."""


class DeliveryAdmittedData(TypedDict):
    deliveryId: str
    principal: NotRequired[Principal]
    source: NotRequired[DeliverySource]
    reply: NotRequired[Literal[True]]


class ImportedTextPart(TypedDict):
    type: Literal["text"]
    text: str


class ImportedFilePart(TypedDict):
    type: Literal["file"]
    mediaType: str
    filename: NotRequired[str]
    size: NotRequired[int]
    url: NotRequired[str]
    unavailable: NotRequired[Literal[True]]


class ImportedToolPart(TypedDict):
    """A completed tool call eve did not run. Carries exactly one of ``output`` or ``error``."""

    type: Literal["tool"]
    name: str
    input: NotRequired[JsonObject]
    output: NotRequired[JsonValue]
    error: NotRequired[str]


type ImportedPart = ImportedTextPart | ImportedFilePart | ImportedToolPart


class ImportedMessage(TypedDict):
    id: NotRequired[str]
    role: Literal["user", "assistant"]
    text: str
    parts: NotRequired[list[ImportedPart]]


class DeliveryConsumedData(TypedDict):
    deliveryId: str
    turnId: str
    parts: list[UserPart]
    history: NotRequired[list[ImportedMessage]]


DeliveryOutcome = Literal["handled", "awaiting-input", "applied", "ignored", "refused", "failed"]


class DeliverySettledData(TypedDict):
    deliveryId: str
    outcome: DeliveryOutcome
    turnId: NotRequired[str]
    reason: NotRequired[str]


class DeliveryAdmitted(TypedDict):
    type: Literal["delivery.admitted"]
    scope: NotRequired[Scope]
    data: DeliveryAdmittedData


class DeliveryConsumed(TypedDict):
    type: Literal["delivery.consumed"]
    scope: NotRequired[Scope]
    data: DeliveryConsumedData


class DeliverySettled(TypedDict):
    type: Literal["delivery.settled"]
    scope: NotRequired[Scope]
    data: DeliverySettledData


type DeliveryFact = DeliveryAdmitted | DeliveryConsumed | DeliverySettled


def delivery_admitted(
    *,
    delivery_id: str,
    principal: Principal | None = None,
    source: DeliverySource | None = None,
    reply: bool = False,
    scope: Scope | None = None,
) -> DeliveryAdmitted:
    """``delivery.admitted``. Set ``reply`` for literal reply text from ``Session.reply()``."""
    data: dict[str, object] = {"deliveryId": delivery_id}
    put(data, "principal", principal)
    if reply:
        data["reply"] = True
    put(data, "source", source)
    return envelope("delivery.admitted", data, scope)  # type: ignore[return-value]


def delivery_consumed(
    *,
    delivery_id: str,
    turn_id: str,
    parts: list[UserPart],
    history: list[ImportedMessage] | None = None,
    scope: Scope | None = None,
) -> DeliveryConsumed:
    """``delivery.consumed``. ``parts`` is empty for a delivery that only adds context."""
    data: dict[str, object] = {"deliveryId": delivery_id}
    put(data, "history", history)
    data["parts"] = parts
    data["turnId"] = turn_id
    return envelope("delivery.consumed", data, scope)  # type: ignore[return-value]


def delivery_settled(
    *,
    delivery_id: str,
    outcome: DeliveryOutcome,
    turn_id: str | None = None,
    reason: str | None = None,
    scope: Scope | None = None,
) -> DeliverySettled:
    """``delivery.settled``: terminal."""
    data: dict[str, object] = {"deliveryId": delivery_id, "outcome": outcome}
    put(data, "reason", reason)
    put(data, "turnId", turn_id)
    return envelope("delivery.settled", data, scope)  # type: ignore[return-value]


_delivery_source = Union(
    Obj({"channel": Str(), "scheduleId": Str().optional(), "hook": Str().optional()}),
    Obj({"control": Str()}),
    Obj({"callback": Str()}),
)

_imported_text_part = conforming(ImportedTextPart, Obj({"text": Str(), "type": Lit("text")}))

_imported_file_part = conforming(
    ImportedFilePart,
    Obj(
        {
            "filename": Str().optional(),
            "mediaType": Str(),
            "size": Num().optional(),
            "type": Lit("file"),
            "unavailable": Lit(True).optional(),
            "url": Str().optional(),
        }
    ),
)

_imported_tool_part = Union(
    Obj(
        {
            "error": Never().optional(),
            "input": json_object.optional(),
            "name": Str(),
            "output": json_value,
            "type": Lit("tool"),
        }
    ),
    Obj(
        {
            "error": Str(),
            "input": json_object.optional(),
            "name": Str(),
            "output": Never().optional(),
            "type": Lit("tool"),
        }
    ),
)

_imported_message = conforming(
    ImportedMessage,
    Obj(
        {
            "id": Str().optional(),
            "parts": Arr(
                Union(_imported_text_part, _imported_file_part, _imported_tool_part)
            ).optional(),
            "role": Lit("user", "assistant"),
            "text": Str(),
        }
    ),
)

DELIVERY_SCHEMAS = {
    "delivery.admitted": envelope_of(
        "delivery.admitted",
        conforming(
            DeliveryAdmittedData,
            Obj(
                {
                    "deliveryId": id,
                    "principal": principal.optional(),
                    "reply": Lit(True).optional(),
                    "source": _delivery_source.optional(),
                }
            ),
        ),
    ),
    "delivery.consumed": envelope_of(
        "delivery.consumed",
        conforming(
            DeliveryConsumedData,
            Obj(
                {
                    "deliveryId": id,
                    "history": Arr(_imported_message).optional(),
                    "parts": Arr(user_part),
                    "turnId": id,
                }
            ),
        ),
    ),
    "delivery.settled": envelope_of(
        "delivery.settled",
        conforming(
            DeliverySettledData,
            Obj(
                {
                    "deliveryId": id,
                    "outcome": known(),
                    "reason": Str().optional(),
                    "turnId": id.optional(),
                }
            ),
        ),
    ),
}
