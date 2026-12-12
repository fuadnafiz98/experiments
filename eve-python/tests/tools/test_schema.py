"""Port of ``tools/schema.test.ts``.

Zod schemas map to pydantic model classes (the Python counterpart ``tools/schema.py`` accepts);
the AI SDK's ``asSchema`` maps to ``ModelSchema`` (``json_schema`` and async ``validate``).
"""

from __future__ import annotations

import copy
import inspect
import warnings
from collections.abc import Callable
from typing import Any
from unittest.mock import Mock

import pytest
from pydantic import BaseModel, ConfigDict

from eve_python.testing.matchers import match_object
from eve_python.tools.schema import (
    UNSPECIFIED_INPUT_SCHEMA,
    ModelSchema,
    ToolSchema,
    TypeValidationError,
    define_json_schema,
    is_tool_schema,
    serialize_input_schema,
    serialize_model_input_schema,
    serialize_output_schema,
    to_input_schema,
    to_model_schema,
    to_output_schema,
)


def validate(schema: Any, value: Any) -> dict[str, Any]:
    result = schema.validate(value)
    if inspect.isawaitable(result):
        raise AssertionError("Expected synchronous validation.")
    assert isinstance(result, dict)
    return result


# --- defineJsonSchema


def test_validates_values_against_the_json_schema() -> None:
    schema = define_json_schema(
        {
            "additionalProperties": False,
            "properties": {"prompt": {"type": "string"}},
            "required": ["prompt"],
            "type": "object",
        }
    )
    assert validate(schema, {}) == {
        "issues": [{"message": 'Instance does not have required property "prompt".'}]
    }
    assert validate(schema, {"prompt": 42}) == {
        "issues": [
            {"message": 'Instance type "number" is invalid. Expected "string".', "path": ["prompt"]}
        ]
    }
    assert "issues" in validate(schema, {"extra": True, "prompt": "Choose."})
    assert validate(schema, {"prompt": "Choose."}) == {"value": {"prompt": "Choose."}}


def test_advertises_the_source_schema_verbatim_through_fresh_copies() -> None:
    source: dict[str, Any] = {
        "anyOf": [{"required": ["page_id"]}, {"required": ["data_source_id"]}],
        "properties": {
            "data_source_id": {"type": "string"},
            "page_id": {"format": "uuid", "type": "string"},
        },
        "type": "object",
    }
    schema = define_json_schema(source)
    emitted = serialize_input_schema(schema)
    assert emitted == source
    assert emitted is not source
    assert emitted is not None
    emitted["type"] = "mutated"
    assert serialize_output_schema(schema) == source


def test_enforces_composition_keywords_that_tool_servers_commonly_emit() -> None:
    schema = define_json_schema(
        {
            "properties": {
                "pages": {
                    "items": {
                        "anyOf": [{"required": ["page_id"]}, {"required": ["title"]}],
                        "properties": {"page_id": {"type": "string"}, "title": {"type": "string"}},
                        "type": "object",
                    },
                    "type": "array",
                },
                "properties": {
                    "additionalProperties": {"type": ["string", "number", "null"]},
                    "type": "object",
                },
                "target": {
                    "allOf": [
                        {
                            "properties": {"id": {"type": "string"}},
                            "required": ["id"],
                            "type": "object",
                        },
                        {"properties": {"kind": {"enum": ["page", "database"]}}, "type": "object"},
                    ]
                },
                "variant": {
                    "oneOf": [
                        {
                            "properties": {"mode": {"const": "a"}},
                            "required": ["mode"],
                            "type": "object",
                        },
                        {
                            "properties": {"mode": {"const": "b"}},
                            "required": ["mode"],
                            "type": "object",
                        },
                    ]
                },
            },
            "patternProperties": {"^x-": {"type": "string"}},
            "type": "object",
        }
    )
    assert "value" in validate(
        schema,
        {
            "pages": [{"page_id": "1f2e3d4c5b6a79881f2e3d4c5b6a7988"}, {"title": "Notes"}],
            "properties": {"Owner": "Bob", "Points": 3, "Status": None},
            "target": {"id": "db-1", "kind": "database"},
            "variant": {"mode": "b"},
            "x-trace": "abc",
        },
    )
    assert "issues" in validate(schema, {"pages": [{}]})
    assert "issues" in validate(schema, {"properties": {"Owner": {}}})
    assert "issues" in validate(schema, {"target": {"kind": "page"}})
    assert "issues" in validate(schema, {"variant": {"mode": "c"}})
    assert "issues" in validate(schema, {"x-trace": 1})


