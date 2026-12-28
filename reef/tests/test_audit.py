"""The audit log names the key, the namespace and the outcome of a request, and nothing else of it."""

import hashlib
import json
import os
from contextlib import contextmanager

import pytest
from conftest import API_KEY
from fastapi.testclient import TestClient

from reef import audit
from reef.api import create_app
from reef.store import Store

LAWYER, CLERK = "secret-of-the-lawyer", "secret-of-the-clerk"
GRANTS = [
    {"key": LAWYER, "names": ["matter-1"], "permissions": ["read", "write"]},
    {"key": CLERK, "prefix": "matter-2", "permissions": ["read"]},
]
MATTER = "/v2/namespaces/matter-1"
WRITE = "/v2/namespaces/{name}"
ROWS = {"upsert_rows": [{"id": 1, "text": "privileged"}, {"id": 2, "text": "privileged"}]}
FIRST = {"rank_by": ["id", "asc"], "limit": 1}
FULL = "/dev/full"


def named(key):
    """Return what the log calls a key."""
    return hashlib.sha256(key.encode()).hexdigest()[:16]


@pytest.fixture
def path(tmp_path, monkeypatch):
    """Return the path of a database whose server has the grants of two people."""
    access = tmp_path / "access.json"
    access.write_text(json.dumps(GRANTS))
    monkeypatch.setenv("REEF_ACCESS_FILE", str(access))
    monkeypatch.setenv("REEF_AUDIT_LOG", "1")
    return tmp_path / "reef.db"


@contextmanager
def serve(path):
    """Yield a function that sends a request with a key and returns the response."""
    app = create_app(path, API_KEY)
    with TestClient(app, raise_server_exceptions=False) as client:

        def send(key, method, url, body=None, **headers):
            headers = {"Authorization": f"Bearer {key}", **headers}
            return client.request(method, url, json=body, headers=headers)

        yield send


def lines(path, suffix=""):
    """Return the lines of the audit log without their times."""
    found = [json.loads(line) for line in open(f"{path}.audit.log{suffix}")]
    assert all(line.pop("time").endswith("Z") for line in found)
    return found


def test_the_log_is_off_by_default(path, monkeypatch):
    monkeypatch.delenv("REEF_AUDIT_LOG")
    with serve(path) as send:
        assert send(LAWYER, "POST", MATTER, ROWS).status_code == 200
    assert not list(path.parent.glob("*.audit.log*"))


def test_a_line_says_which_key_did_what(path):
    with serve(path) as send:
        assert send(LAWYER, "POST", MATTER, ROWS).status_code == 200
        assert send(LAWYER, "POST", MATTER + "/query", FIRST).status_code == 200
        assert send(CLERK, "POST", MATTER + "/query", FIRST).status_code == 403
        assert send(LAWYER, "POST", MATTER, {"deletes": [1, 7]}).json()["rows_affected"] == 1
        assert send(LAWYER, "POST", MATTER, {"upsert_rows": 5}).status_code == 400
        assert send(CLERK, "GET", "/v1/namespaces/matter-2/metadata").status_code == 404
        assert send(API_KEY, "GET", "/v1/namespaces").status_code == 200
        assert send(API_KEY, "DELETE", MATTER).status_code == 200
    found = [tuple(line.values()) for line in lines(path)]
    lawyer, clerk, admin = named(LAWYER), named(CLERK), named(API_KEY)
    assert found == [
        (lawyer, "POST", WRITE, "matter-1", 200, 2),
        (lawyer, "POST", WRITE + "/query", "matter-1", 200, None),
        (clerk, "POST", WRITE + "/query", "matter-1", 403, None),
        (lawyer, "POST", WRITE, "matter-1", 200, 1),
        (lawyer, "POST", WRITE, "matter-1", 400, None),
        (clerk, "GET", "/v1/namespaces/{name}/metadata", "matter-2", 404, None),
        (admin, "GET", "/v1/namespaces", None, 200, None),
        (admin, "DELETE", WRITE, "matter-1", 200, None),
    ]
    assert list(lines(path)[0]) == ["key", "method", "route", "namespace", "status", "rows"]


