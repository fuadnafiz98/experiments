"""Port of ``execution/model-port/prompt-cache.test.ts``."""

import copy
from typing import Any

from eve_python.execution.model_port.model_profile import AnthropicCache
from eve_python.execution.model_port.prompt_cache import (
    apply_conversation_cache_control,
    apply_last_tool_cache_breakpoint,
    apply_system_cache_breakpoint,
    merge_gateway_auto_caching,
    omit_gateway_auto_caching,
    omit_prompt_caching,
)

five_minutes = AnthropicCache("5m")
empty_schema = {"type": "object"}
marker = {
    "anthropic": {"cacheControl": {"type": "ephemeral"}},
    "bedrock": {"cachePoint": {"type": "default"}},
}


def test_carry_the_ttl_on_every_breakpoint_in_both_provider_namespaces() -> None:
    one_hour = AnthropicCache("1h")
    hour_marker = {
        "anthropic": {"cacheControl": {"type": "ephemeral", "ttl": "1h"}},
        "bedrock": {"cachePoint": {"type": "default", "ttl": "1h"}},
    }
    tools = apply_last_tool_cache_breakpoint(
        {"only": {"description": "one", "inputSchema": empty_schema}}, one_hour
    )
    system = apply_system_cache_breakpoint([{"role": "system", "content": "rules"}], one_hour)
    messages = apply_conversation_cache_control(
        [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "yo"},
            {"role": "user", "content": "hi2"},
        ],
        one_hour,
    )
    assert tools["only"]["providerOptions"] == hour_marker
    assert system[0]["providerOptions"] == hour_marker
    assert [m.get("providerOptions") for m in messages] == [None, hour_marker, hour_marker]


def test_creates_a_fresh_gateway_block_when_base_is_undefined() -> None:
    assert merge_gateway_auto_caching(None, "openai") == {"gateway": {"caching": "auto"}}


def test_creates_a_fresh_gateway_block_when_base_has_no_gateway_key() -> None:
    assert merge_gateway_auto_caching({"someOtherProvider": {"foo": "bar"}}, "openai") == {
        "someOtherProvider": {"foo": "bar"},
        "gateway": {"caching": "auto"},
    }


def test_preserves_existing_gateway_order_and_adds_caching() -> None:
    assert merge_gateway_auto_caching(
        {"gateway": {"order": ["anthropic", "bedrock"]}}, "openai"
    ) == {"gateway": {"order": ["anthropic", "bedrock"], "caching": "auto"}}


def test_respects_an_explicit_author_override_of_gateway_caching() -> None:
    assert merge_gateway_auto_caching({"gateway": {"caching": False}}, "anthropic") == {
        "gateway": {"caching": False}
    }


def test_anchors_a_breakpoint_on_the_system_prompt_for_anthropic_models() -> None:
    assert merge_gateway_auto_caching(None, "anthropic") == {
        "gateway": {"caching": "auto", "cacheAnchorMessageIndex": 0}
    }


def test_keeps_an_authors_own_anchor_index() -> None:
    assert merge_gateway_auto_caching({"gateway": {"cacheAnchorMessageIndex": 2}}, "anthropic") == {
        "gateway": {"caching": "auto", "cacheAnchorMessageIndex": 2}
    }


def test_merge_does_not_mutate_the_input_object() -> None:
    base = {"gateway": {"order": ["anthropic", "bedrock"]}}
    snapshot = copy.deepcopy(base)
    merge_gateway_auto_caching(base, "anthropic")
    assert base == snapshot


def test_drops_an_authored_automatic_caching_and_keeps_the_other_gateway_options() -> None:
    assert omit_gateway_auto_caching(
        {"gateway": {"caching": "auto", "order": ["anthropic"]}, "other": 1}
    ) == {"gateway": {"order": ["anthropic"]}, "other": 1}


def test_keeps_a_caching_value_other_than_auto() -> None:
    assert omit_gateway_auto_caching({"gateway": {"caching": False}}) == {
        "gateway": {"caching": False}
    }


def test_passes_options_without_a_gateway_block_through() -> None:
    assert omit_gateway_auto_caching({"anthropic": {"thinking": True}}) == {
        "anthropic": {"thinking": True}
    }


def test_omit_does_not_mutate_the_input_object() -> None:
    base = {"gateway": {"caching": "auto"}}
    omit_gateway_auto_caching(base)
    assert base == {"gateway": {"caching": "auto"}}


