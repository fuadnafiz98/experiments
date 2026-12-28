"""Load the recorded cases and the rows of the API map that they refer to."""

import json
import re
from pathlib import Path

FOLDER = Path(__file__).parent
MANIFEST = FOLDER / "manifest.json"
API_MAP = FOLDER.parent / "docs" / "API-MAP.md"
CLASSIFICATIONS = ("done", "partial", "missing")

_CELL_BORDER = re.compile(r"(?<!\\)\|")
_ROW_ID = re.compile(r"[A-Z]\d+")


def load_manifest(path=MANIFEST):
    """Return the cases in the order of the manifest and the ids still expected to fail."""
    manifest = json.loads(path.read_text())
    cases = [
        case for name in manifest["case_files"] for case in json.loads((path.parent / name).read_text())
    ]
    return cases, set(manifest["expected_after_round_1"])


def rows_of(case):
    """The ids of the API map rows that a case shows, its own id first."""
    return [case["id"], *case.get("also_shows", [])]


def map_statuses(path=API_MAP):
    """Return the status of every row of the API map by row id."""
    statuses = {}
    for line in path.read_text().splitlines():
        cells = [cell.strip() for cell in _CELL_BORDER.split(line)[1:-1]]
        if len(cells) == 5 and _ROW_ID.fullmatch(cells[0]):
            statuses[cells[0]] = cells[3]
    return statuses


def skipped_rows(path=FOLDER / "README.md"):
    """Return the row ids listed in the table of skipped rows of the suite's README."""
    section = path.read_text().split("## Skipped rows", 1)[1]
    listed = re.findall(r"^\| ([A-Z]\d+(?:, [A-Z]\d+)*) \|", section, re.MULTILINE)
    return [row for line in listed for row in line.split(", ")]
