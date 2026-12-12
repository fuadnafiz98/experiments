"""Port of ``execution/step/prompt.test.ts``."""

from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.definitions.messages import announce
from eve_python.execution.step.prompt import Prompt, project_prompt
from eve_python.harness.announcements import Announcement
from eve_python.harness.messages import (
    anchor_to_turn,
    create_framework_user_message,
    create_user_message,
)


def input(content: str, turn_id: str) -> Any:
    return anchor_to_turn(create_user_message("user", content), turn_id)


def said(content: str) -> dict[str, Any]:
    return {"content": content, "role": "assistant"}


def texts(messages: Sequence[Mapping[str, Any]]) -> list[Any]:
    return [message["content"] for message in messages]


announcements: dict[str, Announcement] = {
    "policy": {
        "kind": "context.instruction",
        "render": lambda _previous: "Answer in one sentence.",
        "value": "v1",
    },
}


def call(draft: Mapping[str, Any], turn: Sequence[Any], client_context: Any) -> Any:
    record = announce(draft, turn, announcements)
    return record, project_prompt(
        Prompt(client_context=client_context, messages=[*record["record"]])
    )


def test_client_context_sits_after_the_turns_announcements_so_the_prompt_stays_cached() -> None:
    earlier = [input("Earlier.", "turn_0"), said("Sure.")]
    hello = input("Hello.", "turn_1")
    client_context = {
        "insertionIndex": len(earlier),
        "messages": ["Client page: /settings"],
        "turnId": "turn_1",
    }
    first_record, first_view = call(
        {"historyState": {}, "record": [*earlier, hello]}, [hello], client_context
    )
    tool_call = {
        "content": [
            {"input": {}, "toolCallId": "call_1", "toolName": "lookup", "type": "tool-call"}
        ],
        "role": "assistant",
    }
    tool_result = {
        "content": [
            {
                "output": {"type": "text", "value": "found"},
                "toolCallId": "call_1",
                "toolName": "lookup",
                "type": "tool-result",
            }
        ],
        "role": "tool",
    }
    second_record, second_view = call(
        {**first_record, "record": [*first_record["record"], tool_call, tool_result]},
        [],
        client_context,
    )
    thanks = input("Thanks.", "turn_2")
    _next_record, next_view = call(
        {**second_record, "record": [*second_record["record"], said("Done."), thanks]},
        [thanks],
        None,
    )

    assert texts(first_view) == [
        "Earlier.",
        "Sure.",
        "Answer in one sentence.",
        "Client page: /settings",
        "Hello.",
    ]
    assert second_view[: len(first_view)] == first_view
    assert next_view[:3] == first_view[:3]


def test_client_context_stays_ahead_of_a_compaction_checkpoint() -> None:
    compacted = [
        create_framework_user_message("context.compaction", "Summary of our conversation so far:"),
        said("Alice asked about settings."),
        create_framework_user_message("execution.continuation", "Continue."),
    ]

    view = project_prompt(
        Prompt(
            client_context={
                "insertionIndex": 0,
                "messages": ["Client page: /settings"],
                "turnId": "turn_1",
            },
            messages=compacted,
        )
    )

    assert texts(view) == [
        "Client page: /settings",
        "Summary of our conversation so far:",
        "Alice asked about settings.",
        "Continue.",
    ]
