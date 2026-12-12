"""Port of ``execution/compaction/engine.test.ts``.

``png_bytes`` builds a PNG header with the given size, as eve's media fixture does. The cases
with sandbox refs are skipped: ``encodeSandboxRef`` is not ported (sandbox is a later roadmap
item).
"""

import base64
import math
import struct
import zlib
from typing import Any

import pytest

from eve_python.execution.compaction.engine import (
    estimate_ratio,
    get_input_token_count,
    with_prompt_measurement,
    without_prompt_measurement,
)
from eve_python.execution.model_port.token_estimate import estimate_tokens
from eve_python.testing.compaction_trigger import should_compact

config: dict[str, Any] = {"threshold": 100}


def png_bytes(width: int, height: int, size: int) -> bytes:
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    chunk = struct.pack(">I", len(ihdr)) + b"IHDR" + ihdr
    chunk += struct.pack(">I", zlib.crc32(b"IHDR" + ihdr) & 0xFFFFFFFF)
    head = b"\x89PNG\r\n\x1a\n" + chunk
    return head + b"\x00" * max(0, size - len(head))


def tool_file_message(data: Any, media_type: str = "image/png") -> dict[str, Any]:
    return {
        "content": [
            {
                "output": {
                    "type": "content",
                    "value": [{"data": data, "mediaType": media_type, "type": "file"}],
                },
                "toolCallId": "call-image",
                "toolName": "render",
                "type": "tool-result",
            }
        ],
        "role": "tool",
    }


def tool_result(value: Any) -> dict[str, Any]:
    return {
        "content": [
            {
                "output": {"type": "json", "value": value},
                "toolCallId": "call-1",
                "toolName": "search",
                "type": "tool-result",
            }
        ],
        "role": "tool",
    }


# estimateTokens


def test_estimates_based_on_serialized_character_length() -> None:
    messages = [{"content": "a" * 400, "role": "user"}]
    assert estimate_tokens(messages) >= 100
    assert estimate_tokens(messages) < 120


def test_treats_structured_payloads_as_denser_than_plain_text_of_similar_size() -> None:
    text = "a" * 400
    assert estimate_tokens([tool_result({"value": text})]) > estimate_tokens(
        [{"content": text, "role": "user"}]
    )


def test_counts_structured_tool_result_payloads_when_they_grow() -> None:
    small = [tool_result({"value": "a"})]
    large = [tool_result({"value": "a" * 400})]
    assert estimate_tokens(large) > estimate_tokens(small)


def test_counts_all_content_parts_including_reasoning() -> None:
    base = [
        {
            "content": [
                {
                    "input": {"query": "debug logs"},
                    "toolCallId": "call-1",
                    "toolName": "search",
                    "type": "tool-call",
                }
            ],
            "role": "assistant",
        }
    ]
    with_reasoning = [
        *base,
        {"content": [{"text": "chain of thought", "type": "reasoning"}], "role": "assistant"},
    ]
    assert estimate_tokens(base) > 0
    assert estimate_tokens(with_reasoning) > estimate_tokens(base)


def test_counts_an_inline_image_by_its_pixel_patches_instead_of_its_base64_length() -> None:
    data = base64.b64encode(png_bytes(1000, 1000, 300_000)).decode()
    estimate = estimate_tokens([tool_file_message({"data": data, "type": "data"})])
    assert estimate > 1296
    assert estimate < 1296 + 100


@pytest.mark.skip(reason="encodeSandboxRef is not ported (sandbox is a later roadmap item)")
def test_counts_a_staged_image_from_its_ref_metadata_without_the_bytes() -> None:
    pass


@pytest.mark.skip(reason="encodeSandboxRef is not ported (sandbox is a later roadmap item)")
def test_counts_an_inbound_attachment_that_renders_as_a_path_reference_as_text() -> None:
    pass


# getInputTokenCount


def test_does_not_count_tool_result_image_bytes_as_text_before_provider_usage_arrives() -> None:
    page = base64.b64encode(png_bytes(1000, 1000, 240_000)).decode()
    prompt = [{"content": "Read both scanned pages.", "role": "user"}]
    messages = [
        *prompt,
        tool_file_message({"data": page, "type": "data"}),
        tool_file_message({"data": page, "type": "data"}),
    ]
    result = get_input_token_count(
        messages, {"lastKnownInputTokens": 43_895, "lastKnownPromptMessageCount": len(prompt)}
    )
    assert result > 43_895 + 2 * 1296
    assert result < 43_895 + 2 * 1296 + 200


