"""Port of ``execution/model-port/call/recovery.test.ts``."""

from eve_python.execution.model_port.call.recovery import resolve_max_output_tokens


def test_clamps_output_tokens_to_available_context_window_headroom_and_lower_default_targets() -> (
    None
):
    assert resolve_max_output_tokens(200_000, 10_000) == 32_768
    assert resolve_max_output_tokens(200_000, 197_000) == 3_000
    assert resolve_max_output_tokens(8_192, 6_000, default_target=8_192) == 2_192
    assert resolve_max_output_tokens(128_000, 10_000, 16_384, 8_192) == 8_192
    assert resolve_max_output_tokens(128_000, 10_000, 4_096, 8_192) == 4_096
    assert resolve_max_output_tokens(128_000, 10_000, None) is None
