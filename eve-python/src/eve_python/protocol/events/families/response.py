"""The ``response`` family: a person's answer to an interaction.

Port of ``protocol/session-events/families/response.ts`` (upstream-eve/packages/eve/src).

Lifecycle, keyed by ``responseId``:

- ``response.submitted`` introduces it: an answer to ``interactionId`` arrived in delivery
  ``deliveryId`` (whose principal is who answered), with its ``value`` (``optionId``, ``text``, or
  both). A sign-in callback's response carries no value.
- ``response.admitted`` updates it: the session accepted it.
- ``response.settled`` ends it with an outcome: ``applied``, ``refused``, ``failed``,
  ``withdrawn``, ``abandoned`` or ``expired``.
"""

from typing import Literal, NotRequired, TypedDict

from eve_python.protocol.events.common import conforming, envelope_of, id, known
from eve_python.protocol.events.envelope import Scope, envelope, put
from eve_python.protocol.schema import Obj, Str


class ResponseValue(TypedDict, total=False):
    optionId: str
    text: str


class Answer(TypedDict):
    """What a client submits to answer an interaction (``answers`` in a session POST)."""

    interactionId: str
    optionId: NotRequired[str]
    text: NotRequired[str]


class ResponseSubmittedData(TypedDict):
    responseId: str
    interactionId: str
    deliveryId: str
    value: NotRequired[ResponseValue]


class ResponseAdmittedData(TypedDict):
    responseId: str


ResponseOutcome = Literal["applied", "refused", "failed", "withdrawn", "abandoned", "expired"]


class ResponseSettledData(TypedDict):
    responseId: str
    outcome: ResponseOutcome
    reason: NotRequired[str]


class ResponseSubmitted(TypedDict):
    type: Literal["response.submitted"]
    scope: NotRequired[Scope]
    data: ResponseSubmittedData


class ResponseAdmitted(TypedDict):
    type: Literal["response.admitted"]
    scope: NotRequired[Scope]
    data: ResponseAdmittedData


class ResponseSettled(TypedDict):
    type: Literal["response.settled"]
    scope: NotRequired[Scope]
    data: ResponseSettledData


type ResponseFact = ResponseSubmitted | ResponseAdmitted | ResponseSettled


def answer(interaction_id: str, *, option_id: str | None = None, text: str | None = None) -> Answer:
    out: dict[str, object] = {"interactionId": interaction_id}
    put(out, "optionId", option_id)
    put(out, "text", text)
    return out  # type: ignore[return-value]


def response_submitted(
    *,
    response_id: str,
    interaction_id: str,
    delivery_id: str,
    option_id: str | None = None,
    text: str | None = None,
    scope: Scope | None = None,
) -> ResponseSubmitted:
    """``response.submitted``. ``value`` is written when ``option_id`` or ``text`` is given."""
    data: dict[str, object] = {"deliveryId": delivery_id, "interactionId": interaction_id}
    data["responseId"] = response_id
    value: dict[str, object] = {}
    put(value, "optionId", option_id)
    put(value, "text", text)
    if value:
        data["value"] = value
    return envelope("response.submitted", data, scope)  # type: ignore[return-value]


def response_admitted(*, response_id: str, scope: Scope | None = None) -> ResponseAdmitted:
    """``response.admitted``."""
    return envelope("response.admitted", {"responseId": response_id}, scope)  # type: ignore[return-value]


def response_settled(
    *,
    response_id: str,
    outcome: ResponseOutcome,
    reason: str | None = None,
    scope: Scope | None = None,
) -> ResponseSettled:
    """``response.settled``: terminal."""
    data: dict[str, object] = {"outcome": outcome}
    put(data, "reason", reason)
    data["responseId"] = response_id
    return envelope("response.settled", data, scope)  # type: ignore[return-value]


answer_schema = conforming(
    Answer,
    Obj(
        {"interactionId": Str(), "optionId": Str().optional(), "text": Str().optional()},
        strict=True,
    ),
)

RESPONSE_SCHEMAS = {
    "response.admitted": envelope_of(
        "response.admitted", conforming(ResponseAdmittedData, Obj({"responseId": id}))
    ),
    "response.settled": envelope_of(
        "response.settled",
        conforming(
            ResponseSettledData,
            Obj({"outcome": known(), "reason": Str().optional(), "responseId": id}),
        ),
    ),
    "response.submitted": envelope_of(
        "response.submitted",
        conforming(
            ResponseSubmittedData,
            Obj(
                {
                    "deliveryId": id,
                    "interactionId": id,
                    "responseId": id,
                    "value": Obj(
                        {"optionId": Str().optional(), "text": Str().optional()}
                    ).optional(),
                }
            ),
        ),
    ),
}
