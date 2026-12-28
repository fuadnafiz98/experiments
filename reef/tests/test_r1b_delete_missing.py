"""Deleting a namespace that does not exist, as https://turbopuffer.com/docs/delete-namespace says."""

import pytest
import turbopuffer

from reef import operations
from reef.store import Store

ROWS = {"upsert_rows": [{"id": 1, "text": "kelp"}]}


@pytest.mark.parametrize("version", ["v1", "v2"])
def test_deleting_a_missing_namespace_is_answered_with_404(client, version):
    answer = client.delete(f"/{version}/namespaces/absent")
    assert answer.status_code == 404
    assert answer.json() == {"status": "error", "error": "namespace 'absent' was not found"}


@pytest.mark.parametrize(("version", "status"), [("v1", "ok"), ("v2", "OK")])
def test_a_second_delete_is_answered_with_404(client, version, status):
    url = f"/{version}/namespaces/ns"
    assert client.post("/v2/namespaces/ns", json=ROWS).is_success
    first = client.delete(url)
    assert (first.status_code, first.json()) == (200, {"status": status})
    assert client.delete(url).status_code == 404
    assert client.post("/v2/namespaces/ns", json=ROWS).is_success
    assert client.delete(url).status_code == 200


def test_an_invalid_name_is_still_a_bad_request(client):
    assert client.delete("/v2/namespaces/a%20b").status_code == 400


def test_a_refused_delete_leaves_a_copy_into_that_name_pending(client, tmp_path):
    store = Store(tmp_path / "test.db")
    assert client.post("/v2/namespaces/source", json=ROWS).is_success
    token = operations.enqueue(store, "target", {"copy_from_namespace": "source"})
    assert client.delete("/v2/namespaces/target").status_code == 404
    operations.run(store, token)
    assert client.get("/v2/namespaces/target/metadata").is_success


def test_the_official_client_raises_not_found(client):
    api = turbopuffer.Turbopuffer(
        api_key="k", base_url="http://testserver", http_client=client, max_retries=0
    )
    namespace = api.namespace("ns")
    namespace.write(**ROWS)
    assert namespace.delete_all().status == "OK"
    with pytest.raises(turbopuffer.NotFoundError):
        namespace.delete_all()
