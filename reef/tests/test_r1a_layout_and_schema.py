"""An unchanged sharding setting may be sent again, and the schema answer shows sparse_knn."""

import pytest

from reef import schema as schemas_module
from reef.store import Store

SPARSE = {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}}
REFUSAL = "Set layout on creation or copy into a new namespace"


def write(client, name, body):
    return client.post(f"/v2/namespaces/{name}", json=body)


def schemas(client, name):
    """The schema in the metadata, and the answer of the schema endpoint."""
    metadata = client.get(f"/v2/namespaces/{name}/metadata").json()["schema"]
    return metadata, client.get(f"/v1/namespaces/{name}/schema").json()


@pytest.mark.parametrize("count", [1, 8])
def test_the_same_sharding_may_be_sent_with_every_write(client, count):
    sharding = {"num_shards": count}
    for key in range(3):
        response = write(client, "n", {"upsert_rows": [{"id": key, "a": key}], "sharding": sharding})
        assert response.status_code == 200, response.text
    for body in (
        {"patch_rows": [{"id": 1, "a": 5}]},
        {"patch_by_filter": {"filters": ["a", "Eq", 5], "patch": {"a": 6}}},
        {"deletes": [0]},
        {"schema": {"b": "int"}},
        {"create_namespace": True},
    ):
        response = write(client, "n", {**body, "sharding": sharding})
        assert response.status_code == 200, response.text
    metadata = client.get("/v2/namespaces/n/metadata").json()
    assert metadata["approx_row_count"] == 2
    assert metadata.get("sharding") == (sharding if count > 1 else None)


@pytest.mark.parametrize(
    "sharding",
    [{"num_shards": 7}, {"num_shards": 1}, {"num_shards": 8.0}, {"num_shards": 8, "key": "a"}, {}, None],
)
def test_another_sharding_is_refused(client, sharding):
    body = {"upsert_rows": [{"id": 1}], "sharding": {"num_shards": 8}}
    assert write(client, "n", body).status_code == 200
    response = write(client, "n", {"upsert_rows": [{"id": 2}], "sharding": sharding})
    assert response.status_code == 400 and REFUSAL in response.text
    assert client.get("/v2/namespaces/n/metadata").json()["approx_row_count"] == 1


@pytest.mark.parametrize("sharding", [{"num_shards": 2}, {"num_shards": True}])
def test_an_unsharded_namespace_gets_no_shards(client, sharding):
    assert write(client, "n", {"upsert_rows": [{"id": 1}]}).status_code == 200
    response = write(client, "n", {"upsert_rows": [{"id": 2}], "sharding": sharding})
    assert response.status_code == 400 and REFUSAL in response.text


def test_text_is_embedded_before_the_write_lock_when_the_sharding_is_repeated(tmp_path):
    store = Store(tmp_path / "test.db")
    schema = {"text": {"type": "string", "embed": "local/hash-v1"}}
    body = {"upsert_rows": [{"id": 1, "text": "x"}], "sharding": {"num_shards": 4}}
    store.submit("n", {"schema": schema, **body})
    with store.transaction() as db:
        assert store.prepare(db, "n", body) is not None
        assert store.prepare(db, "n", {**body, "sharding": {"num_shards": 5}}) is None
    store.submit("n", body)


def test_the_schema_answer_shows_sparse_knn(client):
    created = write(client, "n", {"schema": {"id": "uint", "s": SPARSE}, "create_namespace": True})
    assert created.status_code == 200, created.text
    metadata, answer = schemas(client, "n")
    assert answer["s"]["sparse_knn"] == metadata["s"]["sparse_knn"] == SPARSE["sparse_knn"]
    for name, schema in (("copy", answer), ("other", metadata)):
        body = {"schema": schema, "upsert_rows": [{"id": 1, "s": {"a": 1.0}}]}
        response = write(client, name, body)
        assert response.status_code == 200, response.text
        assert schemas(client, name) == (metadata, answer)
        ranked = {"rank_by": ["s", "SparseKNN", {"a": 1.0}], "limit": 1}
        assert client.post(f"/v2/namespaces/{name}/query", json=ranked).json()["rows"][0]["id"] == 1
        updated = client.post(f"/v1/namespaces/{name}/schema", json=answer)
        assert updated.status_code == 200 and updated.json() == answer


def test_an_attribute_without_sparse_knn_does_not_show_it(client):
    schema = {"id": "uint", "s": "{}f16", "a": "int"}
    assert write(client, "n", {"schema": schema, "create_namespace": True}).status_code == 200
    assert all("sparse_knn" not in entry for shown in schemas(client, "n") for entry in shown.values())


def test_the_older_schema_answer_leaves_out_sparse_knn(monkeypatch):
    stored = {"s": {"type": "sparse_vector", "sparse_knn": True}}
    assert "sparse_knn" in schemas_module.public_schema(stored, None)["s"]
    monkeypatch.setenv("REEF_LEGACY_SCHEMA", "1")
    assert "sparse_knn" not in schemas_module.public_schema(stored, None)["s"]
    assert "sparse_knn" in schemas_module.public_schema(stored, None, metadata=True)["s"]
