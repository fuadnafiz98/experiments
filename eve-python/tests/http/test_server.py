"""The CLI's dev server end to end: create a session, stream it, answer, cancel."""

import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).parents[2]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    work = tmp_path_factory.mktemp("srv")
    shutil.copytree(ROOT / "examples" / "weather", work / "weather")
    port = free_port()
    env = {**os.environ, "EVE_MODEL": "scripted"}
    p = subprocess.Popen(
        [sys.executable, "-m", "eve_python.cli", "dev", str(work / "weather"), "--port", str(port)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    t0 = time.monotonic()
    while time.monotonic() - t0 < 15:
        try:
            if httpx.get(base + "/eve/v1/health").status_code == 200:
                break
        except httpx.TransportError:
            time.sleep(0.05)
    else:
        p.kill()
        raise AssertionError(p.stdout.read())
    startup = time.monotonic() - t0
    yield base, startup
    p.terminate()
    p.wait(10)


def read(base: str, sid: str, **params) -> list[dict]:
    with httpx.stream("GET", f"{base}/eve/v1/session/{sid}/stream", params=params, timeout=10) as r:
        assert r.status_code == 200
        assert r.headers["x-eve-stream-version"] == "27"
        return [json.loads(line) for line in r.iter_lines() if line]


def types(records):
    return [f["type"] for r in records if "facts" in r for f in r["facts"]]


def test_dev_starts_fast(server):
    _, startup = server
    assert startup < 5.0


def test_create_and_stream_a_turn(server):
    base, _ = server
    r = httpx.post(f"{base}/eve/v1/session", json={"message": "Weather in Oslo?"})
    assert r.status_code == 202
    body = r.json()
    sid = body["sessionId"]
    assert body["ok"] is True and body["deliveryId"] and r.headers["x-eve-session-id"] == sid
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        recs = read(base, sid, includeTailIndex="true")
        if "turn.settled" in types(recs):
            break
        time.sleep(0.05)
    t = types(recs)
    for want in [
        "session.started",
        "turn.started",
        "call.requested",
        "call.settled",
        "content.completed",
        "turn.settled",
    ]:
        assert want in t
    tail = read(base, sid, startIndex="-1", follow="false")
    assert types(tail)[-1] == "delivery.settled"


def test_follow_streams_deltas_live(server):
    base, _ = server
    sid = httpx.post(f"{base}/eve/v1/session", json={"message": "Oslo?"}).json()["sessionId"]
    recs = []
    with httpx.stream("GET", f"{base}/eve/v1/session/{sid}/stream", timeout=10) as r:
        for line in r.iter_lines():
            if not line:
                continue
            rec = json.loads(line)
            recs.append(rec)
            if "turn.settled" in types([rec]):
                break
    assert any("progress" in x for x in recs)


def test_errors(server):
    base, _ = server
    assert httpx.post(f"{base}/eve/v1/session", json={"message": ""}).status_code == 400
    r = httpx.post(f"{base}/eve/v1/session/nope", json={"message": "hi"})
    assert r.status_code == 404
    r = httpx.post(f"{base}/eve/v1/session/nope", content=b"{not json")
    assert r.status_code == 400
    r = httpx.get(f"{base}/eve/v1/session/x/stream", params={"startIndex": "abc"})
    assert r.status_code in (400, 404)


def test_follow_up_message_and_idempotency_key(server):
    base, _ = server
    sid = httpx.post(f"{base}/eve/v1/session", json={"message": "Oslo?"}).json()["sessionId"]
    # A message sent while a turn runs steers that turn (eve's default turnPolicy), so let the
    # first turn settle before the follow-up.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and "turn.settled" not in types(
        read(base, sid, includeTailIndex="true")
    ):
        time.sleep(0.05)
    for _ in range(2):
        r = httpx.post(
            f"{base}/eve/v1/session/{sid}", json={"message": "and Lisbon?", "idempotencyKey": "k1"}
        )
        assert r.status_code == 202 and r.json()["deliveryId"] == "k1"
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        t = types(read(base, sid, includeTailIndex="true"))
        if t.count("turn.settled") >= 2:
            break
        time.sleep(0.05)
    time.sleep(0.3)
    t = types(read(base, sid, includeTailIndex="true"))
    assert t.count("turn.started") == 2  # the repeated key made no third turn


@pytest.mark.skipif(
    not os.environ.get("EVE_CLIENT_MODULE") or not shutil.which("node"),
    reason="set EVE_CLIENT_MODULE to eve's dist/src/client/index.js",
)
def test_eves_typescript_client(server):
    """The phase-1 gate: eve's own client works unchanged against eve-python."""
    base = server if isinstance(server, str) else server[0]
    out = subprocess.run(
        ["node", str(ROOT / "tests" / "client" / "gate.mjs"), base],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert out.returncode == 0, out.stdout + out.stderr


def test_review_http_fixes(server):
    """Review F12: public health, a stored message-free create, idempotent operationId."""
    base = server if isinstance(server, str) else server[0]
    assert httpx.get(base + "/eve/v1/health").status_code == 200
    r = httpx.post(base + "/eve/v1/session", json={})
    sid = r.json()["sessionId"]
    assert r.status_code == 202
    assert httpx.post(f"{base}/eve/v1/session/{sid}", json={"message": "hi"}).status_code == 202
    r1 = httpx.post(base + "/eve/v1/session", json={"message": "hi", "operationId": "op-1"})
    r2 = httpx.post(base + "/eve/v1/session", json={"message": "hi", "operationId": "op-1"})
    assert r1.json()["sessionId"] == r2.json()["sessionId"]
    assert r1.json().get("deliveryId") == r2.json().get("deliveryId")
