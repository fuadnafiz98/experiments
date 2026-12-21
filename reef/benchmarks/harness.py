"""Server lifecycle, HTTP client and latency statistics shared by all workloads."""

import hashlib
import json
import os
import secrets
import socket
import stat
import subprocess
import sys
import time
from pathlib import Path

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
JSON = {"content-type": "application/json"}


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def dumps(body):
    return json.dumps(body, separators=(",", ":")).encode()


class Server:
    """A Reef subprocess on a free loopback port with its own database and random key."""

    cwd = ROOT
    ready_path = "/healthz"
    ready_status = "ok"

    def __init__(self, workdir, extra_env=None):
        self.workdir = Path(workdir)
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.db = self.workdir / "reef.sqlite3"
        self.key = secrets.token_urlsafe(24)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("TURBOPUFFER_", "REEF_"))}
        self.env.update(extra_env or {})
        self.env.update(REEF_DB=str(self.db), REEF_API_KEY=self.key, NO_PROXY="127.0.0.1")
        self.env["no_proxy"] = "127.0.0.1"
        self.env["PYTHONPATH"] = str(ROOT) + os.pathsep + self.env.get("PYTHONPATH", "")
        self.process = None
        self.client = None

    def command(self):
        return [
            sys.executable,
            "-m",
            "uvicorn",
            "reef.api:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(self.port),
            "--no-access-log",
            "--log-level",
            "warning",
        ]

    def start(self, timeout=60):
        """Spawn the server and return seconds until its readiness endpoint responds."""
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        start = time.perf_counter()
        self.process = subprocess.Popen(self.command(), env=self.env, cwd=self.cwd)
        self.client = httpx.Client(
            base_url=self.url,
            headers={"Authorization": f"Bearer {self.key}"},
            timeout=600,
            trust_env=False,
            limits=httpx.Limits(max_connections=64, max_keepalive_connections=64),
        )
        while time.perf_counter() - start < timeout:
            if self.process.poll() is not None:
                raise RuntimeError(f"{type(self).__name__} exited with status {self.process.returncode}")
            try:
                response = self.client.get(self.ready_path, timeout=1)
                if response.status_code == 200 and response.json() == {"status": self.ready_status}:
                    return time.perf_counter() - start
            except (httpx.TransportError, ValueError):
                pass
            time.sleep(0.01)
        raise TimeoutError(f"{type(self).__name__} never became healthy at {self.ready_path}")

    def stop(self):
        if self.client is not None:
            self.client.close()
            self.client = None
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(30)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
        self.process = None

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *exc):
        self.stop()

    def post(self, path, content):
        response = self.client.post(path, content=content, headers=JSON)
        if response.status_code != 200:
            raise RuntimeError(f"POST {path} -> {response.status_code}: {response.text[:500]}")
        return response

    def memory(self):
        """Peak (VmHWM) and current (VmRSS) server resident memory in MiB."""
        values = {}
        try:
            for line in Path(f"/proc/{self.process.pid}/status").read_text().splitlines():
                name, _, rest = line.partition(":")
                if name in ("VmHWM", "VmRSS"):
                    values[name] = round(int(rest.split()[0]) / 1024, 1)
        except (OSError, AttributeError):
            return {}
        return {"server_peak_rss_mb": values.get("VmHWM"), "server_rss_mb": values.get("VmRSS")}

    def disk(self):
        return sum(
            path.stat().st_size
            for path in (self.db, Path(f"{self.db}-wal"), Path(f"{self.db}-shm"))
            if path.exists()
        )


class BlowfishServer(Server):
    """Run a local Blowfish binary with a fresh file-backed store."""

    ready_path = "/"
    ready_status = "🐡"

    def __init__(self, workdir, binary):
        self.workdir = Path(workdir).resolve()
        self.workdir.mkdir(parents=True, exist_ok=True)
        self.cwd = self.workdir
        self.storage = self.workdir / "store"
        self.storage.mkdir()
        scratch = self.workdir / "scratch"
        scratch.mkdir()
        self.binary = binary
        self.key = secrets.token_urlsafe(24)
        self.env = {
            "BLOWFISH_ADMIN_KEY": self.key,
            "TMPDIR": str(scratch),
            "RUST_LOG": "warn",
        }
        self.process = self.client = None

    def command(self):
        return [
            str(self.binary),
            "serve",
            "--listen",
            f"127.0.0.1:{self.port}",
            "--require-auth",
            "--storage-url",
            self.storage.as_uri(),
        ]

    def binary_sha256(self):
        with self.binary.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    def disk(self):
        total = 0
        for path in self.storage.rglob("*"):
            try:
                status = path.stat()
            except FileNotFoundError:
                continue  # Background compaction may have replaced this object.
            if stat.S_ISREG(status.st_mode):
                total += status.st_size
        return total


def summarize(latencies, wall=None):
    """Client wall-clock stats in ms; the first (cold) request is reported apart from the warm ones."""
    latencies = [s * 1000 for s in latencies]
    if not latencies:
        return {"queries": 0}
    warm = np.array(latencies[1:] or latencies)
    wall = sum(latencies) / 1000 if wall is None else wall
    return {
        "queries": len(latencies),
        "cold_ms": round(latencies[0], 2),
        "p50_ms": round(float(np.percentile(warm, 50)), 2),
        "p95_ms": round(float(np.percentile(warm, 95)), 2),
        "p99_ms": round(float(np.percentile(warm, 99)), 2),
        "mean_ms": round(float(warm.mean()), 2),
        "qps": round(len(latencies) / wall, 2) if wall else None,
    }


def timed(server, path, bodies):
    """Send pre-serialised bodies sequentially; return per-request seconds, wall seconds, parsed JSON."""
    latencies, results = [], []
    start = time.perf_counter()
    for body in bodies:
        t = time.perf_counter()
        response = server.post(path, body)
        latencies.append(time.perf_counter() - t)
        results.append(response.json())
    return latencies, time.perf_counter() - start, results