def test_prefers_the_last_known_exact_token_count_when_available() -> None:
    messages = [{"content": "a" * 400, "role": "user"}]
    result = get_input_token_count(
        messages, {**config, "lastKnownInputTokens": 42, "lastKnownPromptMessageCount": 1}
    )
    assert result == 42


def test_adds_appended_message_estimates_on_top_of_the_last_exact_prompt_count() -> None:
    messages = [
        {"content": "a" * 400, "role": "user"},
        {"content": "b" * 80, "role": "assistant"},
    ]
    result = get_input_token_count(
        messages, {**config, "lastKnownInputTokens": 42, "lastKnownPromptMessageCount": 1}
    )
    assert 42 + 20 < result < 42 + 40


def test_counts_only_positive_envelope_growth_above_the_previous_provider_usage() -> None:
    messages = [{"role": "user", "content": "unchanged"}]
    measured = {**config, "lastKnownInputTokens": 8_000, "lastKnownPromptMessageCount": 1}
    stable = get_input_token_count(messages, measured, 3_000, 3_000)
    assert stable == 8_000
    assert get_input_token_count(messages, measured, 5_000, 3_000) == stable + 2_000
    assert get_input_token_count(messages, measured, 1_000, 3_000) == stable


def test_includes_the_full_envelope_when_provider_usage_cannot_describe_the_history() -> None:
    messages = [{"role": "user", "content": "replacement"}]
    assert get_input_token_count(messages, config, 3_000) == estimate_tokens(messages) + 3_000
    assert (
        get_input_token_count(
            messages,
            {**config, "lastKnownInputTokens": 8_000, "lastKnownPromptMessageCount": 5},
            3_000,
        )
        == estimate_tokens(messages) + 3_000
    )


def test_scales_appended_message_estimates_by_calibrated_estimate_ratio_capped_at_1_6() -> None:
    messages = [
        {"role": "user", "content": "initial"},
        {"role": "assistant", "content": "x" * 400},
    ]
    appended_tokens = estimate_tokens([messages[1]])
    scaled = get_input_token_count(
        messages,
        {
            **config,
            "estimateRatio": 1.5,
            "lastKnownInputTokens": 10_000,
            "lastKnownPromptMessageCount": 1,
        },
    )
    assert scaled == 10_000 + math.ceil(appended_tokens * 1.5)
    capped = get_input_token_count(
        messages,
        {
            **config,
            "estimateRatio": 15,
            "lastKnownInputTokens": 8_000,
            "lastKnownPromptMessageCount": 1,
        },
    )
    assert capped == 8_000 + math.ceil(appended_tokens * 1.6)


def test_does_not_prematurely_compact_when_synthetic_usage_inflates_estimate_ratio() -> None:
    messages = [
        {"role": "user", "content": f"Seed 0: {'Preserve this repository evidence. ' * 40}"},
        {"role": "assistant", "content": "Seed evidence recorded. " * 64},
        {"role": "user", "content": f"Seed 1: {'Preserve this repository evidence. ' * 40}"},
    ]
    measured = with_prompt_measurement(
        {},
        {
            "inputTokens": 8_000,
            "modelId": "mock",
            "promptMessageCount": 1,
            "promptMessages": [messages[0]],
            "requestEnvelopeTokens": 200,
        },
    )
    assert measured["estimateRatio"] > 10
    assert (
        should_compact(
            messages,
            {**config, **measured, "threshold": 10_000},
            200,
            measured["requestEnvelopeTokens"],
        )
        is False
    )


# a provider's encrypted compaction item


def item(encrypted_content: str) -> dict[str, Any]:
    return {
        "content": [
            {
                "kind": "openai.compaction",
                "providerOptions": {
                    "openai": {"encryptedContent": encrypted_content, "itemId": "cmp_1"}
                },
                "type": "custom",
            }
        ],
        "role": "assistant",
    }


tail = {"content": "next question", "role": "user"}


def test_encrypted_compaction_item_is_not_counted_as_prompt_text() -> None:
    large = "A" * 400_000
    assert estimate_tokens([item(large), tail]) == estimate_tokens([item("x"), tail])
    assert estimate_tokens([item(large), tail]) < 200


def test_encrypted_compaction_item_keeps_its_other_fields_in_the_estimate() -> None:
    assert estimate_tokens([item("x"), tail]) > estimate_tokens([tail])


