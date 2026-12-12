"""Port of ``tools/definition-auth.test.ts``.

eve's ``defineTool`` authoring API is not ported: eve-python agents author tools with
``ai.tool`` (``tools/ai_python.py`` adapts them), so these runtime checks have no subject.
"""

from __future__ import annotations

import pytest

_REASON = "defineTool is not ported; eve-python tools are ai.tool functions (tools/ai_python.py)"


def test_rejects_top_level_auth_at_runtime() -> None:
    pytest.skip(_REASON)


def test_rejects_the_removed_field_with_approval_policy_guidance() -> None:
    pytest.skip(_REASON)
