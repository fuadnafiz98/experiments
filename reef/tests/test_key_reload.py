"""API keys and encryption keys change without a restart, and a request finds its key by one lookup."""

import asyncio
import base64
import hmac
import json
import os
import signal
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from reef import access, api, config, readers

ADMIN = "admin-key"
QUERY = {"rank_by": ["id", "asc"], "top_k": 1}
WAIT = 10


def bearer(key):
    return {"Authorization": f"Bearer {key}"}


def grant(key, *permissions, prefix="ns"):
    return {"key": key, "prefix": prefix, "permissions": list(permissions or ("read",))}


def replace(path, value):
    """Put a file in the place of another in one step, as an operator should."""
    text = value if isinstance(value, str) else json.dumps(value)
    (new := path.with_suffix(".new")).write_text(text)
    os.replace(new, path)


def until(condition):
    end = time.monotonic() + WAIT
    while not condition():
        assert time.monotonic() < end, "the expected state did not come about"
        time.sleep(0.01)


@pytest.fixture
def files(tmp_path, monkeypatch):
    """The files of the API keys and the encryption keys, which the server checks all the time."""
    made = SimpleNamespace(access=tmp_path / "access.json", keys=tmp_path / "keys.json")
    replace(made.access, [grant("first")])
    replace(made.keys, {"one": base64.b64encode(b"1" * 32).decode()})
    monkeypatch.setenv("REEF_ACCESS_FILE", str(made.access))
    monkeypatch.setenv("REEF_KEYS_FILE", str(made.keys))
    monkeypatch.setattr(config, "RELOAD_SECONDS", 0.01)
    return made


@pytest.fixture
def client(files, tmp_path):
    with TestClient(api.create_app(tmp_path / "x.db", ADMIN)) as test_client:
        body = {"upsert_rows": [{"id": 1, "tag": "x"}]}
        assert test_client.post("/v2/namespaces/ns", json=body, headers=bearer(ADMIN)).is_success
        yield test_client


def status(client, key, name="ns"):
    return client.post(f"/v2/namespaces/{name}/query", json=QUERY, headers=bearer(key)).status_code


def test_a_new_key_works_and_a_removed_key_stops_without_a_restart(client, files):
    assert (status(client, "first"), status(client, "second")) == (200, 401)
    replace(files.access, [grant("second")])
    until(lambda: status(client, "second") == 200)
    assert status(client, "first") == 401
    assert status(client, ADMIN) == 200


def test_a_malformed_file_keeps_the_keys_and_logs_the_reason_once(client, files, caplog):
    for broken in ('[{"key": "secret-value"', [grant("secret-value", "fly")], [grant(ADMIN)]):
        caplog.clear()
        replace(files.access, broken)
        until(lambda: "REEF_ACCESS_FILE" in caplog.text)
        time.sleep(0.1)
        assert len([one for one in caplog.records if one.name == "reef.config"]) == 1
        assert "secret-value" not in caplog.text and ADMIN not in caplog.text
        assert (status(client, "first"), status(client, "secret-value")) == (200, 401)
    files.access.unlink()
    until(lambda: "No such file" in caplog.text)
    assert status(client, "first") == 200
    replace(files.access, [grant("second")])
    until(lambda: status(client, "second") == 200)


def test_requests_under_way_see_one_whole_set_of_keys(client, files):
    """A key that every version of the file has works all the time, with the rights of one version."""
    versions = [
        [grant("steady"), grant("a", prefix="ns")],
        [grant("b", prefix="ns"), grant("steady", "read", "write")],
    ]
    replace(files.access, versions[0])
    until(lambda: status(client, "steady") == 200)
    stop, seen = threading.Event(), []

    def ask():
        while not stop.is_set():
            seen.append((status(client, "steady"), status(client, "never")))

    threads = [threading.Thread(target=ask) for _ in range(3)]
    for thread in threads:
        thread.start()
    for number in range(20):
        replace(files.access, versions[number % 2])
        time.sleep(0.02)
    stop.set()
    for thread in threads:
        thread.join()
    assert len(seen) > 20 and set(seen) == {(200, 401)}


