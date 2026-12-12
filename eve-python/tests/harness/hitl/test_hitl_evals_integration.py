"""Port of ``harness/hitl/hitl-evals.integration.test.ts``.

The suite drives eve's whole agent through ``defineEval`` (``createAgent``, the in-process eval
harness, responder OAuth, ``ask_question``, model sign-in), none of which this layer ports.
"""

from __future__ import annotations

import pytest


def test_covers_authorized_response_responder_oauth_dynamic_guarded_replay_slow_once_replay_ask_question_steering_interactive_auth_and_model_sign_in() -> (  # noqa: E501
    None
):
    pytest.skip(
        "needs createAgent, defineEval, the in-process eval harness, OAuth sign-ins and "
        "ask_question, which are outside the tool-execution and human-in-the-loop layers"
    )
