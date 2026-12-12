"""Port of ``execution/model-port/call/attempts.integration.test.ts``: skipped.

These cases drive whole kernel steps through ``createTestKernel`` with AI SDK mock language
models. ``eve_python.testing.kernel.create_test_kernel`` still raises ``NotImplementedError``
(the test kernel host is roadmap 1.9 in docs/plan.md), so each case is listed and skipped.
The model step they exercise runs end to end in ``tests/execution/core`` (scripted ai-python
models through ``run_core_step``).
"""

import pytest

pytestmark = pytest.mark.skip(
    reason="needs create_test_kernel (testing/kernel.py raises NotImplementedError)"
)


def test_retries_an_attempt_that_published_nothing_in_the_same_run_and_says_so_message() -> None:
    """retries an attempt that published nothing in the same run, and says so ($message)"""


def test_gives_up_a_run_whose_attempt_published_output_and_its_replacement_counts_on() -> None:
    """gives up a run whose attempt published output, and its replacement counts on"""


def test_records_what_an_empty_answer_it_reissued_spent_beside_the_kept_answer_s_usage() -> None:
    """records what an empty answer it reissued spent, beside the kept answer's usage"""


def test_records_what_an_empty_answer_that_published_reasoning_spent_on_the_run_it_gave_up() -> (
    None
):
    """records what an empty answer that published reasoning spent on the run it gave up"""


def test_fails_the_run_with_what_the_answer_it_discarded_spent() -> None:
    """fails the run with what the answer it discarded spent"""


def test_stops_before_requesting_a_replacement_run_when_steering_arrived_during_a_failed_tool() -> (
    None
):
    """stops before requesting a replacement run when steering arrived during a failed tool-input
    attempt
    """


def test_tags_the_turn_s_run_with_what_its_model_call_spent_through_the_sink_it_s_given() -> None:
    """tags the turn's run with what its model call spent, through the sink it's given"""


def test_tags_the_turn_s_run_with_what_a_discarded_failing_answer_spent() -> None:
    """tags the turn's run with what a discarded failing answer spent"""


def test_keeps_early_inline_call_usage_attributes_when_cancelled_after_a_prior_retried_attemp() -> (
    None
):
    """keeps early inline-call usage attributes when cancelled after a prior retried attempt"""


def test_skips_usage_attributes_when_a_later_step_in_the_same_turn_fails_without_spending_tok() -> (
    None
):
    """skips usage attributes when a later step in the same turn fails without spending tokens"""


def test_keeps_the_person_s_message_in_history() -> None:
    """keeps the person's message in history"""


def test_strips_history_images_once_on_a_rejection_so_later_turns_don_t_resend_them() -> None:
    """strips history images once on a rejection so later turns don't resend them"""


def test_applies_agentsessionruntimeoverrideskey_reasoning_over_reference_agent_reasoning_whi() -> (
    None
):
    """applies AgentSessionRuntimeOverridesKey.reasoning over reference/agent reasoning while
    letting length-truncation recovery lower it
    """
