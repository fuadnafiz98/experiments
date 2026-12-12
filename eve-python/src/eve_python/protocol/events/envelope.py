"""Stream lines, envelopes, transport records, and the shapes every family shares.

Port of ``protocol/session-events/envelope.ts`` (upstream-eve/packages/eve/src).

A session stream is a sequence of lines. A line's zero-based index is its position. A line is
either a commit, ``{"at": ..., "facts": [...]}``, with every fact of one transition, or a progress
line, ``{"progress": {...}}``, with one progress record that any reader may miss. Facts and
progress records are envelopes, ``{"type": "family.verb", "scope"?: {...}, "data": {...}}``.

Between lines, a server may send transport records: ``{"$eve": "heartbeat"}``,
``{"$eve": "stream.lease-ended"}``, ``{"$eve": "stream.ended"}``, and
``{"$eve": "position", "next": n}``. They are never stored.

Everything is a plain dict on the wire. The ``TypedDict`` classes here only describe shapes.
"""

from typing import Any, Literal, NotRequired, TypedDict

from eve_python.protocol.events.json import JsonValue, js_stringify


class Scope(TypedDict, total=False):
    """The owners a fact belongs to, stamped by the publisher. Owners never change."""

    turnId: str
    taskId: str
    runId: str
    changeId: str


class Envelope(TypedDict):
    """A fact or progress record. Builders write ``data``, ``type``, then ``scope``, as eve does."""

    type: str
    scope: NotRequired[Scope]
    data: Any


class CommitLine(TypedDict):
    """Every fact one transition recorded, in order, with the time the writer wrote them."""

    at: str
    facts: list[Any]
    outOfBand: NotRequired[Literal[True]]


class ProgressLine(TypedDict):
    """A preview of a value a later fact completes. Any progress record may be missing."""

    progress: Any


type StoredLine = CommitLine | ProgressLine

PositionMarker = TypedDict("PositionMarker", {"$eve": Literal["position"], "next": int})
HeartbeatRecord = TypedDict("HeartbeatRecord", {"$eve": Literal["heartbeat"]})
LeaseEndedRecord = TypedDict("LeaseEndedRecord", {"$eve": Literal["stream.lease-ended"]})
StreamEndedRecord = TypedDict("StreamEndedRecord", {"$eve": Literal["stream.ended"]})

type TransportRecord = PositionMarker | HeartbeatRecord | LeaseEndedRecord | StreamEndedRecord

HEARTBEAT_RECORD: HeartbeatRecord = {"$eve": "heartbeat"}
LEASE_ENDED_RECORD: LeaseEndedRecord = {"$eve": "stream.lease-ended"}
STREAM_ENDED_RECORD: StreamEndedRecord = {"$eve": "stream.ended"}


def position_marker(next_position: int) -> PositionMarker:
    """``{"$eve": "position", "next": n}``: the reader's cursor moves to ``n`` with no line."""
    return {"$eve": "position", "next": next_position}


class FactPosition(TypedDict):
    """Where one fact or progress record sits: its line's position, and its index in the line."""

    line: int
    index: int


ReadRecordKind = Literal["commit", "progress", "transport", "unknown-transport", "invalid"]


class ReadRecord(TypedDict):
    """What one NDJSON record is. ``line``, ``record``, ``name`` or ``value`` per ``kind``."""

    kind: ReadRecordKind
    line: NotRequired[Any]
    record: NotRequired[Any]
    name: NotRequired[str]
    value: NotRequired[Any]


MAX_SAFE_INTEGER = 2**53 - 1


def classify_record(value: object) -> ReadRecord:
    """What one parsed NDJSON record is: a commit, progress line, transport record, or invalid."""
    if not isinstance(value, dict):
        return {"kind": "invalid", "value": value}
    eve = value.get("$eve")
    if isinstance(eve, str):
        if eve == "position":
            nxt: Any = value.get("next")
            if _is_safe_integer(nxt):
                return {"kind": "transport", "record": {"$eve": "position", "next": int(nxt)}}
            return {"kind": "unknown-transport", "name": eve}
        if eve in ("heartbeat", "stream.lease-ended", "stream.ended"):
            return {"kind": "transport", "record": {"$eve": eve}}
        return {"kind": "unknown-transport", "name": eve}
    if isinstance(value.get("facts"), list) and isinstance(value.get("at"), str):
        return {"kind": "commit", "line": value}
    if isinstance(value.get("progress"), dict):
        return {"kind": "progress", "line": value}
    return {"kind": "invalid", "value": value}


