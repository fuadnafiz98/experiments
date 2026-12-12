"""Tool input and output schemas: validating values and emitting JSON Schema.

Port of ``tools/schema.ts`` and the parts of ``shared/schema-emission.ts`` it uses
(upstream-eve/packages/eve/src).

eve's schema contract is a Standard Schema validator that can also emit JSON Schema
(``ToolSchema``). Here it is the ``ToolSchema`` class: ``validate(value)`` returns Standard
Schema's result (``{"value": ...}`` or ``{"issues": [{"message", "path"?}]}``) and
``json_schema(direction)`` emits JSON Schema. A schema source is a ``ToolSchema``, a plain JSON
Schema dict, or a pydantic model class (Python's counterpart of a Zod schema: its JSON Schema is
emitted with ``model_json_schema`` and values are validated against that JSON Schema, so issues
read as eve's do).

``to_model_schema`` lowers a schema onto the shape the model port uses (eve lowers onto the AI
SDK's ``Schema``): ``ModelSchema`` with a ``json_schema`` property and an async ``validate`` that
returns ``{"success": True, "value"}`` or ``{"success": False, "error": TypeValidationError}``.
"""

from __future__ import annotations

import copy
import inspect
from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Literal

from eve_python.protocol.events.json import js_stringify
from eve_python.shared.guards import is_object
from eve_python.shared.json import JsonObject, parse_json_object
from eve_python.tools.json_schema_validator import create_cfworker_json_schema_validator

type SchemaDirection = Literal["input", "output"]
type StandardResult = dict[str, Any]


class SchemaEmissionError(Exception):
    pass


class ToolSchema:
    """A validator that also emits JSON Schema (eve's ``ToolSchema``)."""

    def __init__(
        self,
        *,
        validate: Callable[[Any], StandardResult | Awaitable[StandardResult]],
        json_schema: Mapping[SchemaDirection, Callable[[], dict[str, Any]]] | None,
        vendor: str = "eve",
    ) -> None:
        self.vendor = vendor
        self._validate = validate
        self._json_schema = json_schema
        self.plain = False
        self.lowered: dict[SchemaDirection, ModelSchema] = {}

    def validate(self, value: Any) -> StandardResult | Awaitable[StandardResult]:
        return self._validate(value)

    def emitter(self, direction: SchemaDirection) -> Callable[[], dict[str, Any]] | None:
        return None if self._json_schema is None else self._json_schema.get(direction)

    def json_schema(self, direction: SchemaDirection) -> dict[str, Any]:
        emit = self.emitter(direction)
        if emit is None:
            raise SchemaEmissionError(_describe_missing_emitter(self.vendor))
        return emit()


type ToolSchemaSource = ToolSchema | Mapping[str, Any] | type


def is_tool_schema(value: Any) -> bool:
    return (
        isinstance(value, ToolSchema)
        and value.emitter("input") is not None
        and value.emitter("output") is not None
    )


def define_json_schema(
    schema: JsonObject, check: Callable[[Any], str | None] | None = None
) -> ToolSchema:
    def emit() -> dict[str, Any]:
        return copy.deepcopy(schema)

    tool_schema = ToolSchema(
        validate=create_cfworker_json_schema_validator(schema, check),
        json_schema={"input": emit, "output": emit},
    )
    mark_plain_json_schema(tool_schema)
    return tool_schema


def is_plain_json_schema(schema: object) -> bool:
    return isinstance(schema, ToolSchema) and schema.plain


def mark_plain_json_schema(schema: ToolSchema) -> None:
    schema.plain = True


UNSPECIFIED_INPUT_SCHEMA = ToolSchema(
    validate=lambda value: {"value": value},
    json_schema={"input": lambda: {}, "output": lambda: {}},
)


class TypeValidationError(Exception):
    """The AI SDK's ``TypeValidationError``: ``cause`` holds the issues."""

    def __init__(self, *, value: Any, cause: Any) -> None:
        super().__init__(
            f"Type validation failed: Value: {_safe_stringify(value)}.\n"
            f"Error message: {_error_message(cause)}"
        )
        self.name = "AI_TypeValidationError"
        self.value = value
        self.cause = cause


def _safe_stringify(value: Any) -> str:
    try:
        return js_stringify(value)
    except (TypeError, ValueError):
        return str(value)


def _error_message(error: Any) -> str:
    if error is None:
        return "unknown error"
    if isinstance(error, str):
        return error
    if isinstance(error, BaseException):
        return str(error)
    return _safe_stringify(error)


class ModelSchema:
    """A schema lowered for the model port (eve lowers onto the AI SDK's ``Schema``)."""

    def __init__(self, source: ToolSchema, direction: SchemaDirection) -> None:
        self._source = source
        self._direction = direction
        self._json_schema: JsonObject | None = None

    @property
    def json_schema(self) -> JsonObject:
        if self._json_schema is None:
            self._json_schema = _to_model_json_schema(self._source, self._direction)
        return self._json_schema

    async def validate(self, value: Any) -> dict[str, Any]:
        result = self._source.validate(value)
        if inspect.isawaitable(result):
            result = await result
        assert isinstance(result, dict)
        if "issues" not in result:
            return {"success": True, "value": result["value"]}
        return {"success": False, "error": TypeValidationError(value=value, cause=result["issues"])}


