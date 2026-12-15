"""Print every tool definition in the catalog as JSON, grouped by server.

Usage: python3 -I catalog/export_tools.py [--scale N]

The output matches what each server returns from tools/list, so it is what a
gateway would put in a model's tool list. It runs the servers directly and
does not need a mount.
"""

from __future__ import annotations

import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from mount import servers  # noqa: E402
from services import SERVICES  # noqa: E402


def dump(item: tuple[str, list[str]]) -> dict:
    name, command = item
    output = subprocess.run([*command, "--dump-tools"], check=True, capture_output=True, text=True).stdout
    return {"server": name, "tools": json.loads(output)}


def main() -> None:
    scale = int(sys.argv[sys.argv.index("--scale") + 1]) if "--scale" in sys.argv else 1
    with ThreadPoolExecutor(max_workers=8) as pool:
        result = list(pool.map(dump, servers(scale, list(SERVICES))))
    json.dump(result, sys.stdout)


if __name__ == "__main__":
    main()
