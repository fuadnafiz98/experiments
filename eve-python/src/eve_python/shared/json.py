"""JSON values: checking that a value is plain JSON.

Port of ``shared/json.ts`` (upstream-eve/packages/eve/src).
"""

from typing import Any, TypeGuard

from eve_python.protocol.events.json import JsonArray, JsonObject, JsonPrimitive, JsonValue

__all__ = [
    "JsonArray",
    "JsonObject",
    "JsonPrimitive",
    "JsonValue",
    "is_json_object_value",
    "parse_json_object",
    "parse_json_value",
]

_INVALID: Any = object()
_JSON_VALUE_ERROR_MESSAGE = "Expected a JSON-serializable value."
_JSON_OBJECT_ERROR_MESSAGE = "Expected a JSON-serializable object."


def parse_json_value(value: object) -> JsonValue:
    """The value as JSON (dict entries holding ``MISSING`` dropped, as JSON drops ``undefined``).
    Raises ``TypeError`` for anything else: non-finite floats, cycles, non-plain objects."""
    normalized = _normalize(value, set())
    if normalized is _INVALID:
        raise TypeError(_JSON_VALUE_ERROR_MESSAGE)
    result: JsonValue = normalized
    return result


def parse_json_object(value: object) -> JsonObject:
    normalized = parse_json_value(value)
    if not is_json_object_value(normalized):
        raise TypeError(_JSON_OBJECT_ERROR_MESSAGE)
    return normalized


def _normalize(value: object, seen: set[int]) -> Any:
    from eve_python.shared.missing import MISSING

    if value is None or isinstance(value, bool | str):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float("inf"), float("-inf")) else _INVALID
    if isinstance(value, list | tuple):
        items = []
        for item in value:
            normalized = _normalize(item, seen)
            if normalized is _INVALID:
                return _INVALID
            items.append(normalized)
        return items
    if not isinstance(value, dict):
        return _INVALID
    if id(value) in seen:
        return _INVALID
    seen.add(id(value))
    out: dict[str, Any] = {}
    for key, entry in value.items():
        if entry is MISSING:
            continue
        if not isinstance(key, str):
            return _INVALID
        normalized = _normalize(entry, seen)
        if normalized is _INVALID:
            return _INVALID
        out[key] = normalized
    seen.discard(id(value))
    return out


def is_json_object_value(value: object) -> TypeGuard[JsonObject]:
    return isinstance(value, dict)
