"""Port of ``approval/definition.test.ts``."""

from __future__ import annotations

import inspect
from typing import Any
from unittest.mock import Mock

import pytest

from eve_python.approval.definition import ApprovalConfiguration, resolve_approval_policy


async def _resolved(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


async def test_preserves_request_time_function_shorthand() -> None:
    def policy(_context: Any) -> str:
        return "user-approval"

    assert await _resolved(resolve_approval_policy(policy)({})) == "user-approval"


async def test_resolves_request_policy_from_the_object_form() -> None:
    policy = Mock(return_value="not-applicable")
    approval = ApprovalConfiguration(request=policy, response=lambda _c: {"status": "allowed"})
    assert await _resolved(resolve_approval_policy(approval)({})) == "not-applicable"
    policy.assert_called_once()


def test_keeps_response_authorization_context_capability_narrow() -> None:
    pytest.skip("expectTypeOf is a compile-time TypeScript type assertion")
