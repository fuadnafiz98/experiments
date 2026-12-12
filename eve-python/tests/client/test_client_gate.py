"""eve's own TypeScript client against eve-python: approvals, steering, cancel, reconnect, kill.

Needs Node.js and eve's built client (``EVE_CLIENT_MODULE`` set to eve's
``dist/src/client/index.js``); skipped otherwise. The server runs ``tests/client/agent``.
"""

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

HERE = Path(__file__).parent
GATE = HERE / "gate_full.mjs"

pytestmark = pytest.mark.skipif(
    not os.environ.get("EVE_CLIENT_MODULE") or not shutil.which("node"),
    reason="set EVE_CLIENT_MODULE to eve's dist/src/client/index.js",
)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(project: Path, port: int) -> subprocess.Popen:
    p = subprocess.Popen(
        [sys.executable, "-m", "eve_python.cli", "dev", str(project), "--port", str(port)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            if httpx.get(base + "/eve/v1/health").status_code == 200:
                return p
        except httpx.TransportError:
            time.sleep(0.05)
    p.kill()
    raise AssertionError(p.stdout.read() if p.stdout else "server did not start")


@pytest.fixture
def project(tmp_path):
    shutil.copytree(HERE / "agent", tmp_path / "gate" / "agent")
    return tmp_path / "gate"


def node(*args: str, timeout: float = 60) -> str:
    out = subprocess.run(
        ["node", str(GATE), *args], capture_output=True, text=True, timeout=timeout
    )
    assert out.returncode == 0, out.stdout + out.stderr
    return out.stdout


def test_scenarios(project):
    port = free_port()
    server = start_server(project, port)
    try:
        out = node(f"http://127.0.0.1:{port}", "scenarios")
    finally:
        server.terminate()
        server.wait(10)
    for name in ("approvals", "steering", "cancelMidTurn", "reconnect"):
        assert f"ok {name}" in out, out


def test_server_killed_mid_turn(project):
    """kill -9 mid-reply; a restarted server finishes the turn and the client resumes at its
    cursor."""
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    server = start_server(project, port)
    starter = subprocess.Popen(
        ["node", str(GATE), base, "kill-start"], stdout=subprocess.PIPE, text=True
    )
    try:
        assert starter.stdout is not None
        started = json.loads(starter.stdout.readline())
        server.send_signal(signal.SIGKILL)
        server.wait(10)
    finally:
        starter.kill()
        starter.wait(10)
    server = start_server(project, port)
    try:
        out = node(base, "kill-finish", started["sessionId"], str(started["index"]))
    finally:
        server.terminate()
        server.wait(10)
    assert "ok kill" in out, out
    assert_stream_valid(project / ".eve-python" / "dev.db", started["sessionId"])


def assert_stream_valid(db: Path, session_id: str) -> None:
    """Run eve's stream checker over every stored line of the session."""
    import asyncio

    from eve_python.protocol.events.checker import create_stream_checker
    from eve_python.store.sqlite import SQLiteStore

    async def lines() -> list[tuple[int, str]]:
        store = SQLiteStore(str(db))
        await store.open()
        try:
            return await store.read_lines(session_id, 0, 100_000)
        finally:
            await store.close()

    checker = create_stream_checker()
    violations = [
        v
        for position, line in asyncio.run(lines())
        for v in checker.check(json.loads(line), position)
    ]
    assert not violations, [f"{v.position}: [{v.rule}] {v.message}" for v in violations]