def test_a_write_to_the_older_endpoint_says_how_many_documents_it_changed(path):
    old = {"upserts": [{"id": 1, "attributes": {"text": "a"}}, {"id": 2, "attributes": {"text": "b"}}]}
    with serve(path) as send:
        assert send(LAWYER, "POST", "/v1/namespaces/matter-1", old).status_code == 200
    assert [(line["route"], line["rows"]) for line in lines(path)] == [("/v1/namespaces/{name}", 2)]


def test_a_copy_names_the_namespace_it_reads(path):
    copy = {"copy_from_namespace": {"source_namespace": "matter-1", "source_api_key": LAWYER}}
    with serve(path) as send:
        send(LAWYER, "POST", MATTER, ROWS)
        assert send(API_KEY, "POST", "/v2/namespaces/copy", copy).json()["rows_affected"] == 2
        assert send(API_KEY, "POST", "/v2/namespaces/copy/async", copy).status_code == 202
        branch = {"branch_from_namespace": "matter-2"}
        assert send(LAWYER, "POST", MATTER, branch).status_code == 403
    found = [
        (line["namespace"], line.get("source"), line["status"], line["rows"]) for line in lines(path)
    ]
    assert found == [
        ("matter-1", None, 200, 2),
        ("copy", "matter-1", 200, 2),
        ("copy", "matter-1", 202, None),
        ("matter-1", "matter-2", 403, None),
    ]


def test_the_log_holds_no_key_no_content_and_no_text_of_the_client(path):
    with serve(path) as send:
        send(LAWYER, "POST", MATTER, ROWS)
        send(LAWYER, "POST", MATTER, {"patch_by_filter": {"filters": ["text", "Eq", "privileged"]}})
        send(API_KEY, "GET", "/v1/namespaces/invented%0Aname/metadata")
        send(API_KEY, "GET", "/v1/namespaces?prefix=invented")
        send(API_KEY, "GET", "/v1/namespaces/matter-1/invented")
    text = open(f"{path}.audit.log").read()
    assert len(text.splitlines()) == 4
    assert not any(word in text for word in (LAWYER, API_KEY + '"', "privileged", "invented", "Bearer"))
    assert lines(path)[2]["namespace"] is None
    assert (path.parent / "reef.db.audit.log").stat().st_mode & 0o777 == 0o600


def test_requests_without_a_valid_key_and_without_data_give_no_line(path):
    with serve(path) as send:
        assert send("unknown", "POST", MATTER + "/query", FIRST).status_code == 401
        assert send(API_KEY, "GET", "/metrics").status_code == 200
        assert send(API_KEY, "GET", "/healthz").status_code == 200
    assert not list(path.parent.glob("*.audit.log*"))


def test_the_key_is_the_one_that_was_checked(path):
    app = create_app(path, API_KEY)
    with TestClient(app) as client:
        headers = [("Authorization", f"Bearer {LAWYER}"), ("Authorization", f"Bearer {CLERK}")]
        assert client.post(MATTER, json=ROWS, headers=headers).status_code == 200
    assert lines(path)[0]["key"] == named(LAWYER)


def test_an_unexpected_error_gives_a_line(path, monkeypatch):
    def fail(*_):
        raise RuntimeError

    with serve(path) as send:
        monkeypatch.setattr(Store, "submit", fail)
        assert send(LAWYER, "POST", MATTER, ROWS).status_code == 500
    assert [line["status"] for line in lines(path)] == [500]


