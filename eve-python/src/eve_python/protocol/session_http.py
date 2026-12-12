"""The HTTP surface of a session: headers, request and response bodies, status codes, and the
pure parsers eve's eve channel applies to request bodies and stream query parameters.

Ports, from upstream-eve/packages/eve/src:

- ``protocol/session-http.ts``: the header names and stream format constants;
- ``protocol/prewarm-session.ts`` and ``protocol/reset-session.ts``: the response schemas;
- ``eve-channel/request.ts``, ``eve-channel/create-request.ts``,
  ``eve-channel/turn-policy-request.ts`` and ``eve-channel/support.ts``: request body parsing
  with eve's error messages, the delivery and error responses;
- ``hosts/runtime/fetch-handler.ts``: the stream heartbeat and lease timings.

The full route-by-route contract is ``docs/design/http-contract.md``. Parsers return the parsed
value or an :class:`HttpError` (status and JSON body); they never raise for bad input.
"""

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Final, Literal, NotRequired, TypedDict

from eve_python.protocol.events.families.response import Answer, answer_schema
from eve_python.protocol.events.json import js_stringify
from eve_python.protocol.schema import Lit, Obj, Str, Union
from eve_python.protocol.turn_mode import TurnMode

# Headers and stream format (protocol/session-http.ts) ------------------------------------------

EVE_SESSION_ID_HEADER: Final = "x-eve-session-id"
EVE_STREAM_FORMAT_HEADER: Final = "x-eve-stream-format"
EVE_STREAM_TAIL_INDEX_HEADER: Final = "x-eve-stream-tail-index"
EVE_STREAM_VERSION_HEADER: Final = "x-eve-stream-version"
EVE_MESSAGE_STREAM_CONTENT_TYPE: Final = "application/x-ndjson; charset=utf-8"
EVE_MESSAGE_STREAM_FORMAT: Final = "ndjson"
EVE_MESSAGE_STREAM_VERSION: Final = "27"

EVE_OBSERVATION_KEY_HEADER: Final = "x-eve-observation-key"
"""Sent on descendant streams (protocol/descendant-observation.ts)."""

SUBAGENT_SESSION_MARKER: Final = "::sub::"
"""A local subagent's session id is ``<parent>::sub::<callId>`` (embed/core-subagents.ts)."""

SESSION_STREAM_HEARTBEAT_MS: Final = 10_000
"""A ``{"$eve":"heartbeat"}`` after this long without a record."""

SESSION_STREAM_LEASE_MS: Final = 60_000
"""A followed stream ends with ``{"$eve":"stream.lease-ended"}`` after this long."""

MAX_MESSAGE_PARTS: Final = 64
MAX_DELIVERY_IDEMPOTENCY_KEY_LENGTH: Final = 256
INTERNAL_REF_SCHEMES: Final = ("eve-url:", "eve-sandbox:", "chat-sdk-file:")

NO_STORE: Final = {"cache-control": "no-store"}


class _Absent:
    """A field missing from the body, which eve reads as ``undefined`` (unlike ``null``)."""

    def __repr__(self) -> str:
        return "ABSENT"


ABSENT: Final = _Absent()


def stream_response_headers(session_id: str, tail_index: int | None = None) -> dict[str, str]:
    """The headers of a ``200`` NDJSON stream response, as the eve channel sends them."""
    headers = {
        "cache-control": "no-store, no-transform",
        "content-type": EVE_MESSAGE_STREAM_CONTENT_TYPE,
        "x-accel-buffering": "no",
        EVE_SESSION_ID_HEADER: session_id,
        EVE_STREAM_FORMAT_HEADER: EVE_MESSAGE_STREAM_FORMAT,
        EVE_STREAM_VERSION_HEADER: EVE_MESSAGE_STREAM_VERSION,
    }
    if tail_index is not None:
        headers[EVE_STREAM_TAIL_INDEX_HEADER] = str(tail_index)
    return headers


# Request bodies --------------------------------------------------------------------------------


class MessageTextPart(TypedDict):
    type: Literal["text"]
    text: str


class MessageFilePart(TypedDict):
    """``data`` is base64, a ``data:`` URL, or an ``http(s)`` URL."""

    type: Literal["file"]
    mediaType: str
    data: str
    filename: NotRequired[str]


