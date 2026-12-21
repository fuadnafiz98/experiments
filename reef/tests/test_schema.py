import base64
import struct

import pytest

from reef.schema import merge_schema, normalize_id, validate_row

METRIC = "cosine_distance"


def test_inference_and_failed_row_atomicity():
    schema = {}
    row = {"id": 1, "title": "a", "ints": [1, 2], "ok": True, "unknown": None}
    assert validate_row(row, schema, METRIC) == row
    assert {key: value["type"] for key, value in schema.items()} == {
        "id": "uint",
        "title": "string",
        "ints": "[]int",
        "ok": "bool",
    }
    with pytest.raises(ValueError):
        validate_row({"id": 2, "title": 3, "new": True}, schema, METRIC)
    assert "new" not in schema


def test_vectors_decode_and_validate_precision_and_dimensions():
    data = base64.b64encode(struct.pack("<2f", 0.125, -0.5)).decode()
    schema = merge_schema({}, {"other": "[2]f16", "late": "[][2]f32"}, METRIC)
    row = validate_row({"id": "a", "vector": data, "other": data, "late": [[1, 0]]}, schema, METRIC)
    assert row == {"id": "a", "vector": [0.125, -0.5], "other": [0.125, -0.5], "late": [[1.0, 0.0]]}
    assert schema["vector"]["type"] == "[2]f32"
    assert schema["other"]["ann"] is True
    assert schema["late"]["ann"] == {"late_interaction": True}
    for vector in ([0], [1e30, 0], [float("nan"), 0], [True, 1], "???"):
        with pytest.raises(ValueError):
            validate_row({"id": "a", "other": vector}, schema, METRIC)


def test_typed_values_and_limits():
    schema = merge_schema(
        {}, {"id": "uuid", "payload": "bytes", "ts": "datetime", "weight": "uint"}, METRIC
    )
    row = validate_row(
        {
            "id": "D70DB79A-EEF3-465B-AC61-B465C3F274DF",
            "payload": "AA==",
            "ts": "2025-01-03T02:03:04-02:00",
            "weight": 2**64 - 1,
        },
        schema,
        METRIC,
    )
    assert row["id"] == "d70db79a-eef3-465b-ac61-b465c3f274df"
    assert row["ts"] == "2025-01-03T04:03:04.000000000Z"
    assert row["payload"] == "AA=="
    for value in (True, -1, 2**64, "é" * 33):
        with pytest.raises(ValueError):
            normalize_id(value, {})
    with pytest.raises(ValueError):
        validate_row({"id": 1, "text": "é" * 2049}, {}, METRIC)
    with pytest.raises(ValueError):
        validate_row({"id": "a", "$invalid": 0}, {}, METRIC)


def test_schema_updates_keep_type_and_filterability():
    schema = merge_schema(
        {}, {"text": "string", "new": {"type": "string", "full_text_search": {}}}, METRIC
    )
    updated = merge_schema(
        schema, {"text": {"full_text_search": {"k1": 0.5}}, "new": {"drop": True}}, METRIC
    )
    assert updated["text"]["filterable"] is True
    assert schema["new"]["filterable"] is False
    assert "new" not in updated
    with pytest.raises(ValueError):
        merge_schema(schema, {"text": "int"}, METRIC)
    with pytest.raises(ValueError):
        merge_schema(schema, {"id": {"drop": True}}, METRIC)


def test_schema_metadata_rendering():
    from reef.schema import public_schema

    schema = merge_schema({}, {"text": {"type": "string", "full_text_search": True}}, METRIC)
    validate_row({"id": 1, "vector": [1, 0]}, schema, METRIC)
    schema_response = public_schema(schema, METRIC)
    metadata_response = public_schema(schema, METRIC, metadata=True)
    assert schema_response["id"]["filterable"] is None
    assert metadata_response["id"] == {"type": "uint"}
    assert schema_response["vector"]["ann"] is True
    assert metadata_response["vector"] == {"type": "[2]f32", "ann": {"distance_metric": METRIC}}
    assert metadata_response["text"]["full_text_search"]["tokenizer"] == "word_v4"
