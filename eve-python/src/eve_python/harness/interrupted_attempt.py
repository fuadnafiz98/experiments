"""What to tell the model about calls an interrupted step made.

Port of ``harness/interrupted-attempt.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Final, NotRequired, TypedDict

from eve_python.harness.messages import create_framework_user_message
from eve_python.harness.types import ModelMessage
from eve_python.protocol.events.json import js_length, js_stringify


class InterruptedCall(TypedDict):
    name: str
    started: bool
    input: NotRequired[Any]
    outcome: NotRequired[str]
    output: NotRequired[Any]
    error: NotRequired[str]


def interrupted_call_result(call: Mapping[str, Any] | None, *, approved: bool | None = None) -> str:
    outcome = None if call is None else call.get("outcome")
    if outcome == "completed":
        return (
            "This call completed, but its result was lost when the step running it was interrupted."
        )
    if outcome == "failed":
        return "This call failed before the step running it was interrupted."
    if outcome == "rejected":
        return "This call was rejected."
    if call is not None and call.get("started") is True:
        return (
            "The step running this call was interrupted. The call may or may not have taken effect."
        )
    if approved is True:
        return "This call was approved, but the step was interrupted before it started."
    return "This call did not run."


MAX_NOTED_CALLS: Final = 20
_MAX_NOTED_INPUT_LENGTH: Final = 500


def interrupted_attempt_note(calls: Mapping[str, InterruptedCall]) -> ModelMessage | None:
    started = [call for call in calls.values() if call["started"] and call["name"] != ""]
    if len(started) == 0:
        return None
    lines = []
    for call in started[:MAX_NOTED_CALLS]:
        input = (
            "" if "input" not in call else f" {truncate_noted_input(js_stringify(call['input']))}"
        )
        lines.append(f"- {call['name']}{input}: {interrupted_call_result(call)}")
    if len(started) > MAX_NOTED_CALLS:
        lines.append(f"- {len(started) - MAX_NOTED_CALLS} more calls.")
    return create_framework_user_message(
        "execution.retry",
        "\n".join(
            [
                "An infrastructure failure interrupted your previous attempt at this step before "
                "its results were saved. It made these tool calls:",
                *lines,
                "Before repeating a call that changes anything outside this conversation, check "
                "whether it already took effect.",
            ]
        ),
    )


def truncate_noted_input(text: str) -> str:
    if js_length(text) <= _MAX_NOTED_INPUT_LENGTH:
        return text
    return f"{_js_slice(text, _MAX_NOTED_INPUT_LENGTH)}… (truncated)"


def _js_slice(text: str, units: int) -> str:
    """``text.slice(0, units)`` counting UTF-16 code units."""
    out: list[str] = []
    count = 0
    for ch in text:
        width = 2 if ord(ch) > 0xFFFF else 1
        if count + width > units:
            # A pair cut in half: JS keeps the lone high surrogate, Python drops the character.
            break
        out.append(ch)
        count += width
    return "".join(out)
