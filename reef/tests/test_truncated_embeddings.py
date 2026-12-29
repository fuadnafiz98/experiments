"""Embeddings longer than the column: cut only for models whose entry says that they may be."""

import json
import math

import pytest

from compatibility import model_endpoint
from reef import models
from reef.provider import ModelUnavailable, VectorMemory

NS = "/v2/namespaces/docs"
STORED, FULL = 1536, 4096


@pytest.fixture
def register(monkeypatch):
    """Register the model `m` with extra settings, and make the provider answer with given vectors."""
    monkeypatch.setenv("REEF_EMBED_URL", "http://127.0.0.1:1/v1/embeddings")
    monkeypatch.setattr(models, "MEMORY", VectorMemory())

    def configure(vector, **settings):
        entry = {"m": {"dims": [2, 3], "default_dims": 2, "dtypes": ["f16", "f32"]} | settings}
        monkeypatch.setenv("REEF_EMBED_MODELS", json.dumps(entry))
        answer = {"data": [{"index": 0, "embedding": vector}]}
        monkeypatch.setattr(models, "_post", lambda *_: answer)

    return configure


def embed(dtype="f32"):
    return models.embed(["some text"], "m", 2, {}, dtype=dtype)[0]


def test_a_longer_vector_is_cut_and_scaled(register):
    register([3.0, 4.0, 12.0, 1.0], truncate=True)
    assert embed() == pytest.approx([0.6, 0.8])


def test_a_vector_of_the_right_length_is_kept_as_it_is(register):
    register([3.0, 4.0], truncate=True)
    assert embed() == [3.0, 4.0]


def test_the_scaled_values_are_what_the_precision_has_to_hold(register):
    register([3e37, 4e37, 0.0], truncate=True)
    assert embed("f16") == pytest.approx([0.6, 0.8])


@pytest.mark.parametrize("settings", [{}, {"truncate": False}])
def test_other_models_refuse_a_longer_vector(register, settings):
    register([3.0, 4.0, 12.0], **settings)
    with pytest.raises(ModelUnavailable, match="returned 3 numbers for 2 dimensions; set truncate"):
        embed()


@pytest.mark.parametrize(
    "vector", [[1.0], [0.0, 0.0, 1.0], [1.0, None, 2.0], [1.0, 1e39, 2.0], [1.0, 2.0, "x"]]
)
def test_a_vector_that_cannot_be_cut_is_refused(register, vector):
    register(vector, truncate=True)
    with pytest.raises(ModelUnavailable, match="Invalid vector from model"):
        embed()


@pytest.mark.parametrize("zero", [0, 0.0, -0.0])
def test_a_vector_of_zeros_is_refused(register, zero):
    register([zero, zero])
    with pytest.raises(ModelUnavailable, match="Invalid vector from model"):
        embed()


def test_the_setting_has_to_be_true_or_false(register):
    register([3.0, 4.0], truncate="yes")
    with pytest.raises(ValueError, match="truncate"):
        embed()


def test_a_cut_vector_is_not_remembered_for_a_model_that_refuses_it(register):
    register([3.0, 4.0, 12.0], truncate=True)
    embed()
    register([3.0, 4.0, 12.0])
    with pytest.raises(ModelUnavailable):
        embed()


def test_a_provider_that_ignores_dimensions_serves_writes_and_queries(client, monkeypatch):
    name = "qwen/qwen3-embedding-8b"
    monkeypatch.setenv("REEF_EMBED_MODELS", json.dumps({name: {"truncate": True}}))
    schema = {
        "text": {"type": "string", "embed": {"model": name, "dims": STORED, "attribute": "vector"}}
    }
    rows = [{"id": 1, "text": "four"}, {"id": 2, "text": "ü"}]
    body = {"schema": schema, "distance_metric": "cosine_distance", "upsert_rows": rows}
    search = {
        "rank_by": ["vector", "ANN", ["Embed", "ö", {"model": name}]],
        "limit": 2,
        "include_attributes": ["vector"],
    }
    with model_endpoint.running(length=FULL) as (address, received):
        monkeypatch.setenv("REEF_EMBED_URL", address)
        assert client.post(NS, json=body).is_success
        answer = client.post(NS + "/query", json=search)
    found = answer.json()["rows"]
    assert [row["id"] for row in found] == [2, 1]
    assert found[0]["$dist"] == pytest.approx(0, abs=1e-6)
    assert {request["dimensions"] for request in received} == {STORED}
    for row in found:
        assert len(row["vector"]) == STORED
        assert math.hypot(*row["vector"]) == pytest.approx(1, abs=1e-3)


@pytest.mark.parametrize("length", [2, 9])
def test_a_vector_of_the_wrong_length_is_not_called_a_network_error(client, monkeypatch, length):
    """Check that the answer names the lengths and asks clients not to repeat the request."""
    monkeypatch.setenv("REEF_EMBED_MODELS", json.dumps({"m": {"dims": [4], "default_dims": 4}}))
    source = {"type": "string", "embed": {"model": "m", "attribute": "vector"}}
    body = {"distance_metric": "cosine_distance", "schema": {"text": source}}
    with model_endpoint.running(length=length) as (url, _):
        monkeypatch.setenv("REEF_EMBED_URL", url)
        answer = client.post(NS, json=body | {"upsert_rows": [{"id": 1, "text": "a"}]})
    assert answer.status_code == 502 and answer.headers["x-should-retry"] == "false"
    assert "4 dimensions" in answer.json()["error"]
    assert "network error" not in answer.json()["error"]