def _is_safe_integer(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return abs(value) <= MAX_SAFE_INTEGER
    if isinstance(value, float):
        return value.is_integer() and abs(value) <= MAX_SAFE_INTEGER
    return False


def is_stored_line(value: object) -> bool:
    """True for a commit or progress line."""
    return classify_record(value)["kind"] in ("commit", "progress")


def encode_line(line: object) -> str:
    """One NDJSON record: ``JSON.stringify(line)`` and a newline."""
    return f"{js_stringify(line)}\n"


MAX_SESSION_LINE_BYTES = 8 * 1024 * 1024


class SessionLineTooLargeError(ValueError):
    def __init__(self, size: int, limit: int = MAX_SESSION_LINE_BYTES) -> None:
        super().__init__(
            f"Session commit is {size} bytes; the limit is {limit}. "
            "A commit cannot be split. Reduce inline content or use a supported value reference."
        )
        self.bytes = size


def encode_line_bytes(line: object) -> bytes:
    """:func:`encode_line` as UTF-8, refusing a line over :data:`MAX_SESSION_LINE_BYTES`."""
    data = encode_line(line).encode("utf-8")
    if len(data) > MAX_SESSION_LINE_BYTES:
        raise SessionLineTooLargeError(len(data))
    return data


# Shared payload shapes ----------------------------------------------------------------------


class DeliveryCause(TypedDict):
    deliveryId: str


class TurnCause(TypedDict):
    turnId: str


class TaskCause(TypedDict):
    taskId: str


class CallCause(TypedDict):
    callId: str


class InteractionCause(TypedDict):
    interactionId: str


class ResponseCause(TypedDict):
    responseId: str


class ChangeCause(TypedDict):
    changeId: str


class PolicyCause(TypedDict):
    policy: str


class HookCause(TypedDict):
    hook: str


type Cause = (
    DeliveryCause
    | TurnCause
    | TaskCause
    | CallCause
    | InteractionCause
    | ResponseCause
    | ChangeCause
    | PolicyCause
    | HookCause
)
"""What caused something, by the entity that did. Exactly one key. The set is open."""


class Principal(TypedDict):
    """Who submitted a delivery, as its channel authenticated them. ``type`` is open."""

    id: str
    type: str
    issuer: NotRequired[str]


class ErrorInfo(TypedDict):
    """A failure's code and message. Codes are open strings."""

    name: NotRequired[str]
    code: str
    message: str
    id: NotRequired[str]
    hint: NotRequired[str]


class Usage(TypedDict):
    """Tokens and cost one unit of work spent. ``costUsd`` is absent when no cost was reported."""

    inputTokens: int
    outputTokens: int
    cacheReadTokens: int
    cacheWriteTokens: int
    costUsd: NotRequired[float]


class ValueReference(TypedDict, total=False):
    """A value carried by reference: too large for a line, or withheld."""

    ref: str
    mediaType: str
    size: int
    preview: str
    withheld: Literal[True]


class TextUserPart(TypedDict):
    kind: Literal["text"]
    text: str


class FileUserPart(TypedDict):
    kind: Literal["file"]
    mediaType: str
    filename: NotRequired[str]
    size: NotRequired[int]
    ref: NotRequired[str]
    url: NotRequired[str]
    unavailable: NotRequired[Literal[True]]


type UserPart = TextUserPart | FileUserPart
"""One part of what a person sent. The kind set is open."""


# Builders for the shared shapes --------------------------------------------------------------


def scope(
    *,
    turn_id: str | None = None,
    task_id: str | None = None,
    run_id: str | None = None,
    change_id: str | None = None,
) -> Scope:
    """A fact's owners. Keys with ``None`` are left out."""
    out: Scope = {}
    if change_id is not None:
        out["changeId"] = change_id
    if run_id is not None:
        out["runId"] = run_id
    if task_id is not None:
        out["taskId"] = task_id
    if turn_id is not None:
        out["turnId"] = turn_id
    return out


_CAUSE_KEYS = {
    "delivery_id": "deliveryId",
    "turn_id": "turnId",
    "task_id": "taskId",
    "call_id": "callId",
    "interaction_id": "interactionId",
    "response_id": "responseId",
    "change_id": "changeId",
    "policy": "policy",
    "hook": "hook",
}


def cause(
    *,
    delivery_id: str | None = None,
    turn_id: str | None = None,
    task_id: str | None = None,
    call_id: str | None = None,
    interaction_id: str | None = None,
    response_id: str | None = None,
    change_id: str | None = None,
    policy: str | None = None,
    hook: str | None = None,
) -> Cause:
    """A :data:`Cause`. Pass exactly one argument: ``cause(delivery_id="d_0")``."""
    given = {
        "delivery_id": delivery_id,
        "turn_id": turn_id,
        "task_id": task_id,
        "call_id": call_id,
        "interaction_id": interaction_id,
        "response_id": response_id,
        "change_id": change_id,
        "policy": policy,
        "hook": hook,
    }
    named = [(k, v) for k, v in given.items() if v is not None]
    if len(named) != 1:
        raise TypeError("cause() takes exactly one argument")
    key, value = named[0]
    return {_CAUSE_KEYS[key]: value}  # type: ignore[return-value]


def error_info(
    code: str,
    message: str,
    *,
    name: str | None = None,
    id: str | None = None,
    hint: str | None = None,
) -> ErrorInfo:
    """An :class:`ErrorInfo`."""
    out: ErrorInfo = {"code": code, "message": message}
    if hint is not None:
        out["hint"] = hint
    if id is not None:
        out["id"] = id
    if name is not None:
        out["name"] = name
    return out


def usage(
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read_tokens: int = 0,
    cache_write_tokens: int = 0,
    cost_usd: float | None = None,
) -> Usage:
    """A :class:`Usage`. Every count is written; ``costUsd`` only when given."""
    out: Usage = {
        "cacheReadTokens": cache_read_tokens,
        "cacheWriteTokens": cache_write_tokens,
        "inputTokens": input_tokens,
        "outputTokens": output_tokens,
    }
    if cost_usd is not None:
        out["costUsd"] = cost_usd
    return out


def value_reference(
    *,
    ref: str | None = None,
    media_type: str | None = None,
    size: int | None = None,
    preview: str | None = None,
    withheld: bool = False,
) -> ValueReference:
    out: ValueReference = {}
    if media_type is not None:
        out["mediaType"] = media_type
    if preview is not None:
        out["preview"] = preview
    if ref is not None:
        out["ref"] = ref
    if size is not None:
        out["size"] = size
    if withheld:
        out["withheld"] = True
    return out


def text_part(text: str) -> TextUserPart:
    """``{"kind": "text", "text": ...}``: a text part of what a person sent."""
    return {"kind": "text", "text": text}


def file_part(
    media_type: str,
    *,
    filename: str | None = None,
    size: int | None = None,
    ref: str | None = None,
    url: str | None = None,
    unavailable: bool = False,
) -> FileUserPart:
    """A file part of what a person sent. Set ``unavailable`` when no store holds the file."""
    out: FileUserPart = {"kind": "file", "mediaType": media_type}
    if filename is not None:
        out["filename"] = filename
    if ref is not None:
        out["ref"] = ref
    if size is not None:
        out["size"] = size
    if unavailable:
        out["unavailable"] = True
    if url is not None:
        out["url"] = url
    return out


def envelope(type: str, data: dict[str, Any], scope: Scope | None = None) -> Envelope:
    """``{"data": data, "type": type}``, with ``scope`` last when given and non-empty."""
    out: Envelope = {"data": data, "type": type}  # type: ignore[typeddict-item]
    if scope:
        out["scope"] = scope
    return out


def put(target: Any, key: str, value: object) -> None:
    """Sets ``target[key]`` unless ``value`` is ``None``: eve leaves absent fields out."""
    if value is not None:
        target[key] = value


__all__ = [
    "HEARTBEAT_RECORD",
    "LEASE_ENDED_RECORD",
    "MAX_SESSION_LINE_BYTES",
    "STREAM_ENDED_RECORD",
    "Cause",
    "CommitLine",
    "Envelope",
    "ErrorInfo",
    "FactPosition",
    "FileUserPart",
    "HeartbeatRecord",
    "JsonValue",
    "LeaseEndedRecord",
    "PositionMarker",
    "Principal",
    "ProgressLine",
    "ReadRecord",
    "Scope",
    "SessionLineTooLargeError",
    "StoredLine",
    "StreamEndedRecord",
    "TextUserPart",
    "TransportRecord",
    "Usage",
    "UserPart",
    "ValueReference",
    "cause",
    "classify_record",
    "encode_line",
    "encode_line_bytes",
    "envelope",
    "error_info",
    "file_part",
    "is_stored_line",
    "position_marker",
    "put",
    "scope",
    "text_part",
    "usage",
    "value_reference",
]
