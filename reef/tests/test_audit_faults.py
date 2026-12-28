"""The audit log keeps its lines when a file cannot be renamed and when a request is cut off."""

import asyncio
import errno
import json
import os
import threading

import pytest
from conftest import API_KEY

from reef import audit
from reef.api import create_app
from reef.store import Store


def lines(path):
    """Return the parsed lines of all files of a log, the oldest first."""
    names = [f"{path}.{number}" for number in range(99, 0, -1)] + [str(path)]
    return [json.loads(line) for name in names if os.path.isfile(name) for line in open(name)]


@pytest.fixture
def pinned(tmp_path, monkeypatch):
    """A log with older files whose current file cannot be renamed, as with a file that is a mount."""
    log = audit.AuditLog(tmp_path / "log", most=200, files=3)
    for number in range(20):
        assert log._write({"rows": number})
    assert os.path.exists(f"{log.path}.3")
    replace = os.replace

    def refuse(source, target):
        if source == log.path:
            raise OSError(errno.EBUSY, os.strerror(errno.EBUSY))
        replace(source, target)

    monkeypatch.setattr(audit.os, "replace", refuse)
    return log


def test_a_rename_that_fails_deletes_no_older_file(pinned):
    before = [line["rows"] for line in lines(pinned.path)]
    for number in range(20, 30):
        pinned._write({"rows": number})
    after = [line.get("rows") for line in lines(pinned.path)]
    assert [rows for rows in before if rows not in after] == []


def test_a_rename_that_fails_loses_no_line(pinned):
    for number in range(20, 30):
        pinned._write({"rows": number})
    found = {line.get("rows") for line in lines(pinned.path)}
    assert set(range(20, 30)) <= found


def test_a_file_that_can_be_renamed_again_is_rotated_without_a_loss(pinned, monkeypatch, caplog):
    for number in range(20, 30):
        assert pinned._write({"rows": number})
    assert [record.levelname for record in caplog.records] == ["ERROR"]
    before = [line["rows"] for line in lines(pinned.path)]
    monkeypatch.undo()
    assert pinned._write({"rows": 30})
    after = [line["rows"] for line in lines(pinned.path)]
    assert after == [*range(after[0], 31)] and set(range(20, 30)) < set(before) & set(after)
    assert [line["rows"] for line in lines(pinned.path + ".1")][-10:] == [*range(20, 30)]
    assert not os.path.exists(pinned.path + ".0")


def test_a_rotation_that_a_stop_interrupted_goes_on(tmp_path):
    log = audit.AuditLog(tmp_path / "log", most=200, files=3)
    for number in range(8):
        log._write({"rows": number})
    os.replace(log.path, f"{log.path}.0")
    for number in range(8, 13):
        assert log._write({"rows": number})
    rows = [line["rows"] for line in lines(log.path)]
    assert rows == [*range(rows[0], 13)] and rows[0] < 8
    assert not os.path.exists(f"{log.path}.0")


def test_a_write_whose_request_is_cancelled_by_a_stop_has_a_line(tmp_path, monkeypatch):
    monkeypatch.setenv("REEF_AUDIT_LOG", "1")
    started, go = threading.Event(), threading.Event()
    submit = Store.submit

    def slow(self, name, body):
        started.set()
        go.wait(10)
        return submit(self, name, body)

    monkeypatch.setattr(Store, "submit", slow)
    path = tmp_path / "reef.db"
    app = create_app(path, API_KEY)
    body = json.dumps({"upsert_rows": [{"id": 1}]}).encode()
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v2/namespaces/a",
        "raw_path": b"/v2/namespaces/a",
        "query_string": b"",
        "headers": [(b"authorization", f"Bearer {API_KEY}".encode())],
        "client": ("127.0.0.1", 1),
        "server": ("127.0.0.1", 2),
        "root_path": "",
        "state": {},
    }

    async def stop_during_the_write():
        asked = False

        async def receive():
            nonlocal asked
            if asked:
                await asyncio.Event().wait()
            asked = True
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            pass

        task = asyncio.create_task(app(scope, receive, send))
        await asyncio.to_thread(started.wait, 10)
        task.cancel()
        await asyncio.sleep(0.1)
        go.set()
        await asyncio.wait([task])

    asyncio.run(stop_during_the_write())
    store = Store(path, read_only=True)
    with store.transaction() as db:
        assert db.execute("SELECT count(*) FROM docs").fetchone()[0] == 1
    assert [line["namespace"] for line in lines(f"{path}.audit.log")] == ["a"]
