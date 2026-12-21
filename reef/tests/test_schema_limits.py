import pytest

from reef.schema import merge_schema, public_schema, validate_row, value_size

METRIC = "cosine_distance"


@pytest.mark.parametrize(
    "tokenizer",
    ["word_v0", "word_v1", "word_v2", "word_v3", "word_v4", "whitespace", "smartcn", "kuromoji", "nori"],
)
def test_tokenizer_options_round_trip_through_metadata(tokenizer):
    schema = merge_schema(
        {}, {"body": {"type": "string", "full_text_search": {"tokenizer": tokenizer}}}, METRIC
    )
    metadata = public_schema(schema, METRIC, metadata=True)
    assert metadata["body"]["full_text_search"]["tokenizer"] == tokenizer
    assert public_schema(merge_schema({}, metadata, METRIC), METRIC, metadata=True) == metadata


def test_pre_tokenized_array_metadata_requires_case_sensitive_array():
    settings = {"tokenizer": "pre_tokenized_array"}
    schema = merge_schema({}, {"tokens": {"type": "[]string", "full_text_search": settings}}, METRIC)
    metadata = public_schema(schema, METRIC, metadata=True)
    assert metadata["tokens"]["full_text_search"]["case_sensitive"] is True
    assert public_schema(merge_schema({}, metadata, METRIC), METRIC, metadata=True) == metadata
    with pytest.raises(ValueError, match="requires \\[\\]string"):
        merge_schema({}, {"tokens": {"type": "string", "full_text_search": settings}}, METRIC)


@pytest.mark.parametrize(
    "settings",
    [
        {"tokenizer": "unknown"},
        {"language": "unknown"},
        {"tokenizer": "whitespace", "stemming": True},
        {"tokenizer": "kuromoji", "ascii_folding": True},
        {"tokenizer": "smartcn", "language": "english"},
        {"tokenizer": "pre_tokenized_array", "case_sensitive": False},
        {"language": "greek", "remove_stopwords": True},
    ],
)
def test_invalid_tokenizer_options_are_rejected_on_write(settings):
    with pytest.raises(ValueError):
        merge_schema({}, {"tokens": {"type": "[]string", "full_text_search": settings}}, METRIC)


def test_text_filter_indexes_require_the_supported_types():
    with pytest.raises(ValueError, match="Regex requires a string field"):
        merge_schema({}, {"tags": {"type": "[]string", "regex": True}}, METRIC)
    schema = merge_schema({}, {"tags": {"type": "[]string", "glob": True, "fuzzy": True}}, METRIC)
    assert schema["tags"]["filterable"] is False


def test_filterable_arrays_apply_element_and_total_byte_limits():
    text = "é" * 2048
    row = validate_row({"id": 1, "tags": [text] * 2048}, {}, METRIC)
    assert value_size(row["tags"], "[]string") == 8 * 1024 * 1024
    with pytest.raises(ValueError, match="Attribute value exceeds 8 MiB"):
        validate_row({"id": 1, "tags": [text] * 2049}, {}, METRIC)
    with pytest.raises(ValueError, match="String exceeds attribute size limit"):
        validate_row({"id": 1, "tags": [text + "a"]}, {}, METRIC)


def test_document_limit_does_not_commit_inferred_attributes():
    schema = merge_schema(
        {}, {f"a{i}": {"type": "string", "filterable": False} for i in range(8)}, METRIC
    )
    text = "x" * (8 * 1024 * 1024)
    row = {"id": 1, "new_field": True, **dict.fromkeys(schema, text)}
    with pytest.raises(ValueError, match="Document exceeds 64 MiB"):
        validate_row(row, schema, METRIC)
    assert "new_field" not in schema


def test_embedding_alias_does_not_create_an_extra_vector_column():
    schema = merge_schema(
        {}, {"text": {"embed": {"model": "local/hash-v1", "dims": 8, "dtype": "f16"}}}, METRIC
    )
    assert schema["embed_text"]["type"] == "[8]f16"
    assert "$embed_text" not in schema
    metadata = public_schema(schema, METRIC, metadata=True)
    assert metadata["embed_text"] == metadata["$embed_text"]
    imported = merge_schema({}, metadata, METRIC)
    assert "$embed_text" not in imported
    assert public_schema(imported, METRIC, metadata=True) == metadata


def test_enable_embedding_infers_existing_vector_shape():
    schema = merge_schema({}, {"id": "uint", "text": "string", "v": "[8]f16"}, METRIC)
    with pytest.raises(ValueError, match="requires a target attribute"):
        merge_schema(schema, {"text": {"embed": "local/hash-v1"}}, METRIC)
    updated = merge_schema(
        schema, {"text": {"embed": {"model": "local/hash-v1", "attribute": "v"}}}, METRIC
    )
    assert updated["text"]["embed"] == {
        "model": "local/hash-v1",
        "attribute": "v",
        "dims": 8,
        "dtype": "f16",
    }


def test_existing_legacy_embedding_target_retains_its_name():
    schema = {
        "text": {
            "type": "string",
            "filterable": True,
            "embed": {"model": "local/hash-v1", "attribute": "$embed_text", "dims": 8},
        },
        "$embed_text": {"type": "[8]f32", "ann": True, "filterable": False},
    }
    updated = merge_schema(schema, {"text": {"embed": "local/hash-v1"}}, METRIC)
    assert updated == schema