type MessageContent = str | list[MessageTextPart | MessageFilePart]
type ClientContext = str | list[str] | dict[str, Any]


class CreateSessionRequest(TypedDict, total=False):
    """``POST /eve/v1/session``. Without ``message`` the session is created idle (prewarm)."""

    message: MessageContent
    clientContext: ClientContext
    outputSchema: dict[str, Any]
    operationId: str
    callback: dict[str, Any]
    protocolVersion: int
    capabilities: dict[str, bool]
    stubs: list[Any]
    forwardedPrincipal: dict[str, Any]
    activityObserver: Any


class SessionMessageRequest(TypedDict, total=False):
    """``POST /eve/v1/session/:id``: exactly one of ``message`` or ``answers``. An empty body
    (or ``{}``) prewarms instead."""

    message: MessageContent
    answers: list[Answer]
    clientContext: ClientContext
    outputSchema: dict[str, Any]
    turnPolicy: TurnMode
    inbox: str
    idempotencyKey: str
    callback: dict[str, Any]
    forwardedPrincipal: dict[str, Any]
    activityObserver: Any


class CancelTurnRequest(TypedDict, total=False):
    """``POST /eve/v1/session/:id/cancel``. ``turnId``: cancel only that turn; ``null`` or absent:
    the active turn."""

    turnId: str | None


class EndSessionRequest(TypedDict, total=False):
    """``POST /eve/v1/session/:id/end`` and ``/reset``."""

    reason: str


# Response bodies -------------------------------------------------------------------------------


class ErrorBody(TypedDict):
    ok: Literal[False]
    error: str
    code: NotRequired[str]
    errorId: NotRequired[str]


class HealthBody(TypedDict):
    ok: Literal[True]
    status: Literal["ready"]
    workflowId: str


class CreatedSessionBody(TypedDict):
    ok: Literal[True]
    sessionId: str
    deliveryId: NotRequired[str]
    status: NotRequired[Literal["accepted"]]
    protocolVersion: NotRequired[int]


class DeliveryBody(TypedDict):
    """``202`` for a message, answers, cancel, compact, clear, end and reset."""

    ok: Literal[True]
    sessionId: str
    deliveryId: str
    inbox: NotRequired[str]


PrewarmStatus = Literal["ready", "accepted", "unsupported", "no_active_session"]


class PrewarmBody(TypedDict):
    ok: Literal[True]
    status: PrewarmStatus


class StubsBody(TypedDict):
    error: Any
    matchedRuleIds: list[str]


def created_session_body(
    session_id: str,
    *,
    delivery_id: str | None = None,
    accepted: bool = False,
    protocol_version: int | None = None,
) -> CreatedSessionBody:
    """The ``202`` body of ``POST /eve/v1/session``. ``accepted`` when the request had a
    ``callback`` (a remote agent call)."""
    body: dict[str, Any] = {"ok": True, "sessionId": session_id}
    if delivery_id is not None:
        body["deliveryId"] = delivery_id
    if accepted:
        body["status"] = "accepted"
    if protocol_version is not None:
        body["protocolVersion"] = protocol_version
    return body  # type: ignore[return-value]


def delivery_body(session_id: str, delivery_id: str, inbox: str | None = None) -> DeliveryBody:
    body: dict[str, Any] = {"ok": True, "sessionId": session_id, "deliveryId": delivery_id}
    if inbox is not None:
        body["inbox"] = inbox
    return body  # type: ignore[return-value]


def delivery_response_headers(session_id: str) -> dict[str, str]:
    return {"cache-control": "no-store", EVE_SESSION_ID_HEADER: session_id}


PREWARM_RESPONSE_SCHEMA: Final = Obj(
    {"ok": Lit(True), "status": Lit("ready", "accepted", "unsupported", "no_active_session")}
)
"""What eve's client accepts from a prewarm (``protocol/prewarm-session.ts``)."""

RESET_RESPONSE_SCHEMA: Final = Union(
    Obj({"ok": Lit(True), "previousSessionId": Str(min_length=1), "status": Lit("reset")}),
    Obj({"ok": Lit(True), "status": Lit("no_active_session")}),
)
"""``protocol/reset-session.ts``. No ``/eve/v1`` route answers with it: the eve channel's
``/reset`` answers with a delivery body, like ``/end``."""


