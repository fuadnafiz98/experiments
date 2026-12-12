"""Port of ``harness/hitl/budget.test.ts``."""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock

import pytest

from eve_python.harness.hitl.budget import (
    DEFAULT_SESSION_USAGE_LIMIT,
    check_session_usage_limit,
)
from eve_python.harness.session_usage import NO_USAGE
from eve_python.testing.matchers import match_object
from eve_python.testing.session_usage import accept_session_budget, with_session_usage

session: dict[str, Any] = {"sessionId": "alice", "state": {}}


def test_counts_new_input_and_cache_writes_but_not_cache_reads_by_default() -> None:
    base: dict[str, Any] = {
        "can_ask": True,
        "session": session,
        "turn_sequence": 0,
        "limit": DEFAULT_SESSION_USAGE_LIMIT,
    }
    assert (
        check_session_usage_limit(
            **base,
            usage={**NO_USAGE, "inputTokens": 80_000_000, "cacheReadTokens": 40_000_001},
        )["kind"]
        == "within"
    )
    assert (
        check_session_usage_limit(
            **base,
            usage={
                **NO_USAGE,
                "inputTokens": 80_000_000,
                "cacheReadTokens": 40_000_000,
                "cacheWriteTokens": 5_000_000,
            },
        )["kind"]
        == "ask"
    )


def test_does_not_call_authored_code_for_an_empty_window() -> None:
    limit = Mock(return_value=True)
    assert (
        check_session_usage_limit(
            can_ask=True, session=session, turn_sequence=0, limit=limit, usage=NO_USAGE
        )["kind"]
        == "within"
    )
    limit.assert_not_called()


@pytest.mark.parametrize("can_ask", [True, False])
def test_passes_lifetime_and_window_usage_to_the_authored_policy(can_ask: bool) -> None:
    prior = {**NO_USAGE, "inputTokens": 35, "costUsd": 0.25}
    current = {**NO_USAGE, "inputTokens": 45, "costUsd": 0.5}
    reset = accept_session_budget(with_session_usage(session, prior))
    limit = Mock(side_effect=lambda usage: (usage["window"].get("costUsd") or 0) >= 0.25)
    result = check_session_usage_limit(
        can_ask=can_ask, session=reset, turn_sequence=1, limit=limit, usage=current
    )
    limit.assert_called_once_with(
        {"total": current, "window": {**NO_USAGE, "inputTokens": 10, "costUsd": 0.25}}
    )
    assert result["kind"] == ("ask" if can_ask else "fail")
    if result["kind"] == "fail":
        match_object(result, {"code": "SESSION_USAGE_LIMIT_REACHED", "details": {"total": current}})
    if result["kind"] == "ask":
        assert result["ask"]["interactionId"] == "alice:1:limit:usage:1"


def test_does_not_let_a_javascript_policy_mutate_committed_usage_or_failure_details() -> None:
    usage = {**NO_USAGE, "inputTokens": 10}

    def limit(arg: dict[str, Any]) -> bool:
        arg["total"]["inputTokens"] = 0
        arg["window"]["outputTokens"] = 99
        return True

    result = check_session_usage_limit(
        can_ask=False, session=session, turn_sequence=0, usage=usage, limit=limit
    )
    assert usage == {**NO_USAGE, "inputTokens": 10}
    match_object(
        result,
        {
            "kind": "fail",
            "details": {
                "total": {"inputTokens": 10, "outputTokens": 0},
                "window": {"inputTokens": 10, "outputTokens": 0},
            },
        },
    )


def test_allows_an_authored_uncapped_policy() -> None:
    assert (
        check_session_usage_limit(
            can_ask=False,
            session=session,
            turn_sequence=0,
            limit=lambda _: False,
            usage={**NO_USAGE, "inputTokens": 100_000_000},
        )["kind"]
        == "within"
    )
