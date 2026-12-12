"""Port of ``execution/model-port/tool-history-repair.integration.test.ts``: skipped.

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


def test_repairs_seeded_history_across_followups_s() -> None:
    """repairs seeded history across followups: %s"""


def test_closes_a_gateway_executed_call_that_never_got_a_result_before_the_next_user_message() -> (
    None
):
    """closes a gateway-executed call that never got a result before the next user message"""


def test_leaves_s_history_untouched() -> None:
    """leaves %s history untouched"""


def test_closes_a_dangling_provider_call_without_local_siblings_unless_the_request_still_awai() -> (
    None
):
    """closes a dangling provider call without local siblings unless the request still awaits it"""


def test_closes_a_dangling_provider_call_across_split_assistant_messages_without_splicing_bet() -> (
    None
):
    """closes a dangling provider call across split assistant messages without splicing between
    them
    """
