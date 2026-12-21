import json

from fastapi.testclient import TestClient

from reef import operations
from reef.api import create_app
from reef.store import Store


def _auth(key):
    return {"Authorization": f"Bearer {key}"}


def test_local_source_key_authorizes_sync_and_async_copy_without_persistence(tmp_path, monkeypatch):
    grants = tmp_path / "grants.json"
    source_key = "private-source-token-for-copy"
    grants.write_text(
        json.dumps(
            [
                {"key": source_key, "prefix": "src", "permissions": ["read"]},
                {"key": "destination", "prefix": "dst", "permissions": ["read", "write"]},
                {"key": "wrong-prefix", "prefix": "elsewhere", "permissions": ["read"]},
                {"key": "no-source-read", "prefix": "src", "permissions": ["write"]},
            ]
        )
    )
    monkeypatch.setenv("REEF_ACCESS_FILE", str(grants))
    monkeypatch.setenv("REEF_REGION", "local-test")
    db_path = tmp_path / "copy.db"
    monkeypatch.setattr(operations, "run", lambda *_: None)
    with TestClient(create_app(db_path, "admin"), headers=_auth("admin")) as client:
        assert client.post(
            "/v2/namespaces/src-data", json={"upsert_rows": [{"id": 1, "tag": "reef"}]}
        ).is_success
        copy = {
            "source_namespace": "src-data",
            "source_api_key": source_key,
            "source_region": "local-test",
        }
        auth = _auth("destination")
        base = "/v2/namespaces/"
        assert client.post(
            base + "dst-copy", json={"copy_from_namespace": copy}, headers=auth
        ).is_success
        assert client.get(base + "dst-copy/metadata", headers=auth).json()["approx_row_count"] == 1
        for suffix, extra in (("/async", {}), ("", {"Prefer": "respond-async"})):
            name = "dst-explicit" if suffix else "dst-prefer"
            response = client.post(
                base + name + suffix, json={"copy_from_namespace": copy}, headers=auth | extra
            )
            assert response.status_code == 202
            token = response.json()["token"]
            store = Store(db_path)
            with store.transaction() as db:
                pending = db.execute("SELECT body FROM pending WHERE token=?", (token,)).fetchone()[0]
                assert json.loads(pending) == {"copy_from_namespace": "src-data"}
                assert source_key.encode() not in pending
            operations.complete(store, token)
            result = client.get(response.headers["location"], headers=auth).json()
            assert result["status"] == "finished" and "success" in result["result"]
        denied = [
            (auth, "dst-missing", {"source_namespace": "src-data"}, 403),
            (_auth("admin"), "dst-invalid", copy | {"source_api_key": "unknown"}, 403),
            (_auth("admin"), "dst-wrong", copy | {"source_api_key": "wrong-prefix"}, 403),
            (_auth("admin"), "dst-no-read", copy | {"source_api_key": "no-source-read"}, 403),
            (_auth("admin"), "dst-malformed", copy | {"source_api_key": {"value": source_key}}, 400),
            (_auth("admin"), "dst-region", copy | {"source_region": "unavailable"}, 400),
            (_auth("admin"), "dst-bad-region", copy | {"source_region": None}, 400),
            (auth, "outside-destination-scope", copy, 403),
        ]
        for headers, name, request, status in denied:
            response = client.post(base + name, json={"copy_from_namespace": request}, headers=headers)
            assert response.status_code == status and source_key not in response.text
        combined = {"copy_from_namespace": copy, "branch_from_namespace": "src-data"}
        assert client.post(base + "dst-combined", json=combined, headers=auth).status_code == 403
        branch = {
            "branch_from_namespace": {"source_namespace": "src-data", "source_api_key": source_key}
        }
        assert client.post(base + "dst-branch", json=branch, headers=auth).status_code == 403


def test_copy_source_region_requires_explicit_local_region(tmp_path, monkeypatch):
    monkeypatch.delenv("REEF_REGION", raising=False)
    with TestClient(create_app(tmp_path / "copy.db", "admin"), headers=_auth("admin")) as client:
        base = "/v2/namespaces/"
        assert client.post(base + "source", json={"upsert_rows": [{"id": 1}]}).is_success
        body = {"copy_from_namespace": {"source_namespace": "source", "source_region": "local-test"}}
        assert client.post(base + "destination", json=body).status_code == 400
        body["copy_from_namespace"].pop("source_region")
        assert client.post(base + "destination", json=body).is_success