def to_model_schema(schema: Any, direction: SchemaDirection) -> Any:
    """Lowers a ``ToolSchema`` (or a plain JSON Schema dict or pydantic model) onto a
    ``ModelSchema``. A ``ModelSchema`` and ``None`` pass through."""
    if schema is None or isinstance(schema, ModelSchema):
        return schema
    source = _to_schema(schema, direction)
    assert source is not None
    cached = source.lowered.get(direction)
    if cached is not None:
        return cached
    lowered = ModelSchema(source, direction)
    source.lowered[direction] = lowered
    return lowered


def _to_model_json_schema(source: ToolSchema, direction: SchemaDirection) -> JsonObject:
    json = _serialize_schema(source, direction)
    assert json is not None
    if is_plain_json_schema(source):
        return json
    closed: JsonObject = _close_object_schemas(json)
    return closed


def _close_object_schemas(schema: Any) -> Any:
    if not is_object(schema):
        return schema
    node: dict[str, Any] = {**schema}
    type = node.get("type")
    if type == "object" or (isinstance(type, list) and "object" in type):
        additional = node.get("additionalProperties")
        node["additionalProperties"] = (
            _close_object_schemas(additional) if is_object(additional) else False
        )
        if is_object(node.get("properties")):
            node["properties"] = {
                key: _close_object_schemas(value) for key, value in node["properties"].items()
            }
    items = node.get("items")
    if isinstance(items, list):
        node["items"] = [_close_object_schemas(item) for item in items]
    elif is_object(items):
        node["items"] = _close_object_schemas(items)
    for keyword in ("allOf", "anyOf", "oneOf"):
        listed = node.get(keyword)
        if isinstance(listed, list):
            node[keyword] = [_close_object_schemas(entry) for entry in listed]
    # eve-python also closes ``$defs``, where pydantic puts nested models (Zod inlines them).
    for keyword in ("definitions", "$defs"):
        if is_object(node.get(keyword)):
            node[keyword] = {
                key: _close_object_schemas(value) for key, value in node[keyword].items()
            }
    return node


def to_input_schema(source: Any) -> ToolSchema | None:
    return _to_schema(source, "input")


def to_output_schema(source: Any) -> ToolSchema | None:
    return _to_schema(source, "output")


def serialize_input_schema(source: Any) -> JsonObject | None:
    return _serialize_schema(source, "input")


def serialize_output_schema(source: Any) -> JsonObject | None:
    return _serialize_schema(source, "output")


def serialize_model_input_schema(source: Any) -> JsonObject | None:
    schema = _to_schema(source, "input")
    return None if schema is None else _to_model_json_schema(schema, "input")


def _to_schema(source: Any, direction: SchemaDirection) -> ToolSchema | None:
    if source is None:
        return None
    if isinstance(source, ToolSchema) and is_tool_schema(source):
        return source
    if _is_pydantic_model(source):
        return _pydantic_schema(source)
    return define_json_schema(_to_json_object(source, direction))


def _is_pydantic_model(source: Any) -> bool:
    return isinstance(source, type) and hasattr(source, "model_json_schema")


def _pydantic_schema(model: type) -> ToolSchema:
    """A pydantic model class as a live (library) schema, eve's Zod counterpart: values are
    checked against its emitted JSON Schema, and the model port closes its object schemas."""
    checked = define_json_schema(emit_json_schema(model, "input"))
    return ToolSchema(
        validate=checked.validate,
        json_schema={
            "input": lambda: emit_json_schema(model, "input"),
            "output": lambda: emit_json_schema(model, "output"),
        },
        vendor="pydantic",
    )


def _serialize_schema(source: Any, direction: SchemaDirection) -> JsonObject | None:
    if source is None:
        return None
    return _to_json_object(source, direction)


def _to_json_object(source: Any, direction: SchemaDirection) -> JsonObject:
    return emit_json_schema(source, direction)


def emit_json_schema(source: Any, direction: SchemaDirection) -> JsonObject:
    if isinstance(source, ToolSchema):
        return _without_schema_version(parse_json_object(source.json_schema(direction)))
    if _is_pydantic_model(source):
        mode = "validation" if direction == "input" else "serialization"
        return _without_schema_version(parse_json_object(source.model_json_schema(mode=mode)))
    return _without_schema_version(parse_json_object(source))


def _describe_missing_emitter(vendor: str) -> str:
    return (
        f'Standard Schema vendor "{vendor}" does not support JSON Schema conversion. Provide a '
        "Standard Schema implementation with JSON Schema conversion or a plain JSON Schema object."
    )


def _without_schema_version(schema: JsonObject) -> JsonObject:
    return {key: value for key, value in schema.items() if key != "$schema"}
