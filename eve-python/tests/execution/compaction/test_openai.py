"""Port of ``execution/compaction/openai.test.ts``.

The ``prepare``, ``withoutOpenAICompaction``, warning and trigger cases run. The cases that
compact (``openaiNativeCompaction.compact`` and ``keepRecord``) are skipped: compaction is
roadmap 3.4 in docs/plan.md. The model in the warning case is a placeholder id.
"""

from typing import Any

import pytest

from eve_python.execution.compaction.openai import (
    OPENAI_NATIVE_COMPACTION,
    openai_unreadable_warning,
    without_openai_compaction,
)

record: dict[str, Any] = {
    "content": [
        {
            "kind": "openai.compaction",
            "providerOptions": {
                "openai": {"encryptedContent": "STATE", "itemId": "cmp_1", "type": "compaction"}
            },
            "type": "custom",
        }
    ],
    "role": "assistant",
}
ask: dict[str, Any] = {"content": "Ask", "kind": "user", "role": "user"}
tool_call: dict[str, Any] = {
    "content": [{"input": {}, "toolCallId": "call_1", "toolName": "lookup", "type": "tool-call"}],
    "role": "assistant",
}
tool_result: dict[str, Any] = {
    "content": [
        {
            "output": {"type": "text", "value": "ok"},
            "toolCallId": "call_1",
            "toolName": "lookup",
            "type": "tool-result",
        }
    ],
    "role": "tool",
}


def prepare(messages: list[Any], provider_options: Any = None, gateway: bool = False) -> Any:
    return OPENAI_NATIVE_COMPACTION.prepare(
        gateway=gateway, messages=messages, provider_options=provider_options
    )


def test_adds_one_fixed_user_message_after_the_last_record_when_none_follows_it() -> None:
    wire = prepare([record, tool_call, tool_result])["messages"]
    assert wire == [record, {"content": "Continue.", "role": "user"}, tool_call, tool_result]


def test_keeps_the_same_prefix_across_later_tool_steps() -> None:
    first = prepare([record, tool_call, tool_result])["messages"]
    second = prepare([record, tool_call, tool_result, tool_call, tool_result])["messages"]
    assert second[: len(first)] == first


def test_keeps_the_same_prefix_when_a_later_turns_user_message_joins_the_wire() -> None:
    loop = prepare([record, tool_call, tool_result])["messages"]
    next_turn = prepare([record, tool_call, tool_result, ask])["messages"]
    assert next_turn[: len(loop)] == loop


def test_leaves_a_wire_whose_record_is_followed_by_a_user_message_or_has_none_alone() -> None:
    with_user = [record, ask, tool_call, tool_result]
    no_record = [tool_call, tool_result]
    assert prepare(with_user)["messages"] == with_user
    assert prepare(no_record) == {"messages": no_record, "providerOptions": None}


def test_pins_the_gateway_to_openai_only_when_a_record_is_on_the_wire() -> None:
    messages = [record, ask]
    assert prepare(messages, None, True)["providerOptions"] == {"gateway": {"only": ["openai"]}}
    assert prepare(messages, None, False)["providerOptions"] is None
    assert prepare([ask], None, True)["providerOptions"] is None


def test_pins_the_gateway_to_openai_for_a_compaction_request_that_holds_no_record_yet() -> None:
    options = {"openai": {"compactionTrigger": True}}
    assert prepare([ask], options, True)["providerOptions"] == {
        **options,
        "gateway": {"only": ["openai"]},
    }
    with pytest.raises(Exception, match="excludes openai"):
        prepare([ask], {**options, "gateway": {"only": ["anthropic"]}}, True)


def test_refuses_a_record_when_the_agents_gateway_only_excludes_openai() -> None:
    with pytest.raises(Exception, match="excludes openai"):
        prepare([record, ask], {"gateway": {"only": ["anthropic"]}}, True)


def test_removes_the_record_and_any_message_it_empties() -> None:
    kept = {"content": [{"text": "Hi", "type": "text"}], "role": "assistant"}
    mixed = {**kept, "content": [*record["content"], *kept["content"]]}
    assert without_openai_compaction([record, ask, mixed]) == [ask, kept]


def test_warns_that_a_model_which_cannot_read_the_record_loses_it_only_when_held() -> None:
    model = {"modelId": "test-model", "provider": "anthropic"}
    warning = openai_unreadable_warning([record], model)
    assert warning is not None and "anthropic test-model cannot read" in warning
    assert openai_unreadable_warning([ask], model) is None


def test_is_true_only_for_the_compaction_trigger_option() -> None:
    assert OPENAI_NATIVE_COMPACTION.is_trigger({"openai": {"compactionTrigger": True}}) is True
    assert OPENAI_NATIVE_COMPACTION.is_trigger({"openai": {"store": False}}) is False
    assert OPENAI_NATIVE_COMPACTION.is_trigger(None) is False


_COMPACTION = "OpenAI native compaction is roadmap 3.4 in docs/plan.md"


@pytest.mark.skip(reason=_COMPACTION)
def test_keeps_the_turns_trailing_user_messages_out_of_the_request() -> None:
    pass


@pytest.mark.skip(reason=_COMPACTION)
def test_compacts_a_history_that_holds_only_user_messages() -> None:
    pass


@pytest.mark.skip(reason=_COMPACTION)
def test_sends_a_mid_tool_loop_history_as_it_is_and_stores_only_the_record() -> None:
    pass


@pytest.mark.skip(reason=_COMPACTION)
def test_sends_the_turns_tools_and_prompt_cache_with_openais_compaction_trigger() -> None:
    pass


@pytest.mark.skip(reason=_COMPACTION)
def test_does_nothing_while_the_history_only_awaits_a_reply_after_a_record() -> None:
    pass


@pytest.mark.skip(reason=_COMPACTION)
def test_summarizes_only_what_follows_the_last_record_and_puts_the_record_first() -> None:
    pass


@pytest.mark.skip(reason=_COMPACTION)
def test_moves_the_records_tokens_from_the_history_to_the_fixed_part_once() -> None:
    pass


@pytest.mark.skip(reason=_COMPACTION)
def test_keeps_the_measured_ratios_of_the_context_it_summarizes() -> None:
    pass


@pytest.mark.skip(reason=_COMPACTION)
def test_summarizes_the_whole_history_when_it_holds_no_record() -> None:
    pass