def test_resolves_defs_definitions_and_inline_json_pointer_references() -> None:
    schema = define_json_schema(
        {
            "$defs": {"item": {"type": "string"}},
            "definitions": {"count": {"type": "integer"}},
            "properties": {
                "count": {"$ref": "#/definitions/count"},
                "item": {"$ref": "#/$defs/item"},
                "same": {"$ref": "#/properties/item"},
            },
            "type": "object",
        }
    )
    assert "value" in validate(schema, {"count": 1, "item": "ok", "same": "ok"})
    assert "issues" in validate(schema, {"item": 42})
    assert "issues" in validate(schema, {"count": 1.5})
    assert "issues" in validate(schema, {"same": 42})


def test_treats_format_as_an_annotation() -> None:
    schema = define_json_schema(
        {"properties": {"page_id": {"format": "uuid", "type": "string"}}, "type": "object"}
    )
    assert "value" in validate(schema, {"page_id": "1f2e3d4c5b6a79881f2e3d4c5b6a7988"})
    assert serialize_input_schema(schema) == {
        "properties": {"page_id": {"format": "uuid", "type": "string"}},
        "type": "object",
    }


PROBE = {"format": "uuid", "maxLength": 3}


@pytest.mark.parametrize(
    ("keyword", "source", "instance"),
    [
        ("additionalItems", {"additionalItems": PROBE, "items": [True]}, lambda v: [0, v]),
        ("additionalProperties", {"additionalProperties": PROBE}, lambda v: {"a": v}),
        ("allOf", {"allOf": [PROBE]}, lambda v: v),
        ("anyOf", {"anyOf": [PROBE]}, lambda v: v),
        ("contains", {"contains": PROBE}, lambda v: [v]),
        ("$defs", {"$defs": {"id": PROBE}, "$ref": "#/$defs/id"}, lambda v: v),
        ("definitions", {"$ref": "#/definitions/id", "definitions": {"id": PROBE}}, lambda v: v),
        (
            "dependencies",
            {"dependencies": {"a": {"properties": {"b": PROBE}}}},
            lambda v: {"a": 1, "b": v},
        ),
        (
            "dependentSchemas",
            {"dependentSchemas": {"a": {"properties": {"b": PROBE}}}},
            lambda v: {"a": 1, "b": v},
        ),
        ("else", {"else": PROBE, "if": False}, lambda v: v),
        ("if", {"else": False, "if": PROBE, "then": True}, lambda v: v),
        ("items", {"items": PROBE}, lambda v: [v]),
        ("items (tuple)", {"items": [PROBE]}, lambda v: [v]),
        ("not", {"not": {"not": PROBE}}, lambda v: v),
        ("oneOf", {"oneOf": [PROBE]}, lambda v: v),
        ("patternProperties", {"patternProperties": {"^a": PROBE}}, lambda v: {"a": v}),
        ("prefixItems", {"prefixItems": [PROBE]}, lambda v: [v]),
        ("properties", {"properties": {"a": PROBE}}, lambda v: {"a": v}),
        ("propertyNames", {"propertyNames": PROBE}, lambda v: {v: 1}),
        ("then", {"if": True, "then": PROBE}, lambda v: v),
        ("unevaluatedItems", {"unevaluatedItems": PROBE}, lambda v: [v]),
        ("unevaluatedProperties", {"unevaluatedProperties": PROBE}, lambda v: {"a": v}),
    ],
)
def test_treats_format_as_an_annotation_under(
    keyword: str, source: dict[str, Any], instance: Callable[[str], Any]
) -> None:
    schema = define_json_schema(source)
    assert "value" in validate(schema, instance("x"))
    assert "issues" in validate(schema, instance("long"))


def test_reads_draft_04_boolean_exclusive_bounds() -> None:
    source: dict[str, Any] = {
        "properties": {
            "percent": {
                "exclusiveMaximum": True,
                "exclusiveMinimum": True,
                "maximum": 100,
                "minimum": 0,
                "type": "number",
            },
            "ratio": {"exclusiveMaximum": False, "maximum": 1, "type": "number"},
        },
        "type": "object",
    }
    schema = define_json_schema(source)
    assert "value" in validate(schema, {"percent": 50, "ratio": 1})
    assert "issues" in validate(schema, {"percent": 100})
    assert "issues" in validate(schema, {"percent": 0})
    assert "issues" in validate(schema, {"ratio": 1.5})
    assert serialize_input_schema(schema) == source


