import base64
import struct

import numpy as np
import pytest
import turbopuffer
from conftest import API_KEY

L2 = "euclidean_squared"
WIDTHS = {"[2]f32": (1.5, -2.0), "[2]f16": (0.5, 3.0), "[2]i8": (7, -128)}


def packed(values):
    return base64.b64encode(struct.pack(f"<{len(values)}f", *values)).decode()


def upsert(client, name, columns, schema=None):
    body = {"distance_metric": L2, "upsert_columns": columns}
    return client.post(f"/v2/namespaces/{name}", json={**body, **({"schema": schema} if schema else {})})


def stored(client, name, attribute):
    body = {"rank_by": ["id", "asc"], "limit": 10, "include_attributes": [attribute]}
    rows = client.post(f"/v2/namespaces/{name}/query", json=body).json()["rows"]
    return {row["id"]: row.get(attribute) for row in rows}


@pytest.mark.parametrize("form", [list, packed], ids=["numbers", "base64"])
@pytest.mark.parametrize("attribute", ["vector", "second", "f1"])
@pytest.mark.parametrize("kind", WIDTHS)
def test_a_declared_vector_column_may_be_packed(client, form, attribute, kind):
    one, other = WIDTHS[kind], tuple(reversed(WIDTHS[kind]))
    schema = {attribute: {"type": kind, "ann": True}}
    columns = {"id": [1, 2], attribute: form([*one, *other]), "tag": ["a", "b"]}
    assert upsert(client, "ns", columns, schema).json()["rows_upserted"] == 2
    assert upsert(client, "ns", {"id": [3], attribute: form(other)}).is_success
    assert upsert(client, "rows", {"id": [1, 2], attribute: [[*one], [*other]]}, schema).is_success
    assert stored(client, "ns", attribute) == {1: [*one], 2: [*other], 3: [*other]}
    found = stored(client, "rows", attribute)
    assert found == {key: value for key, value in stored(client, "ns", attribute).items() if key < 3}


@pytest.mark.parametrize("form", [list, packed], ids=["numbers", "base64"])
def test_the_first_write_of_the_attribute_vector_may_be_packed(client, form):
    assert upsert(client, "ns", {"id": [9, 10], "vector": form([9, 1, 10, 1])}).is_success
    assert upsert(client, "one", {"id": [9], "vector": form([9, 1])}).is_success
    assert stored(client, "ns", "vector") == {9: [9, 1], 10: [10, 1]}
    assert stored(client, "one", "vector") == {9: [9, 1]}


@pytest.mark.parametrize("form", [list, packed], ids=["numbers", "base64"])
@pytest.mark.parametrize("count", [0, 1, 3, 5, 6])
def test_the_length_must_be_ids_times_dimensions(client, form, count):
    schema = {"x": {"type": "[2]f32", "ann": True}}
    assert upsert(client, "ns", {"id": [1], "x": [[1, 2]]}, schema).is_success
    response = upsert(client, "ns", {"id": [1, 2], "x": form([1.0] * count)})
    assert response.status_code == 400 and response.json()["status"] == "error"
    assert stored(client, "ns", "x") == {1: [1, 2]}


def test_other_columns_are_not_unpacked(client):
    plain = {"id": [1, 2], "number": [1.5, 2.5]}
    assert upsert(client, "ns", plain).is_success
    assert stored(client, "ns", "number") == {1: 1.5, 2: 2.5}
    for column in ([1.0, 2.0, 3.0, 4.0], packed([1.0, 2.0, 3.0, 4.0])):
        response = upsert(client, "ns", {"id": [1, 2], "unknown": column})
        assert response.status_code == 400 and "same length" in response.json()["error"]
    many = {"many": {"type": "[][2]f32", "ann": False}}
    for column in ([1.0, 2.0, 3.0, 4.0], packed([1.0, 2.0, 3.0, 4.0])):
        assert upsert(client, "many", {"id": [1, 2], "many": column}, many).status_code == 400


def test_numbers_that_are_not_finite_are_refused(client):
    schema = {"x": {"type": "[2]f32", "ann": True}}
    for column in ([1.0, "a"], [1.0, None], [1.0, True], [1.0, 1e39], packed([1.0, float("nan")])):
        assert upsert(client, "ns", {"id": [1], "x": column}, schema).status_code == 400


def test_the_column_of_an_embedding_may_be_packed(client):
    schema = {"text": {"type": "string", "embed": {"model": "local/hash-v1", "dims": 8}}}
    one, other = [1.0] * 8, [2.0] * 8
    columns = {"id": [1, 2], "text": ["a", "b"], "$embed_text": one + other}
    assert upsert(client, "ns", columns, schema).is_success
    assert stored(client, "ns", "embed_text") == {1: one, 2: other}


@pytest.mark.parametrize("attribute", ["vector", "x"])
def test_the_official_sdk_packs_a_flat_list_and_an_array(client, attribute):
    api = turbopuffer.Turbopuffer(http_client=client, api_key=API_KEY, base_url="http://testserver")
    schema = {attribute: {"type": "[2]f32", "ann": True}}
    flat = [1.5, 2.0, 3.0, 4.5]
    for name, column in (("list", flat), ("array", np.array(flat, dtype=np.float32))):
        columns = {"id": [1, 2], attribute: column}
        api.namespace(name).write(distance_metric=L2, schema=schema, upsert_columns=columns)
        api.namespace(name).write(upsert_columns={**columns, "id": [3, 4]})
        assert stored(client, name, attribute) == {
            1: [1.5, 2.0],
            2: [3.0, 4.5],
            3: [1.5, 2.0],
            4: [3.0, 4.5],
        }
