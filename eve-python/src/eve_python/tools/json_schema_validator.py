"""Validating values against a plain JSON Schema, with eve's issues and defaults.

Port of ``tools/json-schema-validator.ts`` (upstream-eve/packages/eve/src). The validator is
``tools.cfworker_json_schema``, the port of the @cfworker/json-schema validator eve vendors, so
issue messages match eve's. A result is ``{"value": ...}`` or ``{"issues": [...]}``, each issue
``{"message", "path"?}`` (Standard Schema's result shape).
"""

from __future__ import annotations

import copy
import re
import warnings
from collections.abc import Callable, Sequence
from typing import Any

from eve_python.shared.errors import to_error_message
from eve_python.shared.guards import is_object
from eve_python.shared.json import JsonObject
from eve_python.shared.missing import MISSING
from eve_python.tools.cfworker_json_schema import OutputUnit, Validator
from eve_python.tools.json_schema_refs import decode_json_pointer, follow_refs

_JSON_TYPES = {"array", "boolean", "integer", "null", "number", "object", "string"}
_EXCLUSIVE_BOUNDS = (("exclusiveMinimum", "minimum"), ("exclusiveMaximum", "maximum"))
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
_CLOSED_OBJECT_KEYWORD = re.compile(r"/(?:additional|unevaluated)Properties$")

type StandardResult = dict[str, Any]


def create_cfworker_json_schema_validator(
    schema: JsonObject, check: Callable[[Any], str | None] | None = None
) -> Callable[[Any], StandardResult]:
    state: dict[str, Any] = {"validator": MISSING, "warned": False}

    def pass_through(value: Any, reason: str) -> StandardResult:
        if not state["warned"]:
            state["warned"] = True
            warnings.warn(
                "[eve] Tool schema cannot validate values locally; passing them through "
                f"unvalidated: {reason}",
                stacklevel=3,
            )
        return {"value": value}

    def validate(value: Any) -> StandardResult:
        if state["validator"] is MISSING:
            built = _build_validator(schema)
            if isinstance(built, str):
                state["validator"] = None
                return pass_through(value, built)
            state["validator"] = built
        validator: Validator | None = state["validator"]
        if validator is None:
            return {"value": value}
        try:
            result = validator.validate(value)
        except Exception as error:
            if value is MISSING:
                return {"issues": [{"message": "Expected a JSON value."}]}
            return pass_through(value, to_error_message(error))
        if not result["valid"]:
            return {"issues": _to_issues(result["errors"])}
        filled = _apply_defaults(schema, schema, value)
        message = None if check is None else check(filled)
        return {"value": filled} if message is None else {"issues": [{"message": message}]}

    return validate


def _apply_defaults(root: JsonObject, schema: Any, value: Any) -> Any:
    result = value
    for node in follow_refs(root, schema):
        items = node.get("items")
        properties = node.get("properties")
        if is_object(result) and is_object(properties):
            result = _fill_properties(root, properties, result)
        elif isinstance(result, list) and is_object(items):
            listed: list[Any] = result
            filled = [_apply_defaults(root, items, item) for item in listed]
            if any(item is not listed[index] for index, item in enumerate(filled)):
                result = filled
    return result


def _fill_properties(
    root: JsonObject, properties: dict[str, Any], value: dict[str, Any]
) -> dict[str, Any]:
    result = value
    for key, property in properties.items():
        current = value.get(key, MISSING)
        next = (
            _find_default(root, property)
            if current is MISSING
            else _apply_defaults(root, property, current)
        )
        if next is current:
            continue
        if result is value:
            result = {**value}
        result[key] = next
    return result


def _find_default(root: JsonObject, schema: Any) -> Any:
    for node in follow_refs(root, schema):
        if "default" in node:
            return copy.deepcopy(node["default"])
    return MISSING


def _build_validator(schema: JsonObject) -> Validator | str:
    try:
        copied = copy.deepcopy(schema)
        problem = _prepare_for_validation(copied)
        return problem if problem is not None else Validator(copied, "2020-12", False)
    except Exception as error:
        return to_error_message(error)


def _js_json(value: Any) -> str:
    from eve_python.protocol.events.json import js_stringify

    return js_stringify(value)


