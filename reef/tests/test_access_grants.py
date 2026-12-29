"""Keys whose grant names namespaces exactly, or has several prefixes, and the warning about prefixes."""

import json
import logging
import time

import pytest
from conftest import API_KEY
from fastapi.testclient import TestClient

from reef import access
from reef.api import create_app

NAMES = ("tenant-1", "tenant-10", "tenant-2", "public", "public-docs", "other")
QUERY = {"rank_by": ["id", "asc"], "limit": 5}
EVERY = ["list", "read", "write"]


@pytest.fixture
def server(tmp_path, monkeypatch):
    """Start a server with an access file and return a function that sends requests with a given key."""
    clients = []

    def start(*entries):
        path = tmp_path / "access.json"
        path.write_text(json.dumps(entries))
        monkeypatch.setenv("REEF_ACCESS_FILE", str(path))
        client = TestClient(create_app(tmp_path / "test.db", API_KEY))
        client.__enter__()
        clients.append(client)
        for name in NAMES:
            assert send(
                API_KEY, "POST", f"/v2/namespaces/{name}", {"upsert_rows": [{"id": 1}]}
            ).is_success
        return send

    def send(key, method, path, body=None, **options):
        headers = {"Authorization": f"Bearer {key}"}
        return clients[-1].request(method, path, json=body, headers=headers, **options)

    yield start
    for client in clients:
        client.__exit__(None, None, None)


def readable(send, key):
    return {n for n in NAMES if send(key, "POST", f"/v2/namespaces/{n}/query", QUERY).status_code == 200}


def listed(send, key, prefix="", page_size=1000):
    names, cursor = [], None
    while cursor is not None or not names:
        params = {"prefix": prefix, "page_size": page_size} | ({"cursor": cursor} if cursor else {})
        answer = send(key, "GET", "/v1/namespaces", params=params).json()
        assert len(answer["namespaces"]) <= page_size
        names += [entry["id"] for entry in answer["namespaces"]]
        cursor = answer.get("next_cursor")
        if cursor is None:
            break
    return names


def test_a_name_opens_that_namespace_and_no_longer_one(server):
    send = server({"key": "one", "names": ["tenant-1"], "permissions": EVERY})
    assert readable(send, "one") == {"tenant-1"}
    for method, tail in (("DELETE", ""), ("GET", "/metadata")):
        assert send("one", method, f"/v2/namespaces/tenant-10{tail}").status_code == 403
    copied = {"copy_from_namespace": "tenant-10"}
    assert send("one", "POST", "/v2/namespaces/tenant-1", copied).status_code == 403


def test_a_prefix_keeps_its_meaning(server):
    send = server({"key": "wide", "prefix": "tenant-1", "permissions": EVERY})
    assert readable(send, "wide") == {"tenant-1", "tenant-10"}


def test_names_and_prefixes_together(server):
    send = server(
        {"key": "both", "prefixes": ["public-", "tenant-2"], "names": ["tenant-1"], "permissions": EVERY}
    )
    assert readable(send, "both") == {"public-docs", "tenant-1", "tenant-2"}
    assert send("both", "GET", "/metrics").status_code == 403


def test_a_listing_shows_the_namespaces_of_the_grant(server):
    send = server(
        {
            "key": "both",
            "prefixes": ["tenant-1", "tenant-10", "public-"],
            "names": ["tenant-10", "tenant-2", "missing"],
            "permissions": EVERY,
        }
    )
    covered = ["public-docs", "tenant-1", "tenant-10", "tenant-2"]
    for page_size in (1, 2, 3, 1000):
        assert listed(send, "both", page_size=page_size) == covered
    assert listed(send, "both", "tenant") == covered[1:]
    assert listed(send, "both", "tenant-10") == ["tenant-10"]
    assert listed(send, "both", "tenant-2x") == listed(send, "both", "other") == []


@pytest.mark.parametrize(
    "prefix", ["", "t", "tenant-1", "tenant-10", "zz", "ü", "\U0010ffff", "tenant-\U0010ffff"]
)
def test_a_listing_by_prefix_equals_the_filtered_list(server, prefix):
    send = server()
    assert listed(send, API_KEY, prefix, 2) == sorted(n for n in NAMES if n.startswith(prefix))


def test_the_prefix_of_all_namespaces_works_in_a_list(server):
    send = server({"key": "all", "prefixes": [""], "permissions": ["read"]})
    assert readable(send, "all") == set(NAMES)
    assert send("all", "GET", "/metrics").status_code == 200


@pytest.mark.parametrize(
    "scope",
    [
        {},
        {"names": []},
        {"prefixes": []},
        {"names": [""]},
        {"names": "tenant-1"},
        {"prefixes": "tenant-1"},
        {"names": ["a/b"]},
        {"prefixes": [1]},
        {"prefix": None},
        {"prefix": "a", "namespaces": ["b"]},
    ],
)
def test_a_grant_without_a_valid_scope_stops_the_start(server, scope):
    with pytest.raises((RuntimeError, ValueError)):
        server({"key": "bad", "permissions": ["read"]} | scope)


def test_a_prefix_that_begins_another_grants_scope_is_reported(server, caplog):
    with caplog.at_level(logging.WARNING, "reef"):
        server(
            {"key": "first", "prefix": "tenant-1", "permissions": ["read"]},
            {"key": "second", "prefix": "tenant-10", "permissions": ["read"]},
            {"key": "third", "names": ["other-one"], "permissions": ["read"]},
            {"key": "fourth", "prefixes": ["other", "public", "public-docs"], "permissions": ["read"]},
            {"key": "fifth", "prefix": "", "permissions": ["read"]},
        )
    messages = [
        record.getMessage() for record in caplog.records if "REEF_ACCESS_FILE" in record.getMessage()
    ]
    assert len(messages) == 2
    assert "'tenant-1'" in messages[0] and "'tenant-10'" in messages[0]
    assert "'other'" in messages[1] and "'other-one'" in messages[1]
    assert not any(key in "".join(messages) for key in ("first", "second", "third", "fourth"))


def load_grants(tmp_path, monkeypatch, grants):
    path = tmp_path / "access.json"
    path.write_text(json.dumps(grants))
    monkeypatch.setenv("REEF_ACCESS_FILE", str(path))
    return access.load(API_KEY)


def test_a_prefix_that_equals_a_name_of_another_grant_is_warned_about(tmp_path, monkeypatch, caplog):
    """Check that two grants with the same prefix share it without a warning, and a name does not."""
    shared = [{"key": key, "prefix": "tenant-1", "permissions": ["read"]} for key in "ab"]
    with caplog.at_level(logging.WARNING, logger="reef.access"):
        load_grants(tmp_path, monkeypatch, shared)
        assert not caplog.text
        named = {"key": "c", "names": ["tenant-1"], "permissions": ["read"]}
        load_grants(tmp_path, monkeypatch, [shared[0], named])
    assert "'tenant-1' of one grant also covers 'tenant-1' of another" in caplog.text


def test_loading_grants_takes_time_in_proportion_to_their_number(tmp_path, monkeypatch):
    def seconds(count):
        grants = [
            {"key": f"key-{i}", "prefix": f"tenant-{i:06}-", "permissions": ["read"]}
            for i in range(count)
        ]
        started = time.process_time()
        load_grants(tmp_path, monkeypatch, grants)
        return time.process_time() - started

    seconds(1000)
    assert seconds(24_000) < 24 * max(seconds(3000), 0.02)