def test_reports_unrecognized_keys_and_every_failure_at_once() -> None:
    schema = define_json_schema(
        {
            "$defs": {"count": {"type": "integer"}},
            "additionalProperties": False,
            "properties": {
                "command": {"type": "string"},
                "count": {"$ref": "#/$defs/count"},
                "options": {
                    "additionalProperties": False,
                    "properties": {"depth": {"type": "integer"}},
                    "type": "object",
                },
            },
            "required": ["command"],
            "type": "object",
        }
    )
    assert validate(schema, {"command": "ls", "cwd": "/"}) == {
        "issues": [{"message": 'Unrecognized key: "cwd"'}]
    }
    assert validate(schema, {"command": 1, "count": "2", "cwd": "/"}) == {
        "issues": [
            {
                "message": 'Instance type "number" is invalid. Expected "string".',
                "path": ["command"],
            },
            {
                "message": 'Instance type "string" is invalid. Expected "integer".',
                "path": ["count"],
            },
            {"message": 'Unrecognized key: "cwd"'},
        ]
    }
    assert validate(schema, {"command": "ls", "options": {"color": True, "depth": "deep"}}) == {
        "issues": [
            {
                "message": 'Instance type "string" is invalid. Expected "integer".',
                "path": ["options", "depth"],
            },
            {"message": 'Unrecognized key: "color"', "path": ["options"]},
        ]
    }


def test_enforces_draft_07_property_list_dependencies() -> None:
    schema = define_json_schema({"dependencies": {"card": ["billing_address"]}})
    assert "value" in validate(schema, {"billing_address": "1 Main St", "card": "4242"})
    assert "issues" in validate(schema, {"card": "4242"})


def test_fills_omitted_properties_with_their_defaults_after_validation() -> None:
    schema = define_json_schema(
        {
            "$defs": {"depth": {"default": 2, "type": "integer"}},
            "properties": {
                "filter": {"properties": {"depth": {"$ref": "#/$defs/depth"}}, "type": "object"},
                "limit": {"default": 10, "type": "integer"},
                "query": {"default": None, "type": "string"},
                "rows": {
                    "items": {
                        "properties": {"n": {"default": 1, "type": "integer"}},
                        "type": "object",
                    },
                    "type": "array",
                },
                "tags": {"default": ["a"], "type": "array"},
                "variant": {
                    "anyOf": [{"properties": {"mode": {"default": "a"}}, "type": "object"}]
                },
            },
            "type": "object",
        }
    )
    input = {"filter": {}, "rows": [{}, {"n": 5}], "variant": {}}
    assert validate(schema, input) == {
        "value": {
            "filter": {"depth": 2},
            "limit": 10,
            "query": None,
            "rows": [{"n": 1}, {"n": 5}],
            "tags": ["a"],
            "variant": {},
        }
    }
    assert input == {"filter": {}, "rows": [{}, {"n": 5}], "variant": {}}
    assert validate(schema, {"limit": 3, "query": "open"}) == {
        "value": {"limit": 3, "query": "open", "tags": ["a"]}
    }
    assert "issues" in validate(schema, {"limit": "3"})

    first = validate(schema, {})
    first["value"]["tags"].append("b")
    assert validate(schema, {})["value"]["tags"] == ["a"]


def test_reports_only_the_deepest_failure_of_each_chain_with_its_path() -> None:
    schema = define_json_schema(
        {
            "properties": {
                "pages": {
                    "items": {"properties": {"a/b": {"type": "string"}}, "type": "object"},
                    "type": "array",
                }
            },
            "type": "object",
        }
    )
    assert validate(schema, {"pages": [{"a/b": 1}]}) == {
        "issues": [
            {
                "message": 'Instance type "number" is invalid. Expected "string".',
                "path": ["pages", "0", "a/b"],
            }
        ]
    }


@pytest.mark.parametrize(
    ("label", "source"),
    [
        ("an unknown type name", {"properties": {"value": {"type": "any"}}, "type": "object"}),
        ("a non-array enum", {"properties": {"state": {"enum": "open"}}, "type": "object"}),
        ("an invalid pattern", {"properties": {"id": {"pattern": "(?i)abc", "type": "string"}}}),
        ("an invalid pattern property", {"patternProperties": {"(?i)x": {"type": "string"}}}),
        (
            "an invalid pattern under dependencies",
            {"dependencies": {"a": {"properties": {"id": {"pattern": "(?i)abc"}}}}},
        ),
        ("a non-array required", {"required": "id", "type": "object"}),
        (
            "an unresolvable reference",
            {"properties": {"a": {"$ref": "https://example.com/a.json"}}},
        ),
    ],
)
def test_advertises_but_passes_values_through_unvalidated(
    label: str, source: dict[str, Any]
) -> None:
    with warnings.catch_warnings(record=True) as warned:
        warnings.simplefilter("always")
        schema = define_json_schema(source)
        assert serialize_input_schema(schema) == source
        assert validate(schema, {"a": 1, "id": 1, "state": 1, "value": 1, "x": 1}) == {
            "value": {"a": 1, "id": 1, "state": 1, "value": 1, "x": 1}
        }
        assert validate(schema, {"a": 2}) == {"value": {"a": 2}}
    assert len(warned) == 1


