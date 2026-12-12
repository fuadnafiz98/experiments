"""Following local ``$ref`` pointers in a JSON Schema, and rebasing them.

Port of ``tools/json-schema-refs.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import urllib.parse
from collections.abc import Iterator
from typing import Any

from eve_python.shared.guards import is_object
from eve_python.shared.json import JsonObject, JsonValue, is_json_object_value


def follow_refs(root: JsonObject, schema: Any) -> Iterator[dict[str, Any]]:
    seen: set[int] = set()
    node = schema
    while is_object(node) and id(node) not in seen:
        seen.add(id(node))
        yield node
        node = _resolve_local_ref(root, node.get("$ref"))


def _resolve_local_ref(root: JsonObject, ref: Any) -> Any:
    if not isinstance(ref, str) or (ref != "#" and not ref.startswith("#/")):
        return None
    node: Any = root
    for segment in decode_json_pointer(ref):
        if not isinstance(node, dict) or segment not in node:
            return None
        node = node[segment]
    return node


_SUBSCHEMA_KEYWORDS = (
    "additionalItems",
    "additionalProperties",
    "contains",
    "else",
    "if",
    "not",
    "propertyNames",
    "then",
    "unevaluatedItems",
    "unevaluatedProperties",
)
_SUBSCHEMA_LIST_KEYWORDS = ("allOf", "anyOf", "oneOf", "prefixItems")
_SUBSCHEMA_MAP_KEYWORDS = (
    "$defs",
    "definitions",
    "dependencies",
    "dependentSchemas",
    "patternProperties",
    "properties",
)


def rebase_local_json_schema_refs(schema: JsonObject, prefix: str) -> JsonObject:
    schema_id = schema.get("$id")
    if isinstance(schema_id, str) and schema_id != "" and not schema_id.startswith("#"):
        return schema
    node: dict[str, Any] = {**schema}
    ref = node.get("$ref")
    if isinstance(ref, str) and (ref == "#" or ref.startswith("#/")):
        node["$ref"] = prefix + ref[1:]

    def rebase(value: JsonValue) -> JsonValue:
        return (
            rebase_local_json_schema_refs(value, prefix) if is_json_object_value(value) else value
        )

    for keyword in ("items", *_SUBSCHEMA_KEYWORDS, *_SUBSCHEMA_LIST_KEYWORDS):
        if keyword in node:
            value = node[keyword]
            node[keyword] = [rebase(v) for v in value] if isinstance(value, list) else rebase(value)
    for keyword in _SUBSCHEMA_MAP_KEYWORDS:
        value = node.get(keyword)
        if is_json_object_value(value):
            node[keyword] = {key: rebase(sub) for key, sub in value.items()}
    return node


def decode_json_pointer(location: str) -> list[str]:
    out: list[str] = []
    for segment in location.split("/")[1:]:
        decoded = segment
        try:
            decoded = urllib.parse.unquote(segment, errors="strict")
        except UnicodeDecodeError:
            pass
        out.append(decoded.replace("~1", "/").replace("~0", "~"))
    return out
