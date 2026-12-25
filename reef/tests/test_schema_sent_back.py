"""A schema that Reef returned is accepted unchanged, and an empty ann object means ann=true."""

import json
import sqlite3

import pytest
from conftest import settle

from reef.schema import merge_schema, public_schema

METRIC = "cosine_distance"
TEXT_INDEXES = [
    {"full_text_search": True},
    {"full_text_search": {"tokenizer": "word_v3", "k1": 0.9}},
    {"regex": True},
    {"glob": True},
    {"fuzzy": True},
    {"full_text_search": True, "regex": True, "glob": True, "fuzzy": True},
]
EMPTY = {"type": "[2]f32", "ann": {}}


def schemas(client, name):
    """Return the metadata schema and the answer of the schema endpoint."""
    metadata = client.get(f"/v2/namespaces/{name}/metadata")
    schema = client.get(f"/v1/namespaces/{name}/schema")
    assert metadata.status_code == schema.status_code == 200
    return metadata.json()["schema"], schema.json()


def write(client, name, body):
    return client.post(f"/v2/namespaces/{name}", json=body)


@pytest.mark.parametrize("entry", ["uuid", "uint", *({"type": "string", **o} for o in TEXT_INDEXES)])
def test_the_schema_of_an_id_can_be_sent_back(client, entry):
    if isinstance(entry, dict):
        entry = {**entry, "filterable": True}
    created = write(client, "first", {"schema": {"id": entry}, "create_namespace": True})
    assert created.status_code == 200, created.text
    shown = schemas(client, "first")
    for at, schema in enumerate(shown):
        name = f"copy{at}"
        response = write(client, name, {"schema": schema, "create_namespace": True})
        assert response.status_code == 200, response.text
        assert schemas(client, name) == shown
        for target in ("first", name):
            assert write(client, target, {"schema": schema}).status_code == 200
            answer = client.post(f"/v1/namespaces/{target}/schema", json=schema)
            assert answer.status_code == 200 and answer.json() == shown[1]
            assert schemas(client, target) == shown


@pytest.mark.parametrize("options", TEXT_INDEXES)
def test_an_id_is_filterable_unless_the_request_says_otherwise(options):
    assert merge_schema({}, {"id": {"type": "string", **options}}, METRIC)["id"]["filterable"] is True
    with pytest.raises(ValueError, match="id must be filterable"):
        merge_schema({}, {"id": {"type": "string", "filterable": False, **options}}, METRIC)


@pytest.mark.parametrize("metadata", [True, False])
@pytest.mark.parametrize("settings", [True, {}, {"k1": 2, "stemming": True}, False])
def test_a_schema_sent_back_leaves_the_stored_schema_as_it_was(settings, metadata):
    spec = {"type": "string", "filterable": True, "full_text_search": settings}
    stored = merge_schema({}, {"id": spec, "text": spec, "v": "[2]f32"}, METRIC)
    shown = public_schema(stored, METRIC, metadata=metadata)
    assert merge_schema(stored, shown, METRIC) == stored
    changed = {"text": {"full_text_search": {"k1": 3}}}
    assert merge_schema(stored, changed, METRIC)["text"]["full_text_search"] == {"k1": 3}


def test_a_schema_sent_back_starts_no_index_build(client):
    entry = {"type": "string", "filterable": True, "full_text_search": True}
    rows = [{"id": f"word {number}"} for number in range(100)]
    assert write(client, "n", {"schema": {"id": entry}, "upsert_rows": rows}).status_code == 200
    settle(client)
    for schema in schemas(client, "n"):
        assert client.post("/v1/namespaces/n/schema", json=schema).status_code == 200
        index = client.get("/v2/namespaces/n/metadata").json()["index"]
        assert index == {"status": "up-to-date"}


def test_an_empty_ann_object_means_ann_true(client):
    rows = [{"id": 1, "v": [1.0, 2.0]}]
    for name, spec in (("empty", EMPTY), ("on", {"type": "[2]f32", "ann": True})):
        body = {"schema": {"v": spec}, "distance_metric": METRIC, "upsert_rows": rows}
        assert write(client, name, body).status_code == 200
        response = write(client, name, {"upsert_rows": [{"id": 2}]})
        assert response.status_code == 400 and "'v'" in response.text
        assert write(client, name, {"schema": {"v": spec}}).status_code == 200
    assert schemas(client, "empty") == schemas(client, "on")
    metadata, schema = schemas(client, "empty")
    assert metadata["v"]["ann"] == {"distance_metric": METRIC} and schema["v"]["ann"] is True


def test_an_empty_ann_object_needs_a_distance_metric(client):
    body = {"schema": {"v": EMPTY}, "upsert_rows": [{"id": 1, "v": [1.0, 2.0]}]}
    response = write(client, "n", body)
    assert response.status_code == 400 and "Vector writes require distance_metric" in response.text


def test_an_empty_ann_object_is_refused_for_vector_arrays():
    with pytest.raises(ValueError, match="late_interaction"):
        merge_schema({}, {"v": {"type": "[][2]f32", "ann": {}}}, METRIC)


def test_a_stored_empty_ann_object_is_read_as_true(client, tmp_path):
    body = {
        "schema": {"v": {"type": "[2]f32", "ann": True}},
        "distance_metric": METRIC,
        "upsert_rows": [{"id": 1, "v": [1.0, 2.0]}],
    }
    assert write(client, "n", body).status_code == 200
    shown = schemas(client, "n")
    with sqlite3.connect(tmp_path / "test.db") as db:
        (stored,) = db.execute("SELECT schema_json FROM namespaces WHERE name='n'").fetchone()
        schema = json.loads(stored)
        assert schema["v"]["ann"] is True
        schema["v"]["ann"] = {}
        db.execute("UPDATE namespaces SET schema_json=? WHERE name='n'", (json.dumps(schema),))
    assert schemas(client, "n") == shown
    response = write(client, "n", {"upsert_rows": [{"id": 2}]})
    assert response.status_code == 400 and "'v'" in response.text
    assert write(client, "n", {"upsert_rows": [{"id": 2, "v": [2.0, 1.0]}]}).status_code == 200
    assert schemas(client, "n") == shown


def test_public_schema_does_not_change_the_schema_it_renders():
    stored = {"v": {"type": "[2]f32", "ann": {}, "filterable": False}}
    assert public_schema(stored, METRIC)["v"]["ann"] is True
    assert stored["v"]["ann"] == {}
