"""The ``interaction`` family: something a person is asked (approval, question, sign-in, budget).

Port of ``protocol/session-events/families/interaction.ts`` (upstream-eve/packages/eve/src).

Lifecycle, keyed by ``interactionId``:

- ``interaction.opened`` introduces it, with its ``subject`` (``{callId}``, ``{turnId}``,
  ``{taskId}`` or ``{responseId}``) and the ``request``. Every request renders from its common
  fields, so a reader that does not know a ``kind`` can still answer it through ``options``,
  free text, or the ``link``. ``origin`` is set when the request relays a child session's.
  ``audience`` names who may answer. Approvals opened in the same line form a batch.
- ``interaction.settled`` ends it with an outcome: ``accepted``, ``declined``, ``invalid``,
  ``failed``, ``withdrawn``, ``interrupted``, ``abandoned`` or ``expired``. ``cause`` names what
  decided it (usually ``{responseId}``); ``response`` holds kind-specific detail such as the
  chosen option. An own approval accepted or declined while others of its batch are still open
  breaks the contract: a batch settles together.

A person's answer is a ``response`` (see :mod:`.response`).
"""

from typing import Literal, NotRequired, TypedDict, get_args

from eve_python.protocol.events.common import cause as cause_schema
from eve_python.protocol.events.common import conforming, envelope_of, id, json_value, known
from eve_python.protocol.events.envelope import Cause, Scope, envelope, put
from eve_python.protocol.events.json import JsonValue
from eve_python.protocol.schema import Arr, Bool, Obj, Record, Str, Union


class CallSubject(TypedDict):
    callId: str


class TurnSubject(TypedDict):
    turnId: str


class TaskSubject(TypedDict):
    taskId: str


class ResponseSubject(TypedDict):
    responseId: str


type InteractionSubject = CallSubject | TurnSubject | TaskSubject | ResponseSubject

InteractionKind = Literal["approval", "question", "sign-in", "budget"]
InteractionDisplay = Literal["confirmation", "select", "text"]
InteractionOptionStyle = Literal["primary", "danger", "default"]


class InteractionOption(TypedDict):
    id: str
    label: str
    description: NotRequired[str]
    style: NotRequired[InteractionOptionStyle]


class InteractionLink(TypedDict):
    url: str
    label: NotRequired[str]


class SignInPrincipal(TypedDict):
    type: str
    id: NotRequired[str]
    issuer: NotRequired[str]


class SignInChallenge(TypedDict):
    name: str
    displayName: NotRequired[str]
    url: NotRequired[str]
    userCode: NotRequired[str]
    expiresAt: NotRequired[str]
    instructions: NotRequired[str]
    callbackUrl: NotRequired[str]
    grant: NotRequired[str]
    principal: NotRequired[SignInPrincipal]
    waitsOn: NotRequired[str]


class InteractionRequest(TypedDict):
    kind: InteractionKind
    prompt: str
    title: NotRequired[str]
    options: NotRequired[list[InteractionOption]]
    allowFreeform: NotRequired[bool]
    display: NotRequired[InteractionDisplay]
    initialOptionId: NotRequired[str]
    link: NotRequired[InteractionLink]
    signIn: NotRequired[SignInChallenge]


class OriginCall(TypedDict):
    callId: str
    name: str
    input: NotRequired[JsonValue]


class InteractionOrigin(TypedDict):
    sessionId: str
    interactionId: str
    call: NotRequired[OriginCall]


class Audience(TypedDict):
    principalIds: list[str]


class InteractionOpenedData(TypedDict):
    interactionId: str
    subject: InteractionSubject
    request: InteractionRequest
    origin: NotRequired[InteractionOrigin]
    audience: NotRequired[Audience]


InteractionOutcome = Literal[
    "accepted", "declined", "invalid", "failed", "withdrawn", "interrupted", "abandoned", "expired"
]


INTERACTION_OUTCOMES_LIST: tuple[str, ...] = get_args(InteractionOutcome)


class InteractionSettledData(TypedDict):
    interactionId: str
    outcome: InteractionOutcome
    reason: NotRequired[str]
    cause: NotRequired[Cause]
    response: NotRequired[dict[str, JsonValue]]


class InteractionOpened(TypedDict):
    type: Literal["interaction.opened"]
    scope: NotRequired[Scope]
    data: InteractionOpenedData


class InteractionSettled(TypedDict):
    type: Literal["interaction.settled"]
    scope: NotRequired[Scope]
    data: InteractionSettledData


type InteractionFact = InteractionOpened | InteractionSettled