def test_a_full_file_is_renamed_and_the_oldest_is_deleted(path, monkeypatch):
    monkeypatch.setenv("REEF_AUDIT_LOG_BYTES", "400")
    monkeypatch.setenv("REEF_AUDIT_LOG_FILES", "2")
    with serve(path) as send:
        for number in range(12):
            send(LAWYER, "POST", MATTER, {"upsert_rows": [{"id": n} for n in range(number)]})
    files = sorted(file.name for file in path.parent.glob("*.audit.log*"))
    assert files == ["reef.db.audit.log", "reef.db.audit.log.1", "reef.db.audit.log.2"]
    assert all((path.parent / name).stat().st_size <= 400 for name in files)
    rows = [line["rows"] for suffix in (".2", ".1", "") for line in lines(path, suffix)]
    assert rows == list(range(12 - len(rows), 12)) and 3 <= len(rows) < 12


def test_a_moved_file_is_made_again(path):
    log = path.parent / "reef.db.audit.log"
    with serve(path) as send:
        send(LAWYER, "POST", MATTER, ROWS)
        log.rename(path.parent / "taken")
        send(LAWYER, "POST", MATTER, ROWS)
    assert len(lines(path)) == 1


def test_a_failed_line_fails_no_request_and_is_counted(path, caplog):
    log = path.parent / "reef.db.audit.log"
    log.symlink_to(FULL)
    with serve(path) as send:
        assert send(LAWYER, "POST", MATTER, ROWS).status_code == 200
        assert send(LAWYER, "POST", MATTER + "/query", FIRST).status_code == 200
        log.unlink()
        assert send(LAWYER, "POST", MATTER, ROWS).status_code == 200
    assert [line.get("lost", line.get("rows")) for line in lines(path)] == [2, 2]
    assert [record.levelname for record in caplog.records if record.name == audit.__name__] == [
        "ERROR",
        "WARNING",
    ]


def test_a_required_log_that_fails_stops_the_requests(path, monkeypatch):
    monkeypatch.setenv("REEF_AUDIT_LOG", "required")
    log = path.parent / "reef.db.audit.log"
    log.symlink_to(FULL)
    with serve(path) as send:
        refused = send(LAWYER, "POST", MATTER, ROWS)
        assert refused.status_code == 503 and refused.headers["x-should-retry"] == "false"
        assert "audit log" in refused.json()["error"]
        assert send(LAWYER, "DELETE", MATTER).status_code == 503
        assert send(API_KEY, "GET", "/healthz").status_code == 200
        log.unlink()
        found = send(LAWYER, "POST", MATTER + "/query", FIRST)
        assert len(found.json()["rows"]) == 1
    assert [line.get("lost", line.get("status")) for line in lines(path)] == [1, 200]


def test_a_line_after_one_that_was_cut_short_stands_alone(path):
    log = path.parent / "reef.db.audit.log"
    log.write_bytes(b'{"time":"2026')
    with serve(path) as send:
        send(LAWYER, "POST", MATTER, ROWS)
    cut, whole = log.read_bytes().splitlines()
    assert cut == b'{"time":"2026' and json.loads(whole)["rows"] == 2


@pytest.mark.parametrize(
    ("name", "value"),
    [("REEF_AUDIT_LOG", "yes"), ("REEF_AUDIT_LOG_BYTES", "0"), ("REEF_AUDIT_LOG_FILES", "none")],
)
def test_a_wrong_setting_stops_the_start(path, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError, match=name):
        create_app(path, API_KEY)


def test_a_line_that_fits_in_part_is_taken_back(tmp_path, monkeypatch):
    log = audit.AuditLog(tmp_path / "log")
    assert log._write({"rows": 1})
    write = os.write
    with monkeypatch.context() as patch:
        patch.setattr(audit.os, "write", lambda file, line: write(file, line[:9]))
        assert not log._write({"rows": 2})
    assert log._write({"rows": 3})
    found = [json.loads(line) for line in open(log.path)]
    assert [line.get("lost", line.get("rows")) for line in found] == [1, 1, 3]
