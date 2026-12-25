"""Run the official Node SDK smoke test against disposable Reef databases."""

import argparse
import os
import secrets
import subprocess
import tempfile
from pathlib import Path

from scripts.compat import REVISION, app

# Newer than the version in Blowfish's lockfile, which still supplies the other packages.
SDK = "@turbopuffer/turbopuffer@2.16.0"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path, help="Blowfish checkout containing the pinned revision")
    parser.add_argument(
        "--port", type=int, default=18897, help="first of two consecutive loopback ports"
    )
    args = parser.parse_args()
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("TURBOPUFFER_", "COMPAT_", "REEF_"))
    }
    key = secrets.token_urlsafe(24)
    env.update(REEF_API_KEY=key, NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    with tempfile.TemporaryDirectory() as work:
        directory = Path(work)
        for filename in ("package.json", "package-lock.json", "smoke.mjs"):
            contents = subprocess.check_output(
                ["git", "-C", str(args.reference), "show", f"{REVISION}:compat/smoke-ts/{filename}"]
            )
            (directory / filename).write_bytes(contents)
        subprocess.run(
            ["npm", "install", "--save-exact", "--no-audit", "--no-fund", SDK], cwd=directory, check=True
        )
        local = dict(env, REEF_DB=str(directory / "main.sqlite3"))
        throttled = dict(env, REEF_DB=str(directory / "slow.sqlite3"), REEF_WRITE_BYTES_PER_SECOND="1")
        with app(args.port, local) as url, app(args.port + 1, throttled) as slow:
            subprocess.run(
                ["node", "smoke.mjs", url],
                cwd=directory,
                env=dict(env, COMPAT_API_KEY=key, COMPAT_BACKPRESSURE_URL=slow),
                check=True,
            )


if __name__ == "__main__":
    main()
