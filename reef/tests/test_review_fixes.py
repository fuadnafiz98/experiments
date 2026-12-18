import pytest
from fastapi.testclient import TestClient

from reef.api import create_app
from reef.store import Store


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "test.db", "k")
    headers = {"Authorization": "Bearer k"}
    with TestClient(app, headers=headers, raise_server_exceptions=False) as c:
        yield c


def write(client, ns, body):
    return client.post(f"/v2/namespaces/{ns}", json=body)


def docs(client, ns):
    body = {"rank_by": ["id", "asc"], "top_k": 100, "include_attributes": True}
    response = client.post(f"/v2/namespaces/{ns}/query", json=body)
    assert response.status_code == 200, response.text
    return response.json()["rows"]


def check_untyped_empty_array(client, ns):
    assert client.get(f"/v2/namespaces/{ns}/metadata").json()["schema"]["tags"]["type"] == "string"
    assert all(row.get("tags") != [] for row in docs(client, ns))
    for body in [
        {"patch_rows": [{"id": 3, "k": 2}]},
        {"upsert_rows": [{"id": 9, "k": 2}], "upsert_condition": ["k", "Eq", 1]},
        {"patch_by_filter": {"filters": ["k", "Eq", 2], "patch": {"k": 5}}},
        {"patch_rows": [{"id": 1, "x": 1}]},
        {"delete_by_filter": ["k", "Eq", 99]},
    ]:
        assert write(client, ns, body).status_code == 200, (body, write(client, ns, body).text)
    assert write(client, f"{ns}-copy", {"copy_from_namespace": ns}).status_code == 200
    assert docs(client, f"{ns}-copy") == docs(client, ns)
    row = next(row for row in docs(client, ns) if row["id"] == 1)
    assert row.get("tags") is None and row["x"] == 1


def test_untyped_empty_array_then_scalar_in_later_write(client):
    assert (
        write(client, "a", {"upsert_rows": [{"id": 1, "tags": []}, {"id": 3, "k": 1}]}).status_code
        == 200
    )
    assert write(client, "a", {"upsert_rows": [{"id": 2, "tags": "abc"}]}).status_code == 200
    check_untyped_empty_array(client, "a")


def test_untyped_empty_array_then_scalar_in_same_batch(client):
    rows = [{"id": 1, "tags": []}, {"id": 2, "tags": "abc"}, {"id": 3, "k": 1}]
    assert write(client, "b", {"upsert_rows": rows}).status_code == 200
    check_untyped_empty_array(client, "b")


def test_typed_empty_array_is_kept(client):
    assert write(client, "c", {"upsert_rows": [{"id": 1, "tags": ["x"]}]}).status_code == 200
    assert write(client, "c", {"upsert_rows": [{"id": 2, "tags": []}]}).status_code == 200
    assert docs(client, "c")[1]["tags"] == []


@pytest.mark.parametrize("value", [None, []])
def test_untyped_attributes_do_not_bloat_stored_documents(client, tmp_path, value):
    rows = [{"id": i, **{f"field_{i}_{j}": value for j in range(600)}} for i in range(2)]
    response = write(client, "untyped", {"upsert_rows": rows})
    assert response.status_code == 200, response.text
    response = write(
        client,
        "untyped",
        {"patch_rows": [{"id": 0, "marker": True, **{f"extra_{j}": value for j in range(600)}}]},
    )
    assert response.status_code == 200, response.text
    # Query projection omits nulls, so inspect the underlying payloads.
    store = Store(tmp_path / "test.db")
    assert sorted(store.snapshot("untyped")[1], key=lambda row: row["id"]) == [
        {"id": 0, "marker": True},
        {"id": 1},
    ]


@pytest.mark.parametrize("kind", ["string", "[]string"])
def test_enabling_filterable_requires_existing_strings_to_fit(client, kind):
    text = "é" * 2049
    value = text if kind == "string" else ["short", text]
    response = write(
        client,
        "strings",
        {
            "schema": {"text": {"type": kind, "filterable": False}},
            "upsert_rows": [{"id": 1, "text": value, "marker": 1}],
        },
    )
    assert response.status_code == 200, response.text

    update = {"text": {"filterable": True}}
    response = client.post("/v1/namespaces/strings/schema", json=update)
    assert response.status_code == 400
    assert "String exceeds attribute size limit" in response.text
    assert docs(client, "strings") == [{"id": 1, "text": value, "marker": 1}]
    response = write(client, "strings", {"patch_rows": [{"id": 1, "marker": 2}]})
    assert response.status_code == 200, response.text

    shorter = text[:-1] if kind == "string" else ["short", text[:-1]]
    response = write(
        client, "strings", {"schema": update, "patch_rows": [{"id": 1, "text": shorter}]}
    )
    assert response.status_code == 200, response.text
    assert client.get("/v1/namespaces/strings/schema").json()["text"]["filterable"] is True


