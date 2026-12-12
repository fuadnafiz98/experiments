"""Schemas for the shapes every family shares, and the helpers family schemas are built from.

Port of ``protocol/session-events/common.ts`` (upstream-eve/packages/eve/src). eve writes these
with zod; here they use :mod:`eve_python.protocol.schema`. ``conforming`` checks, when a family
module is imported, that each payload schema parses to exactly its ``TypedDict``.
"""

from eve_python.protocol.events.envelope import ErrorInfo, Principal, Usage, ValueReference
from eve_python.protocol.schema import (
    Arr,
    Bool,
    Drift,
    JsonValue,
    Lit,
    Num,
    Obj,
    Record,
    Schema,
    Str,
    Union,
    conforming,
)

__all__ = [
    "Drift",
    "cause",
    "conforming",
    "envelope_of",
    "error_info",
    "id",
    "json_object",
    "json_value",
    "known",
    "principal",
    "scope",
    "usage",
    "user_part",
    "value_reference",
]


def known() -> Str:
    """A closed set eve may grow (an outcome, a kind): any string on the wire."""
    return Str()


id = Str(min_length=1)
json_value = JsonValue()
json_object = Record(json_value)
count = Num(integer=True, nonnegative=True)
boolean = Bool()

scope = Obj(
    {
        "changeId": id.optional(),
        "runId": id.optional(),
        "taskId": id.optional(),
        "turnId": id.optional(),
    }
)

cause = Union(
    Obj({"deliveryId": id}),
    Obj({"turnId": id}),
    Obj({"taskId": id}),
    Obj({"callId": id}),
    Obj({"interactionId": id}),
    Obj({"responseId": id}),
    Obj({"changeId": id}),
    Obj({"policy": Str()}),
    Obj({"hook": Str()}),
)

principal = conforming(
    Principal, Obj({"id": id, "issuer": Str().optional(), "type": Str()})
)

error_info = conforming(
    ErrorInfo,
    Obj(
        {
            "code": Str(),
            "name": Str().optional(),
            "hint": Str().optional(),
            "id": Str().optional(),
            "message": Str(),
        }
    ),
)

usage = conforming(
    Usage,
    Obj(
        {
            "cacheReadTokens": count,
            "cacheWriteTokens": count,
            "costUsd": Num(nonnegative=True).optional(),
            "inputTokens": count,
            "outputTokens": count,
        }
    ),
)

value_reference = conforming(
    ValueReference,
    Obj(
        {
            "mediaType": Str().optional(),
            "preview": Str().optional(),
            "ref": Str().optional(),
            "size": count.optional(),
            "withheld": Lit(True).optional(),
        }
    ),
)

user_part = Union(
    Obj({"kind": Lit("text"), "text": Str()}),
    Obj(
        {
            "filename": Str().optional(),
            "kind": Lit("file"),
            "mediaType": Str(),
            "ref": Str().optional(),
            "size": count.optional(),
            "unavailable": Lit(True).optional(),
            "url": Str().optional(),
        }
    ),
)


def envelope_of(type: str, data: Schema) -> Obj:
    """The schema of one fact or progress type: ``{type, scope?, data}``."""
    return Obj({"data": data, "scope": scope.optional(), "type": Lit(type)})


def array(item: Schema) -> Arr:
    return Arr(item)
