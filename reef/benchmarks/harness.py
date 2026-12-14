"""Server lifecycle, HTTP client and latency statistics shared by all workloads."""

import json
import os
import secrets
import socket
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

    def start(self, timeout=60):
        """Spawn the server and return seconds until /healthz answers ok."""
        self.port = free_port()
        self.url = f"http://127.0.0.1:{self.port}"
        command = [sys.executable, "-m", "uvicorn", "reef.api:create_app", "--factory"]
        command += ["--host", "127.0.0.1", "--port", str(self.port), "--no-access-log"]
        command += ["--log-level", "warning"]
        start = time.perf_counter()
        self.process = subprocess.Popen(command, env=self.env, cwd=ROOT)
        self.client = httpx.Client(
            base_url=self.url,
            headers={"Authorization": f"Bearer {self.key}"},
            timeout=600,
            trust_env=False,
            limits=httpx.Limits(max_connections=64, max_keepalive_connections=64),
        )
        while time.perf_counter() - start < timeout:
            if self.process.poll() is not None:
                raise RuntimeError(f"Reef exited with status {self.process.returncode}")
            try:
                if self.client.get("/healthz", timeout=1).json() == {"status": "ok"}:
                    return time.perf_counter() - start
            except httpx.TransportError:
                pass
            time.sleep(0.01)
        raise TimeoutError("Reef never became healthy")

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
