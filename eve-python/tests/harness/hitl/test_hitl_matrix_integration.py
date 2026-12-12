"""Port of ``harness/hitl/hitl-matrix.integration.test.ts``.

The matrix drives eve's whole agent (``createAgent``, ``defineEval``, the in-process eval
harness, ``defineTool`` and the just-bash sandbox), none of which this layer ports.
"""

from __future__ import annotations

import pytest

_REASON = (
    "needs createAgent, defineEval, the in-process eval harness, defineTool and a sandbox, "
    "which are outside the tool-execution and human-in-the-loop layers"
)


def test_reuses_once_session_grants_and_cancels_superseded_approvals_cleanly_on_follow_up_turns() -> (  # noqa: E501
    None
):
    pytest.skip(_REASON)


def test_handles_budget_hold_continue_stop_and_cancel_in_process() -> None:
    pytest.skip(_REASON)