def test_encrypted_compaction_item_does_not_make_a_compacted_history_due_again() -> None:
    assert should_compact([item("A" * 400_000), tail], {**config, "threshold": 1_000}) is False


# shouldCompact


def test_returns_false_when_under_threshold() -> None:
    assert should_compact(
        [{"content": "short", "role": "user"}], {**config, "threshold": 1_000}
    ) is (False)


def test_returns_true_when_over_threshold() -> None:
    assert should_compact([{"content": "a" * 500, "role": "user"}], config) is True


def test_does_not_compact_an_empty_history_based_on_prompt_overhead_alone() -> None:
    assert should_compact([], {**config, "threshold": 0}) is False


def test_compacts_when_a_large_cjk_tool_result_pushes_a_measured_prompt_over_threshold() -> None:
    prompt = [{"content": "Summarize the attached Chinese report.", "role": "user"}]
    report = {
        "content": [
            {
                "output": {
                    "type": "text",
                    "value": "大型语言模型在长上下文任务中的表现取决于其对检索证据的整合能力。"
                    * 1_250,
                },
                "toolCallId": "call-1",
                "toolName": "read_document",
                "type": "tool-result",
            }
        ],
        "role": "tool",
    }
    assert (
        should_compact(
            [*prompt, report],
            {
                "lastKnownInputTokens": 165_000,
                "lastKnownPromptMessageCount": len(prompt),
                "threshold": 180_000,
            },
        )
        is True
    )


# compaction state: prompt measurement


def test_sets_the_estimate_ratio_from_the_providers_count_over_the_estimate() -> None:
    prompt_messages = [{"role": "user", "content": "x" * 4_000}]
    envelope = 100_000
    next = with_prompt_measurement(
        {},
        {
            "inputTokens": 186_000,
            "modelId": "model-a",
            "promptMessageCount": 10,
            "promptMessages": prompt_messages,
            "requestEnvelopeTokens": envelope,
        },
    )
    assert next["estimateRatio"] == pytest.approx(
        186_000 / (estimate_tokens(prompt_messages) + envelope), abs=1e-6
    )
    assert next["requestEnvelopeTokens"] == envelope
    assert next["lastKnownInputTokens"] == 186_000
    assert next["lastKnownPromptMessageCount"] == 10


def test_keeps_the_previous_ratio_when_the_measurement_has_no_estimate() -> None:
    next = with_prompt_measurement(
        {"estimateRatio": 1.2},
        {"inputTokens": 186_000, "modelId": "model-a", "promptMessageCount": 10},
    )
    assert next["estimateRatio"] == 1.2


def test_uses_1_6_until_a_call_is_measured() -> None:
    assert estimate_ratio({}) == 1.6
    assert estimate_ratio({"estimateRatio": 1.3}) == 1.3


def test_keeps_the_ratio_and_the_recent_rewrite_mark_when_the_measurement_is_dropped() -> None:
    next = without_prompt_measurement(
        {
            "estimateRatio": 1.3,
            "lastKnownInputTokens": 186_000,
            "lastKnownPromptMessageCount": 10,
            "recentRewrite": True,
        }
    )
    assert next == {"estimateRatio": 1.3, "recentRewrite": True}


def test_keeps_the_recent_rewrite_mark_through_the_first_measurement_after_a_rewrite() -> None:
    rewritten = without_prompt_measurement(
        {
            "estimateRatio": 1.3,
            "lastKnownInputTokens": 186_000,
            "lastKnownPromptMessageCount": 40,
            "recentRewrite": True,
        }
    )
    measurement: dict[str, Any] = {
        "inputTokens": 130_000,
        "modelId": "model-a",
        "promptMessageCount": 6,
        "promptMessages": [],
        "requestEnvelopeTokens": 100_000,
    }
    first = with_prompt_measurement(rewritten, measurement)
    assert first.get("recentRewrite") is True
    second = with_prompt_measurement(first, {**measurement, "promptMessageCount": 8})
    assert "recentRewrite" not in second
    assert second["estimateRatio"] == pytest.approx(1.3, abs=1e-3)


def test_drops_the_recent_rewrite_mark_when_the_first_call_reports_no_input_tokens() -> None:
    state: Any = without_prompt_measurement({"estimateRatio": 1.3, "recentRewrite": True})
    for _ in range(6):
        state = with_prompt_measurement(state, {"modelId": "model-a"})
    assert "recentRewrite" not in state
    assert state["estimateRatio"] == 1.3
