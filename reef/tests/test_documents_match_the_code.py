"""The documents name every module and do not repeat what an earlier version did."""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


@pytest.mark.parametrize("name", ["COMPATIBILITY.md", "HANDOFF.md"])
def test_no_document_calls_body_format_2_off_by_default(name):
    lines = [line for line in (ROOT / name).read_text().splitlines() if "REEF_BODY_FORMAT=2" in line]
    stale = [line[:120] for line in lines if re.search(r"off by default", line, re.IGNORECASE)]
    assert stale == []


def test_the_map_of_the_api_knows_the_audit_log():
    text = (ROOT / "docs" / "API-MAP.md").read_text()
    assert "Reef does not record which key did what" not in text


def test_the_time_of_a_removal_is_the_one_measured_with_the_present_code():
    row = next(
        line
        for line in (ROOT / "README.md").read_text().splitlines()
        if line.startswith("| `DELETE /v2/namespaces/{name}`")
    )
    assert "waited up to 0.9 s" not in row


def test_every_module_has_a_row_in_the_table_of_coverage():
    table = (ROOT / "VERIFICATION.md").read_text()
    modules = [path.name for path in (ROOT / "reef").glob("*.py") if path.stat().st_size]
    assert [name for name in modules if f"`{name}`" not in table] == []
