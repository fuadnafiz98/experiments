"""Models with their own address, token and upstream name, in embedding and in reranking."""

import json

import pytest
from conftest import API_KEY
from fastapi.testclient import TestClient
from test_provider import StandIn, running

from reef import models, provider
from reef.api import create_app

NS = "/v2/namespaces/docs"
SECRET = "model-token-1234"


@pytest.fixture
def servers(monkeypatch):
    """Two model servers; only the first is the common one, with a token of its own."""
    monkeypatch.setattr(models, "MEMORY", provider.VectorMemory())
    with running(StandIn()) as common, running(StandIn()) as own:
        for task in ("EMBED", "RERANK"):
            monkeypatch.setenv(f"REEF_{task}_URL", common.url)
            monkeypatch.setenv(f"REEF_{task}_TOKEN", "common-token")
        yield common, own


@pytest.fixture
def register(monkeypatch):
    def registered(task, **entries):
        monkeypatch.setenv(f"REEF_{task}_MODELS", json.dumps(entries))

    return registered


def authorizations(server):
    return [headers.get("Authorization") for _, headers in server.lines]


def embed(model, text="text"):
    return models.embed([text], model, 4, {})[0]


def test_two_models_of_two_servers_work_in_one_namespace(servers, register, tmp_path):
    common, own = servers
    register(
        "EMBED", first={"default_dims": 4}, second={"default_dims": 4, "url": own.url, "alias": "up"}
    )
    register("RERANK", judge={"alias": "up"}, other={"url": own.url, "token": SECRET})
    schema = {"a": {"type": "string", "embed": "first"}, "b": {"type": "string", "embed": "second"}}
    rows = [{"id": 1, "a": "one", "b": "three"}, {"id": 2, "a": "seven", "b": "nine"}]
    headers = {"Authorization": f"Bearer {API_KEY}"}
    with TestClient(create_app(tmp_path / "a.db", API_KEY), headers=headers) as client:
        body = {"schema": schema, "distance_metric": "euclidean_squared", "upsert_rows": rows}
        assert client.post(NS, json=body).is_success
        asked = [{"rank_by": [name, "ANN", ["Embed", "nine"]], "limit": 1} for name in "ab"]
        found = client.post(NS + "/query", json={"queries": asked}).json()["results"]
        assert found[1]["rows"][0] == {"id": 2, "$dist": pytest.approx(0, abs=1e-6)}
        for model in ("judge", "other"):
            rerank = {"model": model, "query": "q", "attribute": "a"}
            body = {"rank_by": ["id", "asc"], "limit": 2, "rerank_by": rerank}
            assert [row["id"] for row in client.post(NS + "/query", json=body).json()["rows"]] == [2, 1]
    assert [data["model"] for data in common.requests] == ["first", "first", "up"]
    assert [data["model"] for data in own.requests] == ["up", "other"]
    assert set(authorizations(common)) == {"Bearer common-token"}
    assert authorizations(own) == [None, f"Bearer {SECRET}"]


def test_a_model_needs_no_common_address(servers, register, monkeypatch):
    _, own = servers
    for task in ("EMBED", "RERANK"):
        monkeypatch.delenv(f"REEF_{task}_URL")
        register(task, near={"default_dims": 4, "url": own.url}, far={"default_dims": 4})
    assert embed("near") == [4, 453, pytest.approx(0.1), 116]
    assert models._scores("near", "q", ["abc"])[0] == [3]
    with pytest.raises(ValueError, match="Unknown embedding model"):
        embed("far")
    with pytest.raises(ValueError, match="Unknown reranking model"):
        models._scores("far", "q", ["abc"])


def test_the_variables_of_the_single_reranker_still_work(servers, register, monkeypatch):
    common, _ = servers
    monkeypatch.setenv("REEF_RERANK_MODEL", "single")
    register("RERANK", other={})
    assert models._scores("single", "q", ["abc"])[0] == [3]
    assert common.requests == [{"model": "single", "query": "q", "documents": ["abc"]}]
    assert authorizations(common) == ["Bearer common-token"]


def test_a_token_can_come_from_a_variable(servers, register, monkeypatch):
    _, own = servers
    register("EMBED", m={"default_dims": 4, "url": own.url, "token_env": "MY_MODEL_TOKEN"})
    monkeypatch.setenv("MY_MODEL_TOKEN", SECRET)
    embed("m")
    assert authorizations(own) == [f"Bearer {SECRET}"]
    monkeypatch.setenv("MY_MODEL_TOKEN", "another-token")
    embed("m")
    assert authorizations(own)[1:] == ["Bearer another-token"]


@pytest.mark.parametrize(
    "entry", [{"token_env": SECRET}, {"token": SECRET, "token_env": SECRET}, {"token": [SECRET]}]
)
def test_an_error_about_a_token_does_not_show_it(servers, register, entry):
    register("EMBED", m={"default_dims": 4} | entry)
    with pytest.raises(ValueError, match="token") as refused:
        embed("m")
    assert SECRET not in str(refused.value)


def test_a_refusal_does_not_show_the_token_of_the_model(servers, register, monkeypatch, caplog):
    _, own = servers
    register("EMBED", m={"default_dims": 4, "url": own.url, "token": SECRET})
    monkeypatch.setenv("REEF_MODEL_ERROR_DETAIL", "1")
    own.script = [(401, {}, f"no account for {SECRET}".encode())]
    with pytest.raises(provider.ModelUnavailable, match=r"no account for \[token\]"):
        embed("m")
    assert SECRET not in caplog.text


def test_equal_names_at_two_addresses_do_not_share_vectors(servers, register):
    common, own = servers
    register(
        "EMBED",
        a={"default_dims": 4, "alias": "up"},
        b={"default_dims": 4, "alias": "up", "url": own.url},
    )
    for model in "abab":
        embed(model)
    assert len(common.requests) == len(own.requests) == 1


@pytest.mark.parametrize(
    ("entry", "allowed"),
    [
        ({"dims": [4]}, {"f16", "f32"}),
        ({"dims": [4], "default_dtype": "f32"}, {"f16", "f32"}),
        ({"dims": [4], "dtypes": ["f16"]}, {"f16"}),
    ],
)
def test_a_registered_model_has_both_documented_types(servers, register, entry, allowed):
    register("EMBED", m=entry)
    for dtype in ("f16", "f32"):
        if dtype in allowed:
            models.validate_model_shape("m", 4, dtype)
        else:
            with pytest.raises(ValueError, match="does not support"):
                models.validate_model_shape("m", 4, dtype)