def interaction_option(
    id: str,
    label: str,
    *,
    description: str | None = None,
    style: InteractionOptionStyle | None = None,
) -> InteractionOption:
    out: dict[str, object] = {}
    put(out, "description", description)
    out["id"] = id
    out["label"] = label
    put(out, "style", style)
    return out  # type: ignore[return-value]


def interaction_request(
    kind: InteractionKind,
    prompt: str,
    *,
    title: str | None = None,
    options: list[InteractionOption] | None = None,
    allow_freeform: bool | None = None,
    display: InteractionDisplay | None = None,
    initial_option_id: str | None = None,
    link: InteractionLink | None = None,
    sign_in: SignInChallenge | None = None,
) -> InteractionRequest:
    """What a person is asked."""
    out: dict[str, object] = {}
    put(out, "allowFreeform", allow_freeform)
    put(out, "display", display)
    put(out, "initialOptionId", initial_option_id)
    out["kind"] = kind
    put(out, "link", link)
    put(out, "options", options)
    out["prompt"] = prompt
    put(out, "signIn", sign_in)
    put(out, "title", title)
    return out  # type: ignore[return-value]


def interaction_opened(
    *,
    interaction_id: str,
    subject: InteractionSubject,
    request: InteractionRequest,
    origin: InteractionOrigin | None = None,
    audience: list[str] | None = None,
    scope: Scope | None = None,
) -> InteractionOpened:
    """``interaction.opened``. ``audience`` is a list of principal ids, written as
    ``{principalIds}``."""
    data: dict[str, object] = {}
    if audience is not None:
        data["audience"] = {"principalIds": audience}
    data["interactionId"] = interaction_id
    put(data, "origin", origin)
    data["request"] = request
    data["subject"] = subject
    return envelope("interaction.opened", data, scope)  # type: ignore[return-value]


def interaction_settled(
    *,
    interaction_id: str,
    outcome: InteractionOutcome,
    reason: str | None = None,
    cause: Cause | None = None,
    response: dict[str, JsonValue] | None = None,
    scope: Scope | None = None,
) -> InteractionSettled:
    """``interaction.settled``: terminal. ``reason`` is open, such as ``superseded-by-message``."""
    data: dict[str, object] = {}
    put(data, "cause", cause)
    data["interactionId"] = interaction_id
    data["outcome"] = outcome
    put(data, "reason", reason)
    put(data, "response", response)
    return envelope("interaction.settled", data, scope)  # type: ignore[return-value]


_subject = Union(
    Obj({"callId": id}),
    Obj({"turnId": id}),
    Obj({"taskId": id}),
    Obj({"responseId": id}),
)

sign_in_schema = conforming(
    SignInChallenge,
    Obj(
        {
            "callbackUrl": Str().optional(),
            "displayName": Str().optional(),
            "expiresAt": Str().optional(),
            "grant": Str().optional(),
            "instructions": Str().optional(),
            "name": Str(),
            "principal": Obj(
                {"id": Str().optional(), "issuer": Str().optional(), "type": Str()}
            ).optional(),
            "url": Str().optional(),
            "userCode": Str().optional(),
            "waitsOn": Str().optional(),
        }
    ),
)

interaction_request_schema = conforming(
    InteractionRequest,
    Obj(
        {
            "allowFreeform": Bool().optional(),
            "display": known().optional(),
            "initialOptionId": Str().optional(),
            "kind": known(),
            "link": Obj({"label": Str().optional(), "url": Str()}).optional(),
            "options": Arr(
                Obj(
                    {
                        "description": Str().optional(),
                        "id": Str(),
                        "label": Str(),
                        "style": known().optional(),
                    }
                )
            ).optional(),
            "prompt": Str(),
            "signIn": sign_in_schema.optional(),
            "title": Str().optional(),
        }
    ),
)

INTERACTION_SCHEMAS = {
    "interaction.opened": envelope_of(
        "interaction.opened",
        conforming(
            InteractionOpenedData,
            Obj(
                {
                    "audience": Obj({"principalIds": Arr(Str())}).optional(),
                    "interactionId": id,
                    "origin": Obj(
                        {
                            "call": Obj(
                                {"callId": id, "input": json_value.optional(), "name": Str()}
                            ).optional(),
                            "interactionId": id,
                            "sessionId": id,
                        }
                    ).optional(),
                    "request": interaction_request_schema,
                    "subject": _subject,
                }
            ),
        ),
    ),
    "interaction.settled": envelope_of(
        "interaction.settled",
        conforming(
            InteractionSettledData,
            Obj(
                {
                    "cause": cause_schema.optional(),
                    "interactionId": id,
                    "outcome": known(),
                    "reason": Str().optional(),
                    "response": Record(json_value).optional(),
                }
            ),
        ),
    ),
}
