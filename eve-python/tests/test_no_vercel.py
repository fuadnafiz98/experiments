"""eve-python never uses a Vercel service (import-linter cannot forbid a
subpackage of an external package, so this checks the source instead)."""

import re
from pathlib import Path

SRC = Path(__file__).parents[1] / "src" / "eve_python"


def test_no_ai_gateway_import():
    pattern = re.compile(r"^\s*(from|import)\s+ai\.providers\.ai_gateway", re.M)
    hits = [str(p) for p in SRC.rglob("*.py") if pattern.search(p.read_text())]
    assert hits == []