def _prepare_for_validation(schema: Any) -> str | None:
    if isinstance(schema, bool):
        return None
    if not isinstance(schema, dict):
        return "a subschema is neither an object nor a boolean"
    node = schema
    node.pop("format", None)
    for flag, bound in _EXCLUSIVE_BOUNDS:
        if not isinstance(node.get(flag), bool):
            continue
        if node[flag] and _is_number(node.get(bound)):
            node[flag] = node[bound]
            del node[bound]
        else:
            del node[flag]
    values = node.get("enum", MISSING)
    pattern = node.get("pattern", MISSING)
    required = node.get("required", MISSING)
    type = node.get("type", MISSING)
    if type is not MISSING and not (
        all(_is_json_type(t) for t in type) if isinstance(type, list) else _is_json_type(type)
    ):
        return f"unsupported type {_js_json(type)}"
    if values is not MISSING and not isinstance(values, list):
        return "`enum` is not an array"
    if required is not MISSING and not (
        isinstance(required, list) and all(isinstance(key, str) for key in required)
    ):
        return "`required` is not an array of strings"
    if pattern is not MISSING and not is_reg_exp_source(pattern):
        return f"invalid pattern {_js_json(pattern)}"
    for keyword in _SUBSCHEMA_KEYWORDS:
        if keyword in node:
            problem = _prepare_for_validation(node[keyword])
            if problem is not None:
                return problem
    items = node.get("items", MISSING)
    for subschema in items if isinstance(items, list) else [] if items is MISSING else [items]:
        problem = _prepare_for_validation(subschema)
        if problem is not None:
            return problem
    for keyword in _SUBSCHEMA_LIST_KEYWORDS:
        listed = node.get(keyword, MISSING)
        if listed is MISSING:
            continue
        if not isinstance(listed, list):
            return f"`{keyword}` is not an array"
        for subschema in listed:
            problem = _prepare_for_validation(subschema)
            if problem is not None:
                return problem
    for keyword in _SUBSCHEMA_MAP_KEYWORDS:
        mapped = node.get(keyword, MISSING)
        if mapped is MISSING:
            continue
        if not isinstance(mapped, dict):
            return f"`{keyword}` is not an object"
        for key, subschema in mapped.items():
            if keyword == "patternProperties" and not is_reg_exp_source(key):
                return f"invalid pattern {_js_json(key)}"
            if keyword == "dependencies" and isinstance(subschema, list):
                continue
            problem = _prepare_for_validation(subschema)
            if problem is not None:
                return problem
    return None


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_json_type(value: Any) -> bool:
    return isinstance(value, str) and value in _JSON_TYPES


# Group openings JavaScript's ``u``-flag regular expressions accept: plain groups, non-capturing
# groups, lookarounds and named groups. Python's inline flags (``(?i)``) and ``(?P...)`` are
# syntax errors in JavaScript.
_JS_GROUP_OPENING = re.compile(r"\(\?(?![:=!]|<[=!]|<[A-Za-z_$][\w$]*>)")


def is_reg_exp_source(value: Any) -> bool:
    """Whether ``new RegExp(value, "u")`` accepts ``value``."""
    if not isinstance(value, str):
        return False
    if _JS_GROUP_OPENING.search(value.replace("\\\\", "").replace("\\(", "")):
        return False
    try:
        re.compile(value)
        return True
    except re.error:
        return False


def _to_issues(errors: Sequence[OutputUnit]) -> list[dict[str, Any]]:
    failures: list[dict[str, Any]] = []
    index = 0
    while index < len(errors):
        unit = errors[index]
        rejected = errors[index + 1] if index + 1 < len(errors) else None
        if (
            _CLOSED_OBJECT_KEYWORD.search(unit["keywordLocation"])
            and rejected is not None
            and rejected["keyword"] == "false"
        ):
            path = decode_json_pointer(rejected["instanceLocation"])
            key = path[-1] if path else None
            failures.append(
                {
                    "keyword": "false",
                    "location": rejected["instanceLocation"],
                    "message": f"Unrecognized key: {_js_json(key)}",
                    "object": unit["instanceLocation"],
                }
            )
            index += 1
        else:
            failures.append(
                {
                    "keyword": unit["keyword"],
                    "location": unit["instanceLocation"],
                    "message": unit["error"],
                }
            )
        index += 1

    relevant = [
        failure
        for failure in failures
        if "object" not in failure
        or not any(
            "object" not in other
            and (
                other["location"] == failure["location"]
                or other["location"].startswith(f"{failure['location']}/")
            )
            for other in failures
        )
    ]
    issues: list[dict[str, Any]] = []
    for position, failure in enumerate(relevant):
        following = relevant[position + 1] if position + 1 < len(relevant) else None
        if following is not None:
            if following["location"].startswith(f"{failure['location']}/"):
                continue
            if failure["keyword"] == "$ref" and following["location"] == failure["location"]:
                continue
        path = decode_json_pointer(failure.get("object", failure["location"]))
        issues.append(
            {"message": failure["message"]}
            if len(path) == 0
            else {
                "message": failure["message"],
                "path": path,
            }
        )
    return issues
