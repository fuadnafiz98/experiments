"""Port of ``execution/model-port/call/tool-prewarm.integration.test.ts``: skipped.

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


def test_opens_the_sandbox_once_on_tool_input_start_for_framework_sandbox_tools_across_parall() -> (
    None
):
    """opens the sandbox once on tool-input-start for framework sandbox tools across parallel
    calls
    """


def test_prewarms_sandbox_and_coalesces_in_flight_token_fetches_on_tool_input_start() -> None:
    """prewarms sandbox and coalesces in-flight token fetches on tool-input-start"""


def test_prewarms_mcp_connections_from_eve_tool_name_deltas_before_input_finishes_and_dedupli() -> (
    None
):
    """prewarms MCP connections from eve__tool name deltas before input finishes and deduplicates
    per connection
    """


def test_skips_speculative_token_prewarm_on_guard_alone_and_swallows_prewarm_errors() -> None:
    """skips speculative token prewarm on $guard alone and swallows prewarm errors"""


def test_skips_prewarm_when_the_stream_is_already_aborted() -> None:
    """skips prewarm when the stream is already aborted"""