def test_runs_the_extra_check_only_after_the_json_schema_accepts_a_value() -> None:
    check = Mock(
        side_effect=lambda value: (
            None if len(set(value["labels"])) == len(value["labels"]) else "Labels must be unique."
        )
    )
    schema = define_json_schema(
        {
            "properties": {"labels": {"items": {"type": "string"}, "type": "array"}},
            "type": "object",
        },
        check,
    )
    assert validate(schema, {"labels": ["a", "b"]}) == {"value": {"labels": ["a", "b"]}}
    assert validate(schema, {"labels": ["a", "a"]}) == {
        "issues": [{"message": "Labels must be unique."}]
    }
    assert "issues" in validate(schema, {"labels": [1]})
    assert check.call_count == 2


def test_does_not_mutate_the_source_while_validating() -> None:
    source: dict[str, Any] = {
        "properties": {"id": {"format": "uuid", "type": "string"}},
        "type": "object",
    }
    snapshot = copy.deepcopy(source)
    schema = define_json_schema(source)
    validate(schema, {"id": "x"})
    assert source == snapshot
    assert list(source) == list(snapshot)


# --- toModelSchema


class City(BaseModel):
    model_config = ConfigDict(extra="forbid")
    city: str


async def test_lowers_standard_schemas_onto_ai_sdk_schemas_the_ai_sdk_uses_as_is() -> None:
    sources: list[Any] = [
        define_json_schema({"properties": {"city": {"type": "string"}}, "type": "object"}),
        City,
    ]
    for source in sources:
        model_schema = to_model_schema(source, "input")
        assert isinstance(model_schema, ModelSchema)
        assert to_model_schema(model_schema, "input") is model_schema
        assert await model_schema.validate({"city": "Paris"}) == {
            "success": True,
            "value": {"city": "Paris"},
        }


async def test_emits_library_schemas_as_the_ai_sdk_would_and_plain_json_schema_as_written() -> None:
    class Units(BaseModel):
        system: str

    class Weather(BaseModel):
        city: str
        units: Units

    json_source: dict[str, Any] = {"properties": {"city": {"type": "string"}}, "type": "object"}
    lowered = to_model_schema(Weather, "input").json_schema
    match_object(
        lowered,
        {"additionalProperties": False, "properties": {"city": {"type": "string"}}},
    )
    # pydantic puts nested models under $defs; every object schema is closed.
    assert lowered["$defs"]["Units"]["additionalProperties"] is False
    assert to_model_schema(define_json_schema(json_source), "input").json_schema == json_source
    assert serialize_model_input_schema(Weather) == lowered
    assert serialize_model_input_schema(json_source) == json_source
    assert serialize_model_input_schema(None) is None


def test_emits_the_requested_direction_of_a_transforming_schema() -> None:
    pytest.skip(
        "Zod transforms have no JSON-Schema-validated pydantic counterpart: pydantic sources "
        "validate against their emitted JSON Schema, so a value is never transformed"
    )


async def test_reports_validation_failures_as_ai_sdk_type_validation_errors_with_the_issues() -> (
    None
):
    schema = to_model_schema(
        define_json_schema({"properties": {"city": {"type": "string"}}, "type": "object"}), "input"
    )
    result = await schema.validate({"city": 1})
    match_object(result, {"success": False})
    error = result["error"]
    assert isinstance(error, TypeValidationError)
    assert error.cause == [
        {"message": 'Instance type "number" is invalid. Expected "string".', "path": ["city"]}
    ]


def _callable_json_schema(schema: dict[str, Any]) -> ToolSchema:
    # testing/callable-schema.ts: a live Standard Schema that emits a fixed JSON Schema.
    checked = define_json_schema(schema)
    return ToolSchema(
        validate=checked.validate,
        json_schema={"input": lambda: dict(schema), "output": lambda: dict(schema)},
        vendor="callable",
    )