def prewarm_body(status: PrewarmStatus) -> PrewarmBody:
    return {"ok": True, "status": status}


def prewarm_status_code(status: PrewarmStatus) -> int:
    """``202`` for ``accepted``, ``200`` otherwise."""
    return 202 if status == "accepted" else 200


@dataclass(frozen=True)
class HttpError:
    """An error response: status, JSON body, and extra headers."""

    status: int
    body: dict[str, Any]
    headers: Mapping[str, str] = field(default_factory=dict)


def error(status: int, message: str, **extra: Any) -> HttpError:
    """``{"error": message, "ok": false, ...extra}`` with ``status``."""
    return HttpError(status, {"error": message, "ok": False, **extra})


def session_not_active_error(*, retryable: bool = False) -> HttpError:
    """``409`` ``session_not_active``, or ``session_not_ready`` when the client should retry."""
    return HttpError(
        409,
        {
            "ok": False,
            "code": "session_not_ready" if retryable else "session_not_active",
            "error": "The session is not ready to accept messages yet."
            if retryable
            else "The session is no longer active.",
        },
        NO_STORE,
    )


def session_stranded_error(eve_version: str | None = None) -> HttpError:
    body: dict[str, Any] = {
        "code": "session_stranded",
        "error": "This session is no longer available.",
        "ok": False,
    }
    if eve_version is not None:
        body["eveVersion"] = eve_version
    return HttpError(409, body, NO_STORE)


def session_expired_error() -> HttpError:
    return HttpError(
        410,
        {
            "code": "session_expired",
            "error": "Session history is no longer available.",
            "ok": False,
        },
        NO_STORE,
    )


SESSION_NOT_FOUND: Final = error(404, "Session not found.")
NOT_FOUND: Final = error(404, "Not found.")
MISSING_SESSION_ID: Final = error(400, "Missing session id.")
TOOL_STUBS_FORBIDDEN: Final = error(403, "Tool stubbing is not permitted for this caller.")
NO_ACTIVE_SESSION_BODY: Final[PrewarmBody] = {"ok": True, "status": "no_active_session"}


def unauthorized_error(
    message: str = "Authorization is required for this route.", challenge: str = "Bearer"
) -> HttpError:
    """``401`` when no authenticator accepts the request (eve's ``routeAuth``), with a
    ``www-authenticate`` challenge (``Bearer`` unless the authenticators declare others)."""
    return HttpError(
        401,
        {"code": "unauthorized", "error": message, "ok": False},
        {"www-authenticate": challenge},
    )


def forbidden_error(message: str = "Forbidden.") -> HttpError:
    return HttpError(403, {"code": "forbidden", "error": message, "ok": False})


# Parsers (eve-channel/request.ts) --------------------------------------------------------------


def parse_optional_json(text: str) -> dict[str, Any] | HttpError:
    """A request body: empty is ``{}``; otherwise a JSON object."""
    if len(text.strip()) == 0:
        return {}
    try:
        payload = json.loads(text)
    except ValueError:
        return error(400, "Invalid JSON body.")
    if not isinstance(payload, dict):
        return error(400, "Expected a JSON object.")
    return payload


def reject_unknown_fields(payload: Mapping[str, Any], fields: Sequence[str]) -> HttpError | None:
    unknown: list[str] = []
    for key in payload:
        if key in fields:
            continue
        unknown.append(f"{key[:128]}…" if len(key) > 128 else key)
        if len(unknown) == 9:
            break
    if not unknown:
        return None
    names = ["'" + js_stringify(key)[1:-1].replace("'", "\\'") + "'" for key in sorted(unknown[:8])]
    omitted = " (additional unknown fields omitted)" if len(unknown) > 8 else ""
    plural = "" if len(unknown) == 1 else "s"
    accepted = "(none)" if not fields else ", ".join(fields)
    return error(
        400,
        f"Unknown field{plural} {', '.join(names)}{omitted}. Accepted fields: {accepted}.",
    )


def _has_internal_ref_scheme(data: str) -> bool:
    match = re.match(r"^\s*([a-z][a-z\d+.-]*:)", data, re.IGNORECASE)
    return match is not None and match.group(1).lower() in INTERNAL_REF_SCHEMES


