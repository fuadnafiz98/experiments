"""Port of ``execution/model-port/call/eager-tool-execution.integration.test.ts``: skipped.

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


def test_runs_auto_approved_inline_tools_as_each_tool_call_arrives_before_the_stream_ends() -> None:
    """runs auto-approved inline tools as each tool-call arrives before the stream ends"""


def test_runs_promotestotask_tools_eagerly_while_deferring_endsturn_tools_and_preserving_resu() -> (
    None
):
    """runs promotesToTask tools eagerly while deferring endsTurn tools and preserving result
    order
    """


def test_respects_approval_policies_without_double_evaluating() -> None:
    """respects approval policies without double-evaluating"""


def test_hands_off_in_flight_streaming_eager_tools_cleanly_across_orderedemitter_close() -> None:
    """hands off in-flight streaming eager tools cleanly across orderedEmitter close"""


def test_retries_normally_when_the_model_stream_fails_before_any_eager_tool_starts() -> None:
    """retries normally when the model stream fails before any eager tool starts"""


def test_waits_out_in_flight_calls_on_mid_stream_error_appends_an_execution_retry_note_and_re() -> (
    None
):
    """waits out in-flight calls on mid-stream error, appends an execution.retry note, and
    retries without re-running them
    """


def test_blocks_retrying_a_failed_attempt_when_an_eager_call_returned_an_authorization_signal() -> (
    None
):
    """blocks retrying a failed attempt when an eager call returned an authorization signal"""


def test_cancels_in_flight_eager_calls_on_turn_cancellation_without_failure_events() -> None:
    """cancels in-flight eager calls on turn cancellation without failure events"""


def test_rethrows_sessionstreamwriteerror_from_eager_execution_without_retrying() -> None:
    """rethrows SessionStreamWriteError from eager execution without retrying"""


def test_does_not_hang_cancellation_when_an_eager_approval_policy_ignores_abortsignal() -> None:
    """does not hang cancellation when an eager approval policy ignores abortSignal"""


def test_aborts_slow_sibling_eager_calls_immediately_when_post_drain_publish_throws_sessionst() -> (
    None
):
    """aborts slow sibling eager calls immediately when post-drain publish throws
    SessionStreamWriteError
    """


def test_aborts_slow_sibling_eager_calls_immediately_when_a_start_checkpoint_fails() -> None:
    """aborts slow sibling eager calls immediately when a start checkpoint fails"""


def test_cancels_an_eagerly_promoted_task_on_mid_stream_error_notes_the_cancellation_and_retr() -> (
    None
):
    """cancels an eagerly promoted task on mid-stream error, notes the cancellation, and retries"""


def test_hands_off_a_promotestotask_tool_that_promotes_eagerly_during_normal_stream_completio() -> (
    None
):
    """hands off a promotesToTask tool that promotes eagerly during normal stream completion"""


def test_keeps_started_eager_results_and_skips_non_eager_or_truncated_calls_on_early_length_f() -> (
    None
):
    """keeps started eager results and skips non-eager or truncated calls on early length finish"""


def test_protects_a_hidden_eager_tool_call_from_mid_stream_steering_once_execution_starts() -> None:
    """protects a hidden eager tool call from mid-stream steering once execution starts"""


def test_keeps_inline_tool_execution_post_stream_by_default_when_eagertoolexecution_is_omitte() -> (
    None
):
    """keeps inline tool execution post-stream by default when eagerToolExecution is omitted"""


def test_orders_eager_tool_usage_recorded_after_call_requested_and_settles_cancelled_promoted() -> (
    None
):
    """orders eager tool usage.recorded after call.requested and settles cancelled promoted tasks
    on early length finish
    """