async def test_treats_a_callable_standard_schema_as_a_live_model_validator_not_a_lazy_ai_sdk_schema() -> (  # noqa: E501
    None
):
    lowered = to_model_schema(_callable_json_schema({"type": "string"}), "input")
    assert isinstance(lowered, ModelSchema)
    assert lowered.json_schema == {"type": "string"}
    assert await lowered.validate("ok") == {"success": True, "value": "ok"}
    match_object(await lowered.validate(1), {"success": False})


def test_passes_ai_sdk_native_and_absent_schemas_through() -> None:
    native = to_model_schema({"type": "object"}, "input")
    assert to_model_schema(native, "input") is native
    assert to_model_schema(None, "output") is None


async def test_reuses_the_lowered_model_schema_across_calls_for_the_same_source_and_direction() -> (
    None
):
    emit_input = Mock(return_value={"properties": {"query": {"type": "string"}}, "type": "object"})
    source = ToolSchema(
        validate=lambda value: {"value": value},
        json_schema={"input": emit_input, "output": lambda: {"type": "object"}},
        vendor="test",
    )
    first = to_model_schema(source, "input")
    second = to_model_schema(source, "input")
    output = to_model_schema(source, "output")
    assert second is first
    assert output is not first
    assert first.json_schema == second.json_schema
    assert emit_input.call_count == 1


# --- tool schema conversion


def test_resolves_plain_json_schema_into_a_validating_schema() -> None:
    schema = to_input_schema({"items": {"type": "string"}, "maxItems": 1, "type": "array"})
    assert is_tool_schema(schema)
    assert "issues" in validate(schema, ["one", "too many"])


def test_preserves_a_live_validated_schema() -> None:
    schema = _callable_json_schema({"type": "string"})
    assert to_input_schema(schema) is schema
    assert to_output_schema(schema) is schema


def test_serializes_both_directions_of_a_callable_standard_schema() -> None:
    schema = _callable_json_schema({"type": "string"})
    assert serialize_input_schema(schema) == {"type": "string"}
    assert serialize_output_schema(schema) == {"type": "string"}


def test_passes_null_and_undefined_through_every_conversion() -> None:
    # Python has one None for null and undefined.
    assert to_input_schema(None) is None
    assert to_output_schema(None) is None
    assert serialize_input_schema(None) is None
    assert serialize_output_schema(None) is None


def test_serializes_a_live_schema_to_canonical_json_schema_data() -> None:
    class Prompt(BaseModel):
        model_config = ConfigDict(extra="forbid", title=None)  # type: ignore[typeddict-item]
        prompt: str

    match_object(
        serialize_input_schema(Prompt),
        {
            "additionalProperties": False,
            "properties": {"prompt": {"type": "string"}},
            "required": ["prompt"],
            "type": "object",
        },
    )


def test_serializes_and_validates_a_zod_3_input_schema() -> None:
    pytest.skip("Zod 3 has no Python counterpart")


def test_rejects_a_zod_3_output_schema_with_an_actionable_error() -> None:
    pytest.skip("Zod 3 has no Python counterpart")


def test_explains_when_a_standard_schema_cannot_emit_json_schema() -> None:
    schema = ToolSchema(validate=lambda value: {"value": value}, json_schema=None, vendor="example")
    with pytest.raises(Exception) as raised:
        serialize_input_schema(schema)
    assert str(raised.value) == (
        'Standard Schema vendor "example" does not support JSON Schema conversion. Provide a '
        "Standard Schema implementation with JSON Schema conversion or a plain JSON Schema object."
    )


def test_strips_the_schema_version_key_from_serialized_data() -> None:
    assert serialize_input_schema(
        {"$schema": "http://json-schema.org/draft-07/schema#", "type": "object"}
    ) == {"type": "object"}


def test_serializes_each_direction_of_a_transforming_schema() -> None:
    pytest.skip("Zod transforms have no pydantic counterpart in tools/schema.py")


def test_identifies_validating_json_schema_capable_values() -> None:
    assert is_tool_schema(define_json_schema({}))
    assert is_tool_schema(UNSPECIFIED_INPUT_SCHEMA)
    assert not is_tool_schema({"type": "object"})
    assert not is_tool_schema(None)


def test_accepts_any_input_via_unspecified_input_schema() -> None:
    assert validate(UNSPECIFIED_INPUT_SCHEMA, {}) == {"value": {}}
    assert validate(UNSPECIFIED_INPUT_SCHEMA, {"extra": True}) == {"value": {"extra": True}}
