"""Port of ``execution/model-port/call/request.test.ts``."""

from dataclasses import replace
from typing import Any

from eve_python.execution.model_port.call.request import model_instructions, with_trailing_user_note
from eve_python.execution.model_port.model_profile import AnthropicCache, ModelProfile
from eve_python.harness.messages import CONTINUATION_MESSAGE, create_framework_user_message

_base = ModelProfile(
    anthropic_cache=None,
    files_outside_tool_results=False,
    gateway=False,
    google_search_drops_tools=False,
    native_compaction=None,
    rejects_assistant_final_prompt=False,
    provider="openai",
)
other = _base
gateway_auto = replace(_base, gateway=True, provider="anthropic")


def direct(ttl: str) -> ModelProfile:
    return replace(_base, anthropic_cache=AnthropicCache(ttl), provider="anthropic")


def marker(ttl: str) -> dict[str, Any]:
    extra = {"ttl": ttl} if ttl == "1h" else {}
    return {
        "anthropic": {"cacheControl": {"type": "ephemeral", **extra}},
        "bedrock": {"cachePoint": {"type": "default", **extra}},
    }


def test_sends_a_lone_string_as_it_is_without_a_cache_profile() -> None:
    assert model_instructions(instructions="rules", profile=other) == "rules"


def test_puts_the_1_hour_breakpoint_on_a_lone_string() -> None:
    assert model_instructions(instructions="rules", profile=direct("1h")) == {
        "role": "system",
        "content": "rules",
        "providerOptions": marker("1h"),
    }


def test_puts_the_5_minute_breakpoint_on_a_lone_string_for_a_direct_5_minute_profile() -> None:
    assert model_instructions(instructions="rules", profile=direct("5m")) == {
        "role": "system",
        "content": "rules",
        "providerOptions": marker("5m"),
    }


def test_marks_the_base_alone_and_sends_the_own_parts_after_it_unmarked() -> None:
    assert model_instructions(
        instructions=["base", "", "own a", "own b"], profile=direct("1h")
    ) == [
        {"role": "system", "content": "base", "providerOptions": marker("1h")},
        {"role": "system", "content": "own a\n\nown b"},
    ]


def test_gives_sessions_with_different_own_parts_the_same_marked_base_message() -> None:
    first = model_instructions(instructions=["base", "channel a"], profile=direct("5m"))
    second = model_instructions(instructions=["base", "user b", "tasks"], profile=direct("5m"))
    assert first[0] == second[0]
    assert first[1] != second[1]


def test_appends_a_retrys_note_after_the_own_parts_following_the_marked_base() -> None:
    assert model_instructions(
        instructions=["base", "own"], profile=direct("1h"), extra_system_note="note"
    ) == [
        {"role": "system", "content": "base", "providerOptions": marker("1h")},
        {"role": "system", "content": "own\n\nnote"},
    ]


def test_sends_a_note_without_own_parts_as_the_second_message() -> None:
    assert model_instructions(
        instructions="base", profile=direct("1h"), extra_system_note="note"
    ) == [
        {"role": "system", "content": "base", "providerOptions": marker("1h")},
        {"role": "system", "content": "note"},
    ]


def test_sends_own_parts_without_a_base_as_one_unmarked_message() -> None:
    assert model_instructions(instructions=["", "own"], profile=direct("1h")) == {
        "role": "system",
        "content": "own",
    }


def test_appends_the_note_after_base_and_own_parts_so_the_cached_system_prefix_stays_stable() -> (
    None
):
    assert model_instructions(
        instructions=["base", "own"], profile=other, extra_system_note="note"
    ) == {
        "role": "system",
        "content": "base\n\nown\n\nnote",
    }


def test_sends_nothing_when_every_part_is_empty() -> None:
    assert model_instructions(instructions=[], profile=other) is None
    assert model_instructions(instructions=[""], profile=direct("1h")) is None


def test_splits_the_base_from_the_own_parts_on_gateways_automatic_caching_with_no_marker() -> None:
    assert model_instructions(instructions=["base", "own"], profile=gateway_auto) == [
        {"role": "system", "content": "base"},
        {"role": "system", "content": "own"},
    ]


def test_sends_a_lone_string_as_it_is_on_gateways_automatic_caching() -> None:
    assert model_instructions(instructions="rules", profile=gateway_auto) == "rules"


def test_keeps_one_message_for_a_gateway_model_of_another_vendor() -> None:
    assert model_instructions(
        instructions=["base", "own"], profile=replace(_base, gateway=True, provider="openai")
    ) == {"role": "system", "content": "base\n\nown"}


assistant_tail: list[Any] = [
    {"role": "user", "content": "Proceed"},
    {"role": "assistant", "content": "Working on it"},
]


def test_appends_a_transient_continuation_when_a_profile_rejects_assistant_final_prompts() -> None:
    result = with_trailing_user_note(
        assistant_tail, None, replace(_base, rejects_assistant_final_prompt=True)
    )
    assert result == [
        *assistant_tail,
        create_framework_user_message("execution.continuation", CONTINUATION_MESSAGE),
    ]
    assert len(assistant_tail) == 2


def test_leaves_assistant_final_prompts_unchanged_when_the_profile_allows_them() -> None:
    assert with_trailing_user_note(assistant_tail, None, _base) == assistant_tail


def test_prefers_an_explicit_retry_note_over_a_synthetic_continuation() -> None:
    assert with_trailing_user_note(
        assistant_tail, "Retry once", replace(_base, rejects_assistant_final_prompt=True)
    ) == [*assistant_tail, create_framework_user_message("execution.retry", "Retry once")]


def test_does_not_append_a_continuation_when_the_prompt_already_ends_on_a_user_message() -> None:
    user_tail: list[Any] = [{"role": "user", "content": "Hello"}]
    assert (
        with_trailing_user_note(
            user_tail, None, replace(_base, rejects_assistant_final_prompt=True)
        )
        == user_tail
    )
