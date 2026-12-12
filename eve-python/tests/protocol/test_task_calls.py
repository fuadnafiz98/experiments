"""Port of ``protocol/task-calls.test.ts``."""

from eve_python.protocol.task_calls import pending_task_tool_calls


def test_reads_task_wait_s_timeout_seconds_as_the_milliseconds_the_turn_waits() -> None:
    calls = pending_task_tool_calls(
        [
            {
                "content": [
                    {
                        "input": {"timeoutSeconds": 90},
                        "toolCallId": "wait-1",
                        "toolName": "eve__task_wait",
                        "type": "tool-call",
                    }
                ],
                "role": "assistant",
            }
        ]
    )
    assert calls == [{"callId": "wait-1", "kind": "eve__task_wait", "timeoutMs": 90_000}]


def test_waits_30_minutes_for_a_task_wait_that_omits_its_timeout_and_as_long_as_an_explicit_one_asks() -> (  # noqa: E501
    None
):
    def wait(id: str, input: dict[str, object]) -> dict[str, object]:
        return {
            "role": "assistant",
            "content": [
                {
                    "type": "tool-call",
                    "toolCallId": id,
                    "toolName": "eve__task_wait",
                    "input": input,
                }
            ],
        }

    assert pending_task_tool_calls([wait("a", {}), wait("b", {"timeoutSeconds": 86_400})]) == [
        {"callId": "a", "kind": "eve__task_wait", "timeoutMs": 1_800_000},
        {"callId": "b", "kind": "eve__task_wait", "timeoutMs": 86_400_000},
    ]
