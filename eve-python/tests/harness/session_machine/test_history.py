"""Port of ``harness/session-machine/history.test.ts``."""

from typing import Any

import pytest

from eve_python.harness.messages import create_user_message
from eve_python.harness.session_machine.history import change_history

session: Any = {
    "compaction": {},
    "history": [create_user_message("user", "Alice asks for the weather.")],
}
call: dict[str, Any] = {
    "content": [
        {"input": {}, "toolCallId": "weather-1", "toolName": "weather", "type": "tool-call"}
    ],
    "role": "assistant",
}
result: dict[str, Any] = {
    "content": [
        {
            "output": {"type": "text", "value": "Sunny"},
            "toolCallId": "weather-1",
            "toolName": "weather",
            "type": "tool-result",
        }
    ],
    "role": "tool",
}


class TestChangeHistory:
    def test_accepts_a_call_followed_by_its_result_and_a_call_still_waiting_on_one(self) -> None:
        assert len(change_history(session, {"append": [call, result]})["history"]) == 3
        assert len(change_history(session, {"append": [call]})["history"]) == 2

    def test_rejects_a_result_without_its_call_or_a_second_result_for_one_call(self) -> None:
        with pytest.raises(
            Exception, match="answers tool call weather-1, which no earlier message made"
        ):
            change_history(session, {"append": [result]})
        with pytest.raises(Exception, match="answers tool call weather-1 a second time"):
            change_history(session, {"append": [call, result, result]})

    def test_rejects_a_tool_message_answering_a_provider_executed_call_already_answered_inline(
        self,
    ) -> None:
        searched: dict[str, Any] = {
            "content": [
                {
                    "input": {},
                    "providerExecuted": True,
                    "toolCallId": "search-1",
                    "toolName": "web_search",
                    "type": "tool-call",
                },
                {
                    "output": {"type": "text", "value": "Two results."},
                    "toolCallId": "search-1",
                    "toolName": "web_search",
                    "type": "tool-result",
                },
            ],
            "role": "assistant",
        }
        again: dict[str, Any] = {
            "content": [
                {
                    "output": {"type": "text", "value": "Two results."},
                    "toolCallId": "search-1",
                    "toolName": "web_search",
                    "type": "tool-result",
                }
            ],
            "role": "tool",
        }
        assert len(change_history(session, {"append": [searched]})["history"]) == 2
        with pytest.raises(Exception, match="answers tool call search-1 a second time"):
            change_history(session, {"append": [searched, again]})
