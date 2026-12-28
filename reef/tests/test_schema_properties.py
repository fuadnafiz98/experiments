import base64
import json
import random
import struct
from copy import deepcopy
from uuid import UUID

import pytest

from reef.schema import merge_schema, public_schema, validate_row

METRIC = "cosine_distance"


def _wire_vector(values):
    return base64.b64encode(struct.pack(f"<{len(values)}f", *values)).decode("ascii")


def test_typed_rows_roundtrip_through_json_and_metadata():
    rng = random.Random(901357)
    schema = merge_schema(
        {},
        {
            "id": "uuid",
            "vector": "[3]f32",
            "half": "[3]f16",
            "bytes_vector": "[3]i8",
            "multi": "[][3]f32",
            "sparse": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}},
            "data": "bytes",
            "text": {"type": "[]string", "full_text_search": {"k1": 0.9}},
            "signed": "int",
            "unsigned": "[]uint",
            "timestamp": "datetime",
            "enabled": "bool",
        },
        METRIC,
    )
    metadata = public_schema(schema, METRIC, metadata=True)
    imported = merge_schema({}, json.loads(json.dumps(metadata)), METRIC)
    assert public_schema(imported, METRIC, metadata=True) == metadata

    for index in range(120):
        floating = [rng.uniform(-100, 100) for _ in range(3)]
        float32 = struct.unpack("<3f", struct.pack("<3f", *floating))
        integers = [rng.randint(-128, 127) for _ in range(3)]
        row = {
            "id": str(UUID(int=rng.getrandbits(128))).upper(),
            "vector": _wire_vector(floating) if index % 2 else floating,
            "half": _wire_vector(float32),
            "bytes_vector": _wire_vector(integers) if index % 2 else integers,
            "multi": [[1, 0, 0], _wire_vector(floating)],
            "sparse": {"fin": float32[0]},
            "data": base64.b64encode(rng.randbytes(index)).decode("ascii"),
            "text": ["β", "café", str(index)],
            "signed": rng.randrange(-(2**63), 2**63),
            "unsigned": [rng.getrandbits(64), 2**64 - 1],
            "timestamp": f"2025-03-15 01:00:00.{123_000_000 + index:09d}+02:00",
            "enabled": rng.choice([None, False, True]),
        }
        original = deepcopy(row)
        normalized = validate_row(row, schema, METRIC)
        assert row == original
        assert normalized["vector"] == list(float32)
        assert normalized["half"] == list(struct.unpack("<3e", struct.pack("<3e", *float32)))
        assert normalized["bytes_vector"] == integers
        assert all(type(value) is int for value in normalized["bytes_vector"])
        assert normalized["multi"] == [[1.0, 0.0, 0.0], list(float32)]
        assert normalized["timestamp"] == "2025-03-14T23:00:00.123000000Z"
        wire = json.loads(json.dumps(normalized, allow_nan=False))
        assert validate_row(wire, imported, METRIC) == normalized


@pytest.mark.parametrize(
    "update",
    [
        None,
        [],
        {"a": None},
        {"a": {"type": []}},
        {"a": {"type": "string", "unknown": True}},
        {"a": {"type": "string", "filterable": 1}},
        {"a": {"type": "int", "regex": True}},
        {"a": {"type": "int", "full_text_search": {}}},
        {"a": {"type": "string", "full_text_search": {"b": float("nan")}}},
        {"a": {"type": "string", "full_text_search": {"k1": 0}}},
        {"a": {"type": "string", "full_text_search": {"max_token_length": True}}},
        {"a": {"type": "string", "full_text_search": {"case_sensitive": "true"}}},
        {"a": "[0]f32"},
        {"a": "[10753]f32"},
        {"a": "[][2]f16"},
        {"a": {"type": "[5]f32", "ann": False}},
        {"a": {"type": "[][5]f32", "ann": {"late_interaction": 1}}},
        {"a": {"type": "[5]f32", "ann": {"distance_metric": []}}},
        {"a": {"type": "{}f16", "sparse_knn": {"distance_metric": "cosine_distance"}}},
        {"a": {"type": "{}f16", "filterable": True}},
        {"a": {"drop": 1}},
        {"a": {"drop": True, "type": "int"}},
        {"id": "int"},
        {"$reserved": "string"},
        {"é" * 65: "string"},
    ],
)
def test_malformed_schema_raises_value_error_without_changing_original(update):
    schema = merge_schema({}, {"seed": "int"}, METRIC)
    expected = deepcopy(schema)
    with pytest.raises(ValueError):
        merge_schema(schema, update, METRIC)
    assert schema == expected


