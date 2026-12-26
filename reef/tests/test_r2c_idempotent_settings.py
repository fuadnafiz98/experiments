"""Settings that a namespace already has can be sent again without changing anything.

Beside the settings themselves, the schema that the metadata shows is sent back. The random
combinations leave that out for an embedded attribute, which the last test covers.
REEF_SETTINGS_RANDOM is the number of random combinations of settings beside the listed ones.
"""

import base64
import json
import os
import random

import pytest
from conftest import API_KEY, settle
from fastapi.testclient import TestClient

from reef import builder
from reef.api import create_app

RANDOM = int(os.getenv("REEF_SETTINGS_RANDOM", "60"))
TIMESTAMPS = ("updated_at", "last_write_at")
METRICS = ("cosine_distance", "euclidean_squared")

ATTRIBUTES = {
    "short": "string",
    "plain": {"type": "string"},
    "unfiltered": {"type": "string", "filterable": False},
    "text": {"type": "string", "full_text_search": True},
    "tuned": {
        "type": "string",
        "filterable": True,
        "full_text_search": {"language": "german", "stemming": True, "k1": 0.9, "b": 0.5},
    },
    "tokens": {"type": "[]string", "full_text_search": {"tokenizer": "pre_tokenized_array"}},
    "patterns": {"type": "string", "glob": True, "regex": True, "fuzzy": True},
    "source": {"type": "string", "embed": {"model": "local/hash-v1", "dims": 8}},
    "whole": "int",
    "natural": {"type": "uint", "filterable": False},
    "fraction": "float",
    "moment": "datetime",
    "owner": "uuid",
    "owners": "[]uuid",
    "data": "bytes",
    "second": {"type": "[2]f16", "ann": True},
    "small": {"type": "[2]i8", "ann": {"distance_metric": "euclidean_squared"}},
    "many": {"type": "[][2]f32", "ann": {"late_interaction": True}},
    "sparse": {"type": "{}f16", "sparse_knn": {"distance_metric": "dot_product"}},
}
UUID = "769c134d-07b8-4225-954a-b6cc5ffc320c"
VALUES = {
    "short": "a",
    "plain": "b",
    "unfiltered": "c",
    "text": "a red fox",
    "tuned": "die Katzen",
    "tokens": ["one", "two"],
    "patterns": "report.pdf",
    "source": "some words",
    "whole": -1,
    "natural": 1,
    "fraction": 0.5,
    "moment": "2024-01-01T00:00:00Z",
    "owner": UUID,
    "owners": [UUID],
    "data": "AAAA",
    "second": [1, 0],
    "small": [1, 0],
    "many": [[1, 0], [0, 1]],
    "sparse": {"x": 0.5},
}


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    """One server for all combinations, with a key for encryption."""
    folder = tmp_path_factory.mktemp("settings")
    keys = folder / "keys.json"
    keys.write_text(json.dumps({"key-1": base64.b64encode(bytes(range(32))).decode()}))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("REEF_KEYS_FILE", str(keys))
        app = create_app(folder / "settings.db", API_KEY)
        with TestClient(app, headers={"Authorization": f"Bearer {API_KEY}"}) as test_client:
            yield test_client


@pytest.fixture
def builds(client, monkeypatch):
    """The names of the namespaces for which a background index build is asked."""
    asked = []
    worker = client.app.state.startup.worker
    submit = worker.submit

    def noted(kind, name="", delay=0.0):
        if kind == builder.BUILD:
            asked.append(name)
        submit(kind, name, delay)

    monkeypatch.setattr(worker, "submit", noted)
    return asked


def state(client, name):
    """The schema, the metadata without the times of writes, and the identity of every index."""
    metadata = client.get(f"/v2/namespaces/{name}/metadata").json()
    with client.app.state.startup.store.transaction() as db:
        indexes = db.execute("SELECT * FROM index_meta WHERE name=?", (name,)).fetchone()
        fields = db.execute("SELECT * FROM field_sets WHERE name=? ORDER BY kind,stored", (name,))
        return {
            "schema": client.get(f"/v1/namespaces/{name}/schema").json(),
            "metadata": {key: value for key, value in metadata.items() if key not in TIMESTAMPS},
            "index": indexes
            and tuple(indexes[column] for column in ("version", "signature", "identity")),
            "fields": [tuple(row) for row in fields],
        }