def parse_message_field(value: object = ABSENT) -> MessageContent | HttpError | None:
    """``message``: a string, or up to 64 text/file parts. Empty reads as absent."""
    if value is ABSENT:
        return None
    if isinstance(value, str):
        return value if value else None
    if not isinstance(value, list):
        return error(400, "Expected 'message' to be a string or an array of text/file parts.")
    if not value:
        return None
    if len(value) > MAX_MESSAGE_PARTS:
        return error(
            400,
            f"Expected at most {MAX_MESSAGE_PARTS} message parts. "
            "Combine text or reduce attachments.",
        )
    parts: list[MessageTextPart | MessageFilePart] = []
    for raw in value:
        if not isinstance(raw, dict):
            return error(400, "Expected each message part to be an object.")
        if raw.get("type") == "text":
            text = raw.get("text")
            if not isinstance(text, str) or not text:
                return error(400, "Text parts require a non-empty 'text' string.")
            parts.append({"type": "text", "text": text})
        elif raw.get("type") == "file":
            media_type = raw.get("mediaType")
            if not isinstance(media_type, str) or not media_type:
                return error(400, "File parts require a non-empty 'mediaType' string.")
            data = raw.get("data")
            if not isinstance(data, str):
                return error(400, "File parts require a 'data' string (base64, data URL, or URL).")
            if _has_internal_ref_scheme(data):
                return error(400, "File part 'data' must not use a framework-internal ref scheme.")
            part: MessageFilePart = {"type": "file", "mediaType": media_type, "data": data}
            filename = raw.get("filename")
            if isinstance(filename, str) and filename:
                part["filename"] = filename
            parts.append(part)
        else:
            kind = raw.get("type")
            shown = "undefined" if kind is None else str(kind)
            return error(400, f"Unsupported message part type \"{shown}\". Use 'text' or 'file'.")
    return parts


def parse_client_context_field(value: object = ABSENT) -> ClientContext | HttpError | None:
    if value is ABSENT:
        return None
    if isinstance(value, str):
        return value if value else None
    if isinstance(value, list):
        if not value:
            return None
        if not all(isinstance(entry, str) and entry for entry in value):
            return error(400, "Expected 'clientContext' array entries to be non-empty strings.")
        return value
    if not isinstance(value, dict):
        return error(400, "Expected 'clientContext' to be a string, string array, or JSON object.")
    return value


def parse_output_schema_field(value: object = ABSENT) -> dict[str, Any] | HttpError | None:
    if value is ABSENT:
        return None
    if not isinstance(value, dict):
        return error(400, "Expected 'outputSchema' to be a JSON-serializable object.")
    return value


def parse_answers_field(value: object = ABSENT) -> list[Answer] | HttpError | None:
    """``answers``: a non-empty array of ``{interactionId, optionId?, text?}``, no other keys."""
    if value is ABSENT:
        return None
    if not isinstance(value, list) or not value:
        return error(400, "Expected 'answers' to be a non-empty array.")
    if not all(answer_schema.is_valid(entry) for entry in value):
        return error(400, "Expected every 'answers' entry to match the HITL response schema.")
    return value


def parse_turn_policy_field(value: object = ABSENT) -> TurnMode | HttpError | None:
    if value is ABSENT:
        return None
    if value in ("queue", "steer"):
        return value  # type: ignore[return-value]
    return error(400, "Expected 'turnPolicy' to be either 'queue' or 'steer'.")


def parse_idempotency_key_field(value: object = ABSENT) -> str | HttpError | None:
    if value is ABSENT:
        return None
    if not isinstance(value, str) or not value or len(value) > MAX_DELIVERY_IDEMPOTENCY_KEY_LENGTH:
        return error(
            400,
            "Expected 'idempotencyKey' to be a nonempty string of at most "
            f"{MAX_DELIVERY_IDEMPOTENCY_KEY_LENGTH} characters.",
        )
    return value


def _parse_capabilities_field(value: object = ABSENT) -> dict[str, bool] | HttpError | None:
    if value is ABSENT:
        return None
    if not isinstance(value, dict):
        return error(400, "Expected 'capabilities' to be an object.")
    request_input = value.get("requestInput")
    if any(key != "requestInput" for key in value) or (
        request_input is not None and not isinstance(request_input, bool)
    ):
        return error(400, "Expected 'capabilities.requestInput' to be a boolean when provided.")
    return {} if request_input is None else {"requestInput": request_input}