@pytest.mark.parametrize("pinned", (False, True))
def test_a_namespace_whose_key_is_gone_is_unavailable_at_once(client, files, pinned):
    body = {
        "upsert_rows": [{"id": 1, "tag": "plain"}],
        "encryption": {"mode": "customer-managed", "key_name": "one"},
    }
    admin = bearer(ADMIN)
    assert client.post("/v2/namespaces/sealed", json=body, headers=admin).is_success
    if pinned:
        pin = {"pinning": {"replicas": 1}}
        assert client.patch("/v1/namespaces/sealed/metadata", json=pin, headers=admin).is_success
    assert status(client, ADMIN, "sealed") == status(client, ADMIN, "sealed") == 200
    kept = json.loads(files.keys.read_text())
    replace(files.keys, {"two": base64.b64encode(b"2" * 32).decode()})
    until(lambda: status(client, ADMIN, "sealed") == 503)
    answer = client.post("/v2/namespaces/sealed/query", json=QUERY, headers=admin)
    assert answer.json()["error"] == "Namespace key unavailable"
    assert status(client, ADMIN) == 200
    replace(files.keys, kept)
    until(lambda: status(client, ADMIN, "sealed") == 200)
    replace(files.keys, {"one": base64.b64encode(b"3" * 32).decode()})
    until(lambda: status(client, ADMIN, "sealed") == 503)


def test_plain_data_that_is_read_while_the_key_disappears_is_not_kept(client, files, monkeypatch):
    admin = bearer(ADMIN)
    body = {
        "upsert_rows": [{"id": 1}],
        "encryption": {"mode": "customer-managed", "key_name": "one"},
    }
    assert client.post("/v2/namespaces/sealed", json=body, headers=admin).is_success
    pin = {"pinning": {"replicas": 1}}
    assert client.patch("/v1/namespaces/sealed/metadata", json=pin, headers=admin).is_success
    store, original, once = client.app.state.startup.store, readers.scan, []

    def scan(*args):
        found = original(*args)
        if not once:
            once.append(True)
            replace(files.keys, {})
            until(lambda: not store.keys)
            time.sleep(0.05)
        return found

    monkeypatch.setattr(readers, "scan", scan)
    assert status(client, ADMIN, "sealed") == 200
    assert status(client, ADMIN, "sealed") == 503


def test_a_new_encryption_key_keeps_what_was_read(client, files, monkeypatch):
    admin = bearer(ADMIN)
    body = {
        "upsert_rows": [{"id": 1}],
        "encryption": {"mode": "customer-managed", "key_name": "one"},
    }
    assert client.post("/v2/namespaces/sealed", json=body, headers=admin).is_success
    pin = {"pinning": {"replicas": 1}}
    assert client.patch("/v1/namespaces/sealed/metadata", json=pin, headers=admin).is_success
    assert status(client, ADMIN, "sealed") == 200
    kept = json.loads(files.keys.read_text())
    replace(files.keys, kept | {"two": base64.b64encode(b"2" * 32).decode()})
    until(lambda: len(client.app.state.startup.store.keys) == 2)
    answer = client.post("/v2/namespaces/sealed/query", json=QUERY, headers=admin).json()
    assert answer["performance"]["cache_temperature"] == "hot"


def test_a_hangup_signal_reads_the_files_at_once(files, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RELOAD_SECONDS", 3600)
    app = api.create_app(tmp_path / "x.db", ADMIN)

    def known(key):
        return app.state.grants.find(f"Bearer {key}".encode()) is not None

    async def serve():
        async with app.router.lifespan_context(app):
            replace(files.access, [grant("second")])
            await asyncio.sleep(0.05)
            assert not known("second")
            os.kill(os.getpid(), signal.SIGHUP)
            await asyncio.to_thread(until, lambda: known("second"))

    before = signal.getsignal(signal.SIGHUP)
    asyncio.run(serve())
    assert signal.getsignal(signal.SIGHUP) == before


def test_one_comparison_finds_a_key_among_many(files, monkeypatch):
    replace(files.access, [grant(f"key-{number}") for number in range(500)])
    grants, compared = access.load(ADMIN), []
    original = hmac.compare_digest

    def compare(*args):
        compared.append(args)
        return original(*args)

    monkeypatch.setattr(hmac, "compare_digest", compare)
    for key, found in ((ADMIN, True), ("key-499", True), ("key-500", False)):
        compared.clear()
        request = SimpleNamespace(headers={"authorization": f"Bearer {key}"})
        assert (access.authenticate(request, grants) is not None) == found
        assert len(compared) <= 1
