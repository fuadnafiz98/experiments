"""Port of ``execution/model-port/call/dead-session-stream.integration.test.ts``: skipped.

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


def test_rethrows_when_a_model_call_s_first_content_write_fails_without_retrying_it() -> None:
    """rethrows when a model call's first content write fails, without retrying it"""


def test_rethrows_when_the_recovery_call_after_an_empty_response_can_t_write() -> None:
    """rethrows when the recovery call after an empty response can't write"""


def test_rethrows_a_dead_stream_even_when_steering_cuts_the_call_during_the_write() -> None:
    """rethrows a dead stream even when steering cuts the call during the write"""


def test_rethrows_an_aborted_write_as_is_not_as_a_stalled_model_stream() -> None:
    """rethrows an aborted write as is, not as a stalled model stream"""


def test_rethrows_when_the_attempt_s_start_can_t_write_without_retrying_it() -> None:
    """rethrows when the attempt's start can't write, without retrying it"""


def test_rethrows_when_an_inline_call_s_s_can_t_write_without_settling_it_again() -> None:
    """rethrows when an inline call's %s can't write, without settling it again"""


def test_rethrows_when_a_compaction_s_start_can_t_write_without_failing_the_compaction() -> None:
    """rethrows when a compaction's start can't write, without failing the compaction"""
