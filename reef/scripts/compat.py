"""Run a pinned external SDK suite only against disposable loopback instances."""

import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen

REVISION = "937ca88c61a84ae0d119417823fb36e24d83bf42"


@contextmanager
def server(command, port, env, health=True):
    process = subprocess.Popen(command, env=env)
    try:
        for _ in range(150):
            if process.poll() is not None:
                raise RuntimeError(f"server on {port} exited")
            try:
                if health:
                    with urlopen(f"http://127.0.0.1:{port}/healthz", timeout=1) as r:
                        assert r.status == 200
                else:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        pass
                break
            except OSError:
                time.sleep(0.1)
        else:
            raise TimeoutError(f"server on {port} never ready")
        yield f"http://127.0.0.1:{port}"
    finally:
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def app(port, env):
    return server(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "reef.api:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--no-access-log",
            "--log-level",
            "warning",
        ],
        port,
        env,
    )


def main():
    root = Path(sys.argv[1]).resolve()
    actual = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    if actual != REVISION:
        raise SystemExit(f"Use Blowfish commit {REVISION}")
    key = secrets.token_urlsafe(24)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("TURBOPUFFER_", "COMPAT_", "REEF_"))}
    env.update(
        REEF_LEGACY_I8="1",
        REEF_LEGACY_SCHEMA="1",
        REEF_API_KEY=key,
        NO_PROXY="127.0.0.1",
        no_proxy="127.0.0.1",
        OPENBLAS_NUM_THREADS="1",
    )
    env["PYTHONPATH"] = str(root / "compat" / "src") + os.pathsep + env.get("PYTHONPATH", "")
    with tempfile.TemporaryDirectory() as work:

        def db(name):
            return dict(env, REEF_DB=str(Path(work) / f"{name}.db"))

        def check(url, embed, rerank, *args, **extra):
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scripts.compat_cli",
                    "check",
                    "--base-url",
                    url,
                    "--api-key",
                    key,
                    *args,
                ],
                env=dict(env, COMPAT_MODELS_EMBED=embed, COMPAT_MODELS_RERANK=rerank, **extra),
                check=True,
            )

        with (
            app(18787, db("local")) as url,
            app(18788, dict(db("slow"), REEF_WRITE_BYTES_PER_SECOND="1")) as slow,
        ):
            check(url, "local/hash-v1", "local/lexical-v1", COMPAT_BACKPRESSURE_URL=slow)
        with server(
            [sys.executable, "-m", "compat.fake_models", "18789"], 18789, env, False
        ) as provider:
            remote = dict(
                db("provider"),
                REEF_EMBED_URL=provider + "/v1/embeddings",
                REEF_EMBED_MODEL="test-embed",
                REEF_EMBED_DIMS="64",
                REEF_RERANK_URL=provider + "/v1/rerank",
                REEF_RERANK_MODEL="test-rerank",
            )
            with app(18787, remote) as url:
                check(url, "test-embed", "test-rerank", "--models")


if __name__ == "__main__":
    main()