@pytest.mark.parametrize(
    "kind,value",
    [
        ("[2]f32", "AA=="),
        ("[2]f32", "not-base64"),
        ("[2]f32", [float("inf"), 0]),
        ("[2]f32", [1e300, 0]),
        ("[2]f16", [65520, 0]),
        ("[2]i8", [-129, 127]),
        ("[2]i8", [0.01, 127]),
        ("[2]i8", [127, True]),
        ("[][2]f32", [[1, 2], [1]]),
        ("{}f16", {"a": float("nan")}),
        ("{}f16", {str(index): 1 for index in range(4097)}),
        ("{}f16", {"\ud800": 1}),
    ],
)
def test_invalid_typed_vector_rolls_back_inferred_attributes(kind, value):
    schema = merge_schema({}, {"v": kind}, METRIC)
    expected = deepcopy(schema)
    with pytest.raises(ValueError):
        validate_row({"id": 13, "new_field": True, "v": value}, schema, METRIC)
    assert schema == expected


def test_existing_embedding_config_survives_unrelated_settings_update():
    schema = {"text": {"type": "string", "embed": {"model": "existing"}, "filterable": True}}
    updated = merge_schema(schema, {"text": {"filterable": False}}, METRIC)
    assert updated["text"]["embed"] == schema["text"]["embed"]
    assert updated["text"]["filterable"] is False
    with pytest.raises(ValueError, match="embedding"):
        merge_schema(schema, {"text": {"embed": {"model": "local/hash-v1"}}}, METRIC)


def test_embedding_defaults_target_validation_and_removal():
    schema = merge_schema({}, {"body": {"embed": "local/hash-v1"}}, METRIC)
    assert schema["body"]["type"] == "string"
    assert schema["body"]["embed"] == {
        "model": "local/hash-v1",
        "dims": 512,
        "attribute": "embed_body",
    }
    assert schema["embed_body"] == {"type": "[512]f32", "ann": True, "filterable": False}
    assert validate_row({"id": 13, "embed_body": [0] * 512}, schema, METRIC)["id"] == 13
    assert merge_schema(schema, {"body": {"embed": "local/hash-v1"}}, METRIC) == schema
    removed = merge_schema(schema, {"body": {"embed": None}}, METRIC)
    assert "embed" not in removed["body"]
    assert removed["embed_body"] == schema["embed_body"]


def test_embedding_reuses_declared_vector_and_rejects_bad_targets():
    config = {"embed": {"model": "local/hash-v1", "dims": 8, "attribute": "v"}}
    schema = merge_schema({}, {"v": "[8]f32", "body": config}, METRIC)
    assert schema["body"]["embed"]["attribute"] == "v"
    for updates in (
        {"v": "[9]f32", "body": config},
        {"body": {"type": "[]string", **config}},
        {"subject": config, "body": config},
        {"$embed_unconfigured": "[8]f32"},
        {"body": {"embed": {"model": "local/hash-v1", "dims": True}}},
    ):
        with pytest.raises(ValueError):
            merge_schema({}, updates, METRIC)


def test_embedding_model_adapter_enforces_provider_dimensions(monkeypatch):
    import sys
    from types import ModuleType

    provider = ModuleType("reef.models")

    def model_dims(model):
        if model != "custom":
            raise ValueError(f"Unknown embedding model {model}")
        return 768

    def validate_model_shape(model, dims, dtype):
        if model_dims(model) != dims or dtype not in {"f32", "f16"}:
            raise ValueError(f"Model {model} requires 768 dimensions and float precision")

    provider.model_dims = model_dims
    provider.model_dtype = lambda model: "f32"
    provider.validate_model_shape = validate_model_shape
    monkeypatch.setitem(sys.modules, "reef.models", provider)
    schema = merge_schema({}, {"body": {"embed": "custom"}}, METRIC)
    assert schema["body"]["embed"]["dims"] == 768
    assert schema["embed_body"]["type"] == "[768]f32"
    with pytest.raises(ValueError, match="requires 768"):
        merge_schema({}, {"body": {"embed": {"model": "custom", "dims": 512}}}, METRIC)
    with pytest.raises(ValueError, match="Unknown embedding model"):
        merge_schema({}, {"body": {"embed": "unknown"}}, METRIC)