def test_metadata_vector_schema_round_trips(client):
    body = {"upsert_rows": [{"id": 1, "vector": [1, 2]}], "distance_metric": "cosine_distance"}
    assert write(client, "v", body).status_code == 200
    schema = client.get("/v2/namespaces/v/metadata").json()["schema"]
    assert schema["vector"]["ann"] == {"distance_metric": "cosine_distance"}
    body = {"schema": schema, "upsert_rows": [{"id": 2, "vector": [1, 2]}]}
    assert write(client, "v", body).status_code == 200
    assert client.get("/v2/namespaces/v/metadata").json()["schema"] == schema
    v1 = client.get("/v1/namespaces/v/schema").json()
    assert write(client, "v", {"schema": v1}).status_code == 200
    assert client.get("/v1/namespaces/v/schema").json() == v1
    vector = {"type": "[2]f32", "ann": True}
    body = {"schema": {"vector": vector}, "upsert_rows": [{"id": 3, "vector": [1, 2]}]}
    assert write(client, "v", body).status_code == 200
    vector["ann"] = {"distance_metric": "euclidean_squared"}
    response = write(client, "v", body)
    assert response.status_code == 400 and "ann" in response.text


def test_dict_ann_accepts_true_later(client):
    vector = {"type": "[2]f32", "ann": {"distance_metric": "cosine_distance"}}
    body = {
        "schema": {"vector": vector},
        "upsert_rows": [{"id": 1, "vector": [1, 2]}],
        "distance_metric": "cosine_distance",
    }
    assert write(client, "w", body).status_code == 200
    body = {
        "schema": {"vector": {"type": "[2]f32", "ann": True}},
        "upsert_rows": [{"id": 2, "vector": [1, 2]}],
    }
    assert write(client, "w", body).status_code == 200


@pytest.mark.parametrize(
    "body",
    [
        {"upsert_rows": [{"id": 1, "a": "x"}, {"id": 1, "a": "y"}]},
        {"upsert_rows": [{"id": 1}], "upsert_columns": {"id": [1], "a": ["y"]}},
        {"patch_rows": [{"id": 5, "a": "x"}], "patch_columns": {"id": [5], "a": ["y"]}},
        {"patch_rows": [{"id": 5, "a": "x"}, {"id": 5, "a": "y"}]},
        {"deletes": [5, 5]},
        {"upsert_rows": [{"id": 2, "a": "x"}], "deletes": [2]},
        {"upsert_rows": [{"id": 5, "a": "x"}], "patch_rows": [{"id": 5, "b": 1}]},
        {"patch_rows": [{"id": 5, "b": 1}], "deletes": [5]},
        {
            "delete_by_filter": ["a", "Eq", "old"],
            "upsert_rows": [{"id": 5, "a": "new"}],
            "patch_rows": [{"id": 5, "b": 5}],
        },
    ],
)
def test_duplicate_ids_in_one_write_are_rejected(client, body):
    assert write(client, "d", {"upsert_rows": [{"id": 5, "a": "old"}]}).status_code == 200
    response = write(client, "d", body)
    assert response.status_code == 400 and "duplicate" in response.text
    assert docs(client, "d") == [{"id": 5, "a": "old"}]


def test_duplicate_uuid_spellings_are_rejected(client):
    ids = ["12345678-1234-5678-1234-567812345678", "12345678123456781234567812345678"]
    body = {"schema": {"id": "uuid"}, "upsert_rows": [{"id": i} for i in ids]}
    assert write(client, "u", body).status_code == 400


def test_filter_delete_then_upsert_same_id_is_allowed(client):
    assert write(client, "f", {"upsert_rows": [{"id": 1, "a": "old"}]}).status_code == 200
    body = {"delete_by_filter": ["a", "Eq", "old"], "upsert_rows": [{"id": 1, "a": "new"}]}
    assert write(client, "f", body).status_code == 200
    assert docs(client, "f") == [{"id": 1, "a": "new"}]
