"""Mount the synthetic catalog with mcpfs.

Usage: python3 -I catalog/mount.py MOUNTPOINT [--scale N] [--services a,b,c] [--print]

Scale 1 mounts one stdio server per service (about 2,100 tools). Each extra
step adds a regional copy of every service, such as `payments-eu`, with the
same tool names and different records. `--print` shows the command instead of
running it. The mount runs in the foreground until it is unmounted.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from services import SERVICES  # noqa: E402

REGIONS = ["eu", "apac", "latam", "us-west", "africa", "mena", "nordics", "anz", "india"]
ROOT = HERE.parent
DRIVER = Path(os.environ.get("MCPFS_FUSEFS", ROOT / "mcpfs" / "target" / "release" / "mcpfs-fusefs"))


def servers(scale: int, names: list[str]) -> list[tuple[str, list[str]]]:
    if not 1 <= scale <= len(REGIONS) + 1:
        raise SystemExit(f"--scale must be between 1 and {len(REGIONS) + 1}")
    result = []
    for region in [""] + REGIONS[: scale - 1]:
        for service in names:
            name = f"{service}-{region}" if region else service
            command = [sys.executable, "-I", str(HERE / "server.py"), "--service", service]
            if region:
                command += ["--region", region]
            result.append((name, command))
    return result


def main() -> None:
    args = sys.argv[1:]
    if not args or args[0].startswith("-"):
        raise SystemExit(__doc__)
    mountpoint = args[0]
    scale = int(args[args.index("--scale") + 1]) if "--scale" in args else 1
    names = args[args.index("--services") + 1].split(",") if "--services" in args else list(SERVICES)
    unknown = [name for name in names if name not in SERVICES]
    if unknown:
        raise SystemExit(f"Unknown services: {', '.join(unknown)}")
    command = [str(DRIVER), "mount", mountpoint]
    for name, server in servers(scale, names):
        command += ["--server", name, "stdio://", "--command", *server]
    if "--print" in args:
        print(" \\\n  ".join(command))
        return
    if not DRIVER.exists():
        raise SystemExit(f"{DRIVER} is missing. Run scripts/setup.sh first.")
    os.execv(command[0], command)


if __name__ == "__main__":
    main()
