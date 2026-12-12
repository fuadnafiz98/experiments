"""The ``data`` family: app-defined structured data on the stream.

Port of ``protocol/session-events/families/data.ts`` (upstream-eve/packages/eve/src).

``data.emitted`` is a record with no lifecycle. ``kind`` names the data; emitting again with the
same ``id`` in the same scope and kind replaces the earlier item for readers. ``scope.turnId``
(and the other scope keys) place it; without a turn it belongs to the session. Use
:func:`validate_custom_data_payload` before building one from app input: the payload is capped at
1 MiB.
"""

import json
from typing import Literal, NotRequired, TypedDict

from eve_python.protocol.events.common import conforming, envelope_of, id, json_value
from eve_python.protocol.events.envelope import Scope, SessionLineTooLargeError, envelope, put
from eve_python.protocol.events.json import JsonValue, js_stringify
from eve_python.protocol.schema import Obj, Str

MAX_DATA_VALUE_BYTES = 1024 * 1024


class EmitDataOptions(TypedDict, total=False):
    id: str
    scope: Literal["session", "turn"]


class DataEmittedData(TypedDict):
    kind: str
    id: NotRequired[str]
    value: JsonValue


class DataEmitted(TypedDict):
    type: Literal["data.emitted"]
    scope: NotRequired[Scope]
    data: DataEmittedData


type DataFact = DataEmitted


def data_emitted(
    *, kind: str, value: JsonValue, id: str | None = None, scope: Scope | None = None
) -> DataEmitted:
    """``data.emitted``."""
    data: dict[str, object] = {}
    put(data, "id", id)
    data["kind"] = kind
    data["value"] = value
    return envelope("data.emitted", data, scope)  # type: ignore[return-value]


def validate_custom_data_payload(
    kind: object, value: object, options: EmitDataOptions | None = None
) -> DataEmittedData:
    """Checks and normalises an app's ``emitData(kind, value, {id})`` call, as eve does.

    Raises ``TypeError`` for a bad kind, id or value, and :class:`SessionLineTooLargeError` for
    a payload over 1 MiB. The value is normalised through a JSON round trip.
    """
    if not isinstance(kind, str) or len(kind.strip()) == 0:
        raise TypeError('emitData: "kind" must be a non-empty string.')
    data_id = None if options is None else options.get("id")
    if options is not None and "id" in options and (not isinstance(data_id, str) or not data_id):
        raise TypeError('emitData: "id" must be a non-empty string when provided.')
    try:
        serialized = js_stringify(value)
    except (TypeError, ValueError) as error:
        raise TypeError(
            f'emitData("{kind}"): "value" must be JSON-serializable: {error}'
        ) from error
    normalized = json.loads(serialized)
    payload: DataEmittedData = (
        {"kind": kind, "value": normalized}
        if data_id is None
        else {"id": data_id, "kind": kind, "value": normalized}
    )
    size = len(js_stringify(payload).encode("utf-8"))
    if size > MAX_DATA_VALUE_BYTES:
        raise SessionLineTooLargeError(size, MAX_DATA_VALUE_BYTES)
    return payload


DATA_SCHEMAS = {
    "data.emitted": envelope_of(
        "data.emitted",
        conforming(
            DataEmittedData,
            Obj({"id": id.optional(), "kind": Str(min_length=1), "value": json_value}),
        ),
    ),
}