def test_strips_inherited_prompt_caching_keys_across_providers_while_preserving_other_options() -> (
    None
):
    input: dict[str, Any] = {
        "anthropic": {
            "cacheControl": {"type": "ephemeral", "ttl": "1h"},
            "cache_control": {"type": "ephemeral"},
            "thinking": {"type": "adaptive"},
        },
        "azure": {
            "promptCacheKey": "azure-key",
            "promptCacheOptions": {"mode": "explicit", "ttl": "30m"},
            "promptCacheRetention": "24h",
            "store": False,
        },
        "bedrock": {"cachePoint": {"type": "default"}, "reasoningConfig": {"type": "enabled"}},
        "custom": {"foo": "bar"},
        "gateway": {
            "cacheAnchorMessageIndex": 0,
            "cacheTtl": "1h",
            "cache_ttl": "1h",
            "caching": "auto",
            "order": ["anthropic"],
        },
        "google": {"cachedContent": "cachedContents/session", "structuredOutputs": True},
        "googleVertex": {
            "cacheControl": {"type": "ephemeral"},
            "cachedContent": "cachedContents/vertex",
            "labels": {"env": "prod"},
        },
        "openai": {
            "promptCacheKey": "authored",
            "promptCacheOptions": {"mode": "explicit", "ttl": "30m"},
            "promptCacheRetention": "24h",
            "store": False,
        },
        "vertex": {
            "cache_control": {"type": "ephemeral"},
            "cachedContent": "cachedContents/vertex-legacy",
            "structuredOutputs": True,
        },
    }
    snapshot = copy.deepcopy(input)
    assert omit_prompt_caching(input) == {
        "anthropic": {"thinking": {"type": "adaptive"}},
        "azure": {"store": False},
        "bedrock": {"reasoningConfig": {"type": "enabled"}},
        "custom": {"foo": "bar"},
        "gateway": {"order": ["anthropic"]},
        "google": {"structuredOutputs": True},
        "googleVertex": {"labels": {"env": "prod"}},
        "openai": {"store": False},
        "vertex": {"structuredOutputs": True},
    }
    assert input == snapshot


def test_drops_emptied_provider_namespaces_and_returns_undefined_when_only_caching_remains() -> (
    None
):
    assert (
        omit_prompt_caching(
            {
                "anthropic": {"cacheControl": {"type": "ephemeral"}},
                "gateway": {"cacheAnchorMessageIndex": 0, "caching": "auto"},
                "openai": {"promptCacheKey": "k", "promptCacheRetention": "24h"},
            }
        )
        is None
    )
    assert omit_prompt_caching(None) is None


def test_keeps_explicit_non_auto_gateway_caching_settings() -> None:
    assert omit_prompt_caching({"gateway": {"caching": False}}) == {"gateway": {"caching": False}}


def test_is_a_no_op_for_an_empty_tool_set() -> None:
    assert apply_last_tool_cache_breakpoint({}, five_minutes) == {}


def test_attaches_the_marker_only_to_the_last_tool() -> None:
    tools = {
        "alpha": {"description": "first", "inputSchema": empty_schema},
        "beta": {"description": "second", "inputSchema": empty_schema},
        "gamma": {"description": "third", "inputSchema": empty_schema},
    }
    result = apply_last_tool_cache_breakpoint(tools, five_minutes)
    assert result["alpha"] == {"description": "first", "inputSchema": empty_schema}
    assert result["beta"] == {"description": "second", "inputSchema": empty_schema}
    assert result["gamma"] == {
        "description": "third",
        "inputSchema": empty_schema,
        "providerOptions": {**marker},
    }


def test_merges_existing_provider_options_on_the_last_tool() -> None:
    tools = {
        "only": {
            "description": "one",
            "inputSchema": empty_schema,
            "providerOptions": {"anthropic": {"other": 1}, "openai": {"something": 2}},
        }
    }
    result = apply_last_tool_cache_breakpoint(tools, five_minutes)
    assert result["only"]["providerOptions"] == {**marker, "openai": {"something": 2}}


def test_does_not_mutate_the_input_tool_set_or_its_tools() -> None:
    tools = {
        "one": {"description": "first", "inputSchema": empty_schema},
        "two": {"description": "second", "inputSchema": empty_schema},
    }
    snapshot = {"one": {**tools["one"]}, "two": {**tools["two"]}}
    apply_last_tool_cache_breakpoint(tools, five_minutes)
    assert tools == snapshot


