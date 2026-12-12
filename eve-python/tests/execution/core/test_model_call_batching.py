"""Port of ``execution/core/model-call-batching.test.ts``."""

from typing import Any

from eve_python.execution.core.model_call_batching import run_slice
from eve_python.shared.abort import AbortController


async def test_checkpoints_a_completed_tool_result_rather_than_call_the_model_with_steering() -> (
    None
):
    steering = AbortController()
    session: dict[str, Any] = {
        "sessionId": "session",
        "continuationToken": "session",
        "history": [],
        "compaction": {},
    }
    completed: dict[str, Any] = {
        "outcome": {"kind": "continue"},
        "session": {
            **session,
            "history": [
                {
                    "role": "tool",
                    "content": [
                        {
                            "type": "tool-result",
                            "toolCallId": "saved",
                            "toolName": "save",
                            "output": {"type": "text", "value": "saved once"},
                        }
                    ],
                }
            ],
        },
    }
    calls: list[Any] = []

    async def run_step(input: Any) -> Any:
        calls.append(input)
        steering.abort()
        return completed

    slice = await run_slice(
        initial_input=None,
        initial_session=session,  # type: ignore[arg-type]
        max_steps=4,
        steering_signal=steering.signal,
        run_step=run_step,
    )
    assert slice == {**completed, "stepsRun": 1}
    assert len(calls) == 1
