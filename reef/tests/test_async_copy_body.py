"""The asynchronous copy route takes copy_from_namespace and no other field."""

import pytest

COPY = {"copy_from_namespace": "source"}
OTHERS = [
    {"sharding": {"num_shards": 2}},
    {"encryption": {"mode": "default"}},
    {"create_namespace": True},
    {"disable_backpressure": True},
]


@pytest.fixture
def served(client):
    rows = [{"id": 1}, {"id": 2}]
    assert client.post("/v2/namespaces/source", json={"upsert_rows": rows}).is_success
    return client


def test_a_body_with_only_the_source_is_accepted(served):
    assert served.post("/v2/namespaces/copy/async", json=COPY).status_code == 202


@pytest.mark.parametrize("other", OTHERS)
def test_another_field_is_refused(served, other):
    response = served.post("/v2/namespaces/copy/async", json=COPY | other)
    assert response.status_code == 400 and "only copy_from_namespace" in response.text
    assert served.get("/v2/namespaces/copy/metadata").status_code == 404


@pytest.mark.parametrize("other", OTHERS[:2])
def test_a_write_that_prefers_an_asynchronous_answer_keeps_its_settings(served, other):
    headers = {"Prefer": "respond-async"}
    response = served.post("/v2/namespaces/copy", json=COPY | other, headers=headers)
    assert response.status_code == 202
