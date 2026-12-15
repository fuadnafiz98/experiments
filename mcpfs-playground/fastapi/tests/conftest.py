"""Fixtures for the FastAPI deep dive: start servers, mount them with mcpfs, run tools, record numbers."""

from __future__ import annotations

import contextlib
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import pytest

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent
DRIVER = Path(os.environ.get("MCPFS_FUSEFS", ROOT / "mcpfs" / "target" / "release" / "mcpfs-fusefs"))
SDK_PYTHON = HERE / ".venv" / "bin" / "python"
FASTAPI_MCP_PYTHON = HERE / ".venv-fastapi-mcp" / "bin" / "python"
RESULTS = HERE / "results" / "deep-dive.json"

RECORD: dict = {"sections": {}, "findings": []}


def pytest_sessionstart(session):
    for path in (DRIVER, SDK_PYTHON, FASTAPI_MCP_PYTHON):
        if not path.exists():
            pytest.exit(f"{path} is missing. Run ./setup.sh in {HERE}.", returncode=2)


def pytest_sessionfinish(session, exitstatus):
    RESULTS.parent.mkdir(exist_ok=True)
    RECORD["versions"] = versions()
    RECORD["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    RESULTS.write_text(json.dumps(RECORD, indent=2) + "\n")


def versions() -> dict:
    found = {"mcpfs": (ROOT / "MCPFS_REVISION").read_text().strip()[:7] if (ROOT / "MCPFS_REVISION").exists() else "unknown"}
    for python, names in ((SDK_PYTHON, ["fastapi", "mcp", "pydantic", "uvicorn"]), (FASTAPI_MCP_PYTHON, ["fastapi-mcp", "mcp"])):
        script = "import importlib.metadata as m, json, sys; print(json.dumps({n: m.version(n) for n in sys.argv[1:]}))"
        output = subprocess.run([python, "-c", script, *names], capture_output=True, text=True, check=True).stdout
        label = "fastapi-mcp env" if python == FASTAPI_MCP_PYTHON else "sdk env"
        found[label] = json.loads(output)
    return found


@pytest.fixture(scope="session")
def record():
    """record(section, key, value) keeps a measurement for results/deep-dive.json."""
    def save(section: str, key: str, value):
        RECORD["sections"].setdefault(section, {})[key] = value
    return save


@pytest.fixture(scope="session")
def finding():
    """finding(area, text) keeps an observation for the report."""
    def save(area: str, text: str):
        entry = {"area": area, "text": text}
        if entry not in RECORD["findings"]:
            RECORD["findings"].append(entry)
    return save


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@dataclass
class Server:
    name: str
    port: int
    mcp_path: str
    process: subprocess.Popen
    token: str | None = None

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}{self.mcp_path}"

    @property
    def base(self) -> str:
        return f"http://127.0.0.1:{self.port}"


@contextlib.contextmanager
def start_server(kind: str, *extra: str, token: str | None = None, timeout: float = 60):
    port = free_port()
    if kind == "fastapi-mcp":
        command = [FASTAPI_MCP_PYTHON, "-u", "serve_fastapi_mcp.py", "--port", str(port), *extra]
        mcp_path, ready = "/mcp", "/openapi.json"
    else:
        command = [SDK_PYTHON, "-u", "serve_sdk.py", "--port", str(port), *extra] + (["--token", token] if token else [])
        mcp_path, ready = "/mcp/", "/health"
    log = tempfile.TemporaryFile()
    process = subprocess.Popen(command, cwd=HERE, stdout=log, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + timeout
        while True:
            try:
                if httpx.get(f"http://127.0.0.1:{port}{ready}", timeout=1).status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            if process.poll() is not None or time.monotonic() > deadline:
                log.seek(0)
                raise RuntimeError(f"{kind} server did not start:\n{log.read().decode()[-2000:]}")
            time.sleep(0.1)
        yield Server(kind, port, mcp_path, process, token)
    finally:
        process.terminate()
        try:
            process.wait(5)
        except subprocess.TimeoutExpired:
            process.kill()
        log.close()


@dataclass
class Mount:
    path: Path
    process: subprocess.Popen
    seconds: float
    log: list[str] = field(default_factory=list)

    def run(self, relative: str, *args: str, stdin: str | None = None, timeout: float = 30) -> subprocess.CompletedProcess:
        return subprocess.run([str(self.path / relative), *args], input=stdin, capture_output=True, text=True, timeout=timeout)

    def json(self, relative: str, *args: str, stdin: str | None = None):
        result = self.run(relative, *args, stdin=stdin)
        assert result.returncode == 0, f"{relative} exited {result.returncode}: {result.stdout}{result.stderr}"
        return json.loads(result.stdout)


class MountFailed(Exception):
    def __init__(self, message: str, seconds: float):
        super().__init__(message)
        self.seconds = seconds


@contextlib.contextmanager
def mount(*arguments: str, env: dict | None = None, timeout: float = 120):
    """Mount with mcpfs-fusefs. Arguments follow the mountpoint, e.g. mount(url) or mount("--server", ...).
    The first argument may be a URL (single-server form)."""
    directory = Path(tempfile.mkdtemp(prefix="mcpfs-deep-dive-"))
    target = directory / "mcp"
    target.mkdir()
    if arguments and not arguments[0].startswith("--"):
        command = [str(DRIVER), "mount", arguments[0], str(target), *arguments[1:]]
    else:
        command = [str(DRIVER), "mount", str(target), *arguments]
    log = tempfile.TemporaryFile()
    started = time.monotonic()
    process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env={**os.environ, **(env or {})})
    try:
        while not os.path.ismount(target):
            if process.poll() is not None or time.monotonic() - started > timeout:
                log.seek(0)
                raise MountFailed(log.read().decode().strip()[-2000:] or f"mcpfs exited with {process.returncode}", time.monotonic() - started)
            time.sleep(0.02)
        yield Mount(target, process, time.monotonic() - started)
    finally:
        if os.path.ismount(target):
            subprocess.run(["fusermount3", "-u", "--", str(target)], check=False)
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(5)
            except subprocess.TimeoutExpired:
                process.kill()
        subprocess.run(["fusermount3", "-uz", "--", str(target)], check=False, capture_output=True)
        log.close()
        target.rmdir()
        directory.rmdir()


@pytest.fixture(scope="session")
def fapi_server():
    with start_server("fastapi-mcp") as server:
        yield server


@pytest.fixture(scope="session")
def sdk_server():
    with start_server("sdk") as server:
        yield server


@pytest.fixture(scope="session")
def fapi(fapi_server, record):
    with mount(fapi_server.url) as mounted:
        record("mount", "fastapi-mcp seconds", round(mounted.seconds, 3))
        yield mounted


@pytest.fixture(scope="session")
def sdk(sdk_server, record):
    with mount(sdk_server.url) as mounted:
        record("mount", "sdk seconds", round(mounted.seconds, 3))
        yield mounted


def percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(share * (len(ordered) - 1)))]


sys.path.insert(0, str(HERE))