def test_returns_a_fresh_empty_array_for_empty_input() -> None:
    input: list[Any] = []
    out = apply_conversation_cache_control(input, five_minutes)
    assert out == []
    assert out is not input


def test_marks_a_sole_user_message() -> None:
    out = apply_conversation_cache_control([{"role": "user", "content": "hi"}], five_minutes)
    assert out[0] == {"role": "user", "content": "hi", "providerOptions": {**marker}}


def test_marks_the_last_message_and_the_most_recent_assistant_before_it() -> None:
    out = apply_conversation_cache_control(
        [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "yo"},
            {"role": "user", "content": "hi2"},
            {"role": "assistant", "content": "yo2"},
        ],
        five_minutes,
    )
    assert out[0] == {"role": "user", "content": "hi"}
    assert out[1] == {"role": "assistant", "content": "yo", "providerOptions": {**marker}}
    assert out[2] == {"role": "user", "content": "hi2"}
    assert out[3] == {"role": "assistant", "content": "yo2", "providerOptions": {**marker}}


def test_marks_a_trailing_tool_result_message_so_fresh_tool_results_enter_the_cache() -> None:
    messages: list[Any] = [
        {"role": "user", "content": "do the thing"},
        {
            "role": "assistant",
            "content": [{"type": "tool-call", "toolCallId": "1", "toolName": "t", "input": {}}],
        },
        {
            "role": "tool",
            "content": [
                {
                    "type": "tool-result",
                    "toolCallId": "1",
                    "toolName": "t",
                    "output": {"type": "text", "value": "done"},
                }
            ],
        },
    ]
    out = apply_conversation_cache_control(messages, five_minutes)
    assert out[2]["providerOptions"] == {**marker}
    assert out[1]["providerOptions"] == {**marker}
    assert out[0] == messages[0]


def test_preserves_existing_provider_options_on_marked_messages() -> None:
    out = apply_conversation_cache_control(
        [
            {
                "role": "user",
                "content": "hi",
                "providerOptions": {"openai": {"someKey": "someValue"}},
            }
        ],
        five_minutes,
    )
    assert out[0]["providerOptions"] == {"openai": {"someKey": "someValue"}, **marker}


def test_does_not_mutate_the_input_array_or_the_input_message_objects() -> None:
    messages: list[Any] = [
        {"role": "user", "content": "hi"},
        {"role": "assistant", "content": "yo"},
    ]
    snapshot = [{**m} for m in messages]
    original_ref0, original_ref1 = messages[0], messages[1]
    out = apply_conversation_cache_control(messages, five_minutes)
    assert messages == snapshot
    assert messages[0] is original_ref0
    assert messages[1] is original_ref1
    assert out is not messages
    assert out[0] is original_ref0
    assert out[1] is not original_ref1


def test_skips_reasoning_only_assistant_messages_when_placing_the_assistant_cache_breakpoint() -> (
    None
):
    out = apply_conversation_cache_control(
        [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "earlier reply"},
            {"role": "assistant", "content": [{"type": "reasoning", "text": "thinking only"}]},
            {"role": "user", "content": "follow up"},
        ],
        five_minutes,
    )
    assert out[1]["providerOptions"] == marker
    assert out[2].get("providerOptions") is None
    assert out[3]["providerOptions"] == marker


def test_skips_a_trailing_reasoning_only_or_empty_text_assistant_message() -> None:
    out = apply_conversation_cache_control(
        [
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "earlier reply"},
            {
                "role": "assistant",
                "content": [
                    {"type": "reasoning", "text": "thinking only"},
                    {"type": "text", "text": ""},
                ],
            },
        ],
        five_minutes,
    )
    assert out[1]["providerOptions"] == marker
    assert out[2].get("providerOptions") is None


def test_skips_trailing_provider_tools_when_placing_the_last_tool_cache_breakpoint() -> None:
    tools = apply_last_tool_cache_breakpoint(
        {
            "read_file": {"description": "read", "inputSchema": empty_schema},
            "web_search": {
                "type": "provider",
                "id": "anthropic.web_search",
                "args": {},
                "inputSchema": {"type": "object"},
                "isProviderExecuted": True,
            },
        },
        five_minutes,
    )
    assert tools["read_file"]["providerOptions"] == marker
    assert tools["web_search"].get("providerOptions") is None
