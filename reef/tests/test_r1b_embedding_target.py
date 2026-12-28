"""An embedding that names a new target attribute, as https://turbopuffer.com/docs/embedding shows."""

import pytest

URL = "/v2/namespaces/ns"
HASH = "local/hash-v1"


def create(client, embed, *, url=URL, **schema):
    body = {
        "upsert_rows": [{"id": 1, "text": "walrus narwhal"}],
        "distance_metric": "cosine_distance",
        "schema": {"text": {"type": "string", "embed": {"model": HASH} | embed}, **schema},
    }
    return client.post(url, json=body)


def schema_of(client):
    return client.get("/v1/namespaces/ns/schema").json()


def test_the_example_with_supplied_vectors(client):
    """Follow the example "Supplying your own vectors", with the built-in model."""
    created = create(client, {"attribute": "vector", "dims": 1024})
    assert created.status_code == 200, created.text
    assert schema_of(client)["vector"]["type"] == "[1024]f32"
    supplied = [1.0] + [0.0] * 1023
    later = [
        [{"id": 2, "vector": supplied, "text": "pufferfish"}, {"id": 3, "vector": supplied}],
        [{"id": 4, "vector": supplied, "text": "manatee"}, {"id": 5, "text": "octopus cuttlefish"}],
    ]
    for rows in later:
        assert client.post(URL, json={"upsert_rows": rows}).is_success
    query = {
        "rank_by": ["text", "ANN", ["Embed", "octopus cuttlefish"]],
        "include_attributes": ["vector"],
        "limit": 10,
    }
    rows = client.post(f"{URL}/query", json=query).json()["rows"]
    assert rows[0]["id"] == 5 and rows[0]["$dist"] == pytest.approx(0, abs=1e-6)
    vectors = {row["id"]: row["vector"] for row in rows}
    assert vectors.keys() == {1, 2, 3, 4, 5}
    assert vectors[2] == vectors[3] == vectors[4] == supplied
    assert len(vectors[1]) == 1024


@pytest.mark.parametrize(
    ("embed", "kind"),
    [({}, "[512]f32"), ({"dims": 64}, "[64]f32"), ({"dims": 64, "dtype": "f16"}, "[64]f16")],
)
@pytest.mark.parametrize("version", ["v1", "v2"])
def test_the_new_attribute_has_the_shape_of_the_model(client, embed, kind, version):
    url = f"/{version}/namespaces/ns"
    created = create(client, embed | {"attribute": "meaning"}, url=url)
    assert created.status_code == 200, created.text
    schema = schema_of(client)
    assert schema["meaning"]["type"] == kind
    assert schema["text"]["embed"]["attribute"] == "meaning"


def test_the_same_request_again_is_accepted(client):
    embed = {"attribute": "vector"}
    assert create(client, embed).is_success
    before = schema_of(client)
    assert create(client, embed).is_success
    assert schema_of(client) == before


def test_a_target_that_the_request_declares_keeps_its_own_shape(client):
    assert create(client, {"attribute": "vector"}, vector="[64]f16").is_success
    assert schema_of(client)["vector"]["type"] == "[64]f16"


def test_a_target_that_the_namespace_has_keeps_its_own_shape(client):
    rows = {"upsert_rows": [{"id": 1, "vector": [1.0] * 16}], "distance_metric": "cosine_distance"}
    assert client.post(URL, json=rows).is_success
    assert create(client, {"attribute": "vector"}).is_success
    assert schema_of(client)["vector"]["type"] == "[16]f32"


def test_two_embeddings_may_name_two_new_attributes(client):
    title = {"type": "string", "embed": {"model": HASH, "attribute": "b", "dims": 16}}
    body = {
        "upsert_rows": [{"id": 1, "text": "kelp", "title": "forest"}],
        "distance_metric": "cosine_distance",
        "schema": {"text": title | {"embed": title["embed"] | {"attribute": "a"}}, "title": title},
    }
    assert client.post(URL, json=body).is_success
    schema = schema_of(client)
    assert schema["a"]["type"] == schema["b"]["type"] == "[16]f32"


@pytest.mark.parametrize(
    ("embed", "message"),
    [
        ({"attribute": "vector", "dims": 4}, "8 to 10752 dimensions"),
        ({"attribute": "vector", "dims": "64"}, "8 to 10752 dimensions"),
        ({"attribute": "vector", "dtype": "i8"}, "f16 or f32"),
        ({"attribute": "vector", "model": "nobody/none"}, "Unknown embedding model"),
        ({"attribute": "vector", "model": None}, "model name is required"),
        ({"attribute": "vector", "size": 64}, "Invalid embedding configuration"),
        ({"attribute": "text"}, "separate target"),
        ({"attribute": "id"}, "separate target"),
        ({"attribute": 7}, ""),
        ({"attribute": "$hidden"}, "attribute name"),
    ],
)
def test_an_invalid_embedding_is_refused_and_creates_nothing(client, embed, message):
    answer = create(client, embed)
    assert answer.status_code == 400
    assert message in answer.json()["error"]
    assert client.get(f"{URL}/metadata").status_code == 404


def test_two_embeddings_cannot_share_a_new_attribute(client):
    title = {"type": "string", "embed": {"model": HASH, "attribute": "vector"}}
    answer = create(client, {"attribute": "vector"}, title=title)
    assert answer.status_code == 400 and "More than one embedding" in answer.json()["error"]


def test_an_existing_namespace_gets_no_new_vector_attribute(client):
    assert client.post(URL, json={"upsert_rows": [{"id": 1, "text": "kelp"}]}).is_success
    before = schema_of(client)
    answer = create(client, {"attribute": "vector"})
    assert answer.status_code == 400 and "configured at namespace creation" in answer.json()["error"]
    assert schema_of(client) == before