_CREATE_FIELDS = (
    "message",
    "clientContext",
    "outputSchema",
    "operationId",
    "callback",
    "protocolVersion",
    "capabilities",
    "stubs",
    "forwardedPrincipal",
)

_MESSAGE_FIELDS = (
    "inbox",
    "message",
    "answers",
    "clientContext",
    "outputSchema",
    "turnPolicy",
    "callback",
    "forwardedPrincipal",
    "idempotencyKey",
)


def parse_create_body(payload: Mapping[str, Any]) -> dict[str, Any] | HttpError:
    """Checks a ``POST /eve/v1/session`` body. Returns the parsed fields: ``message``,
    ``context`` (from ``clientContext``), ``outputSchema``, ``operationId``, ``capabilities``,
    and ``callback``, ``protocolVersion`` and ``stubs`` passed through unparsed (eve validates
    them with its remote-agent and tool-stub modules, which are not ported here)."""
    if "callback" in payload:
        version = payload.get("protocolVersion", ABSENT)
        if version is not ABSENT and (
            isinstance(version, bool) or not isinstance(version, int | float)
        ):
            return error(400, "Expected 'protocolVersion' to be a number.")
    fields = list(_CREATE_FIELDS)
    if "callback" in payload:
        fields.append("activityObserver")
    rejection = reject_unknown_fields(payload, fields)
    if rejection is not None:
        return rejection
    message = parse_message_field(payload.get("message", ABSENT))
    if isinstance(message, HttpError):
        return message
    context = parse_client_context_field(payload.get("clientContext", ABSENT))
    if isinstance(context, HttpError):
        return context
    callback = payload.get("callback")
    if "callback" in payload and not isinstance(callback, dict):
        return error(400, "Expected 'callback' to be an object.")
    capabilities = _parse_capabilities_field(payload.get("capabilities", ABSENT))
    if isinstance(capabilities, HttpError):
        return capabilities
    output_schema = parse_output_schema_field(payload.get("outputSchema", ABSENT))
    if isinstance(output_schema, HttpError):
        return output_schema
    if "message" in payload and message is None:
        return error(400, "Expected 'message' to be non-empty when provided.")
    if message is None and (
        "clientContext" in payload or callback is not None or output_schema is not None
    ):
        return error(
            400,
            "Creating a session without a message does not accept 'clientContext', 'callback', "
            "or 'outputSchema'.",
        )
    operation_id = payload.get("operationId")
    if "operationId" in payload and (not isinstance(operation_id, str) or not operation_id):
        return error(400, "Expected 'operationId' to be a non-empty string.")
    out: dict[str, Any] = {}
    for key, value in (
        ("callback", callback),
        ("capabilities", capabilities),
        ("context", context),
        ("outputSchema", output_schema),
        ("stubs", payload.get("stubs")),
        ("message", message),
        ("operationId", operation_id),
        ("protocolVersion", payload.get("protocolVersion") if callback is not None else None),
    ):
        if value is not None:
            out[key] = value
    return out


def parse_session_message_body(payload: Mapping[str, Any]) -> dict[str, Any] | HttpError:
    """Checks a non-empty ``POST /eve/v1/session/:id`` body: exactly one of ``message`` and
    ``answers``. Returns ``message`` or ``answers`` and, when given, ``inbox``, ``callback``,
    ``context`` (from ``clientContext``), ``outputSchema``, ``turnPolicy``, ``idempotencyKey``."""
    fields = list(_MESSAGE_FIELDS)
    if "callback" in payload:
        fields.append("activityObserver")
    rejection = reject_unknown_fields(payload, fields)
    if rejection is not None:
        return rejection
    idempotency_key = parse_idempotency_key_field(payload.get("idempotencyKey", ABSENT))
    if isinstance(idempotency_key, HttpError):
        return idempotency_key
    message = parse_message_field(payload.get("message", ABSENT))
    if isinstance(message, HttpError):
        return message
    callback = payload.get("callback")
    if "callback" in payload and not isinstance(callback, dict):
        return error(400, "Expected 'callback' to be an object.")
    answers = parse_answers_field(payload.get("answers", ABSENT))
    if isinstance(answers, HttpError):
        return answers
    context = parse_client_context_field(payload.get("clientContext", ABSENT))
    if isinstance(context, HttpError):
        return context
    output_schema = parse_output_schema_field(payload.get("outputSchema", ABSENT))
    if isinstance(output_schema, HttpError):
        return output_schema
    turn_policy = parse_turn_policy_field(payload.get("turnPolicy", ABSENT))
    if isinstance(turn_policy, HttpError):
        return turn_policy
    if message is None and answers is None:
        return error(400, "Expected a non-empty 'message' or a non-empty 'answers' array.")
    if message is not None and answers is not None:
        return error(400, "'message' and 'answers' are mutually exclusive.")
    out: dict[str, Any] = {}
    inbox = payload.get("inbox")
    for key, value in (
        ("inbox", inbox if isinstance(inbox, str) else None),
        ("callback", callback),
        ("message", message),
        ("answers", answers),
        ("context", context),
        ("outputSchema", output_schema),
        ("turnPolicy", turn_policy),
        ("idempotencyKey", idempotency_key),
    ):
        if value is not None:
            out[key] = value
    return out