def accepted(client, path, body):
    answer = client.post(path, json=body)
    assert answer.status_code == 200, (body, answer.text)


def check(client, builds, name, settings):
    """Create a namespace with the settings, then send them again in every way."""
    path, row = f"/v2/namespaces/{name}", {"id": 1, "vector": [1, 0]}
    row |= {attribute: VALUES[attribute] for attribute in settings["schema"]}
    accepted(client, path, {**settings, "upsert_rows": [row]})
    assert settle(client) is None
    before = state(client, name)
    assert before["metadata"]["index"] == {"status": "up-to-date"}
    builds.clear()
    again = [
        (path, settings),
        *((path, {"schema": settings["schema"], field: settings[field]}) for field in settings),
        (f"/v1/namespaces/{name}/schema", settings["schema"]),
        (path, {**settings, "upsert_rows": [{**row, "id": 2}]}),
        (path, {**settings, "deletes": [2]}),
        (path, {"schema": before["metadata"]["schema"]}),
        (path, {"schema": before["schema"]}),
    ]
    for target, body in again:
        accepted(client, target, body)
        assert settle(client) is None
        after = state(client, name)
        if "upsert_rows" in body:
            after["metadata"] |= {
                size: before["metadata"][size] for size in ("approx_row_count", "approx_logical_bytes")
            }
        assert after == before, body
        assert builds == [], body


@pytest.mark.parametrize("attribute", ATTRIBUTES)
def test_the_same_attribute_settings_change_nothing(client, builds, attribute):
    settings = {"distance_metric": "cosine_distance", "schema": {attribute: ATTRIBUTES[attribute]}}
    check(client, builds, f"one-{attribute}", settings)


@pytest.mark.parametrize(
    "setting",
    [
        {"sharding": {"num_shards": 4}},
        {"encryption": {"mode": "default"}},
        {"encryption": {"mode": "customer-managed", "key_name": "key-1"}},
    ],
    ids=["sharding", "default", "customer-managed"],
)
def test_the_same_layout_changes_nothing(client, builds, setting):
    name = "layout-" + "-".join(str(value) for value in next(iter(setting.values())).values())
    settings = {"distance_metric": "cosine_distance", "schema": {"text": ATTRIBUTES["text"]}, **setting}
    check(client, builds, name, settings)


@pytest.mark.parametrize("seed", range(RANDOM))
def test_random_settings_sent_again_change_nothing(client, builds, seed):
    rng = random.Random(seed)
    chosen = rng.sample([*ATTRIBUTES], rng.randint(1, 6))
    settings = {
        "distance_metric": rng.choice(METRICS),
        "schema": {attribute: ATTRIBUTES[attribute] for attribute in chosen},
    }
    if rng.random() < 0.5:
        settings["sharding"] = {"num_shards": rng.randint(1, 4)}
    if rng.random() < 0.5:
        settings["encryption"] = {"mode": "customer-managed", "key_name": "key-1"}
    check(client, builds, f"random-{seed}", settings)


def test_the_shown_schema_of_an_embedded_attribute_can_be_sent_back(client):
    path = "/v2/namespaces/embedded"
    schema = {"source": ATTRIBUTES["source"]}
    row = {"id": 1, "source": VALUES["source"]}
    accepted(client, path, {"distance_metric": METRICS[0], "schema": schema, "upsert_rows": [row]})
    before = state(client, "embedded")
    accepted(client, path, {"schema": before["metadata"]["schema"]})
    accepted(client, path, {"schema": before["schema"]})
    assert state(client, "embedded") == before
    column = before["metadata"]["schema"]["$embed_source"]
    for other in ({"type": "[9]f32"}, {"ann": {"distance_metric": METRICS[1]}}, {"filterable": True}):
        answer = client.post(path, json={"schema": {"$embed_source": column | other}})
        assert answer.status_code == 400, other
    assert state(client, "embedded") == before
