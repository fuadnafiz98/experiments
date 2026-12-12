"""Port of ``protocol/session-projection/display-name.test.ts``."""

import pytest

from eve_python.protocol.projection.display_name import (
    display_name,
    display_proper_name,
    display_title,
)


@pytest.mark.parametrize(
    ("identifier", "name", "title"),
    [
        ("researcher", "researcher", "Researcher"),
        ("create_issue", "create issue", "Create issue"),
        ("code-reviewer", "code reviewer", "Code reviewer"),
        ("code__code_reviewer", "code reviewer", "Code reviewer"),
        ("memory__remove_memory", "remove memory", "Remove memory"),
        ("listPullRequests", "list pull requests", "List pull requests"),
        ("getPRStatus", "get PR status", "Get PR status"),
        ("sync_CRM_accounts", "sync CRM accounts", "Sync CRM accounts"),
        ("s3_upload", "s3 upload", "S3 upload"),
        ("___", "___", "___"),
    ],
)
def test_renders_display_name(identifier: str, name: str, title: str) -> None:
    assert display_name(identifier) == name
    assert display_title(identifier) == title


@pytest.mark.parametrize(
    ("identifier", "name"),
    [("linear", "Linear"), ("GitHub", "GitHub"), ("my_crm", "My crm"), ("code__github", "Github")],
)
def test_renders_display_proper_name(identifier: str, name: str) -> None:
    assert display_proper_name(identifier) == name