def parse_cancel_turn_body(payload: Mapping[str, Any]) -> CancelTurnRequest | HttpError:
    rejection = reject_unknown_fields(payload, ["turnId"])
    if rejection is not None:
        return rejection
    if "turnId" not in payload:
        return {}
    turn_id = payload["turnId"]
    if turn_id is not None and (not isinstance(turn_id, str) or not turn_id):
        return error(400, "Expected 'turnId' to be a non-empty string or null.")
    return {"turnId": turn_id}


def parse_reset_body(payload: Mapping[str, Any]) -> EndSessionRequest | HttpError:
    """The body of ``/end`` and ``/reset``."""
    rejection = reject_unknown_fields(payload, ["reason"])
    if rejection is not None:
        return rejection
    if "reason" not in payload:
        return {}
    reason = payload["reason"]
    if not isinstance(reason, str) or not reason:
        return error(400, "Expected 'reason' to be a non-empty string.")
    return {"reason": reason}


def parse_session_control_body(payload: Mapping[str, Any]) -> dict[str, Any] | HttpError:
    """The body of ``/compact`` and ``/clear``: no fields."""
    return reject_unknown_fields(payload, []) or dict(payload)


# Stream query parameters ----------------------------------------------------------------------

_INTEGER = re.compile(r"^-?\d+$")
MAX_SAFE_INTEGER: Final = 2**53 - 1


def parse_start_index(raw: str | None) -> int | HttpError | None:
    """``startIndex``: absent, or an integer. Negative counts back from the tail."""
    if raw is None:
        return None
    if not _INTEGER.match(raw) or abs(int(raw)) > MAX_SAFE_INTEGER:
        return error(400, "Expected startIndex to be an integer.")
    return int(raw)


def parse_follow(raw: str | None) -> bool:
    """``follow``: true unless ``0`` or ``false``."""
    return raw not in ("0", "false")


def parse_include_tail_index(raw: str | None) -> bool:
    """``includeTailIndex``: ``1`` or ``true``."""
    return raw in ("1", "true")


@dataclass(frozen=True)
class StreamQuery:
    """What a stream request asks for, resolved as the eve channel resolves it."""

    start_index: int | None
    follow: bool
    include_tail_index: bool
    """Send ``x-eve-stream-tail-index`` and stop after the tail: ``includeTailIndex`` or
    ``follow=false``."""

    @property
    def needs_tail(self) -> bool:
        return self.include_tail_index or (self.start_index is not None and self.start_index < 0)

    def first_line(self, tail_index: int) -> int:
        """The first position to send, given the tail (the last line's position, -1 if none)."""
        start = self.start_index or 0
        return max(0, tail_index + 1 + start) if start < 0 else start

    def line_limit(self, tail_index: int) -> int | None:
        """How many lines to send before ending the response, or ``None`` to follow."""
        if not self.include_tail_index:
            return None
        return max(0, tail_index - self.first_line(tail_index) + 1)


def parse_stream_query(params: Mapping[str, str]) -> StreamQuery | HttpError:
    start_index = parse_start_index(params.get("startIndex"))
    if isinstance(start_index, HttpError):
        return start_index
    follow = parse_follow(params.get("follow"))
    include_tail = not follow or parse_include_tail_index(params.get("includeTailIndex"))
    return StreamQuery(start_index=start_index, follow=follow, include_tail_index=include_tail)
