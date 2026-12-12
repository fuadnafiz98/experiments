"""Port of ``execution/tool-port/tool-call-input-errors.test.ts``.

The AI SDK errors are the model port's name-carrying errors (``SdkError``).
"""

import json

import pytest

from eve_python.execution.model_port.ai_python import SdkError
from eve_python.execution.tool_port.tool_call_input_errors import create_rejected_tool_call_error
from eve_python.protocol.events.json import js_stringify

SECRET = "private-note-token"


@pytest.mark.parametrize(
    ("label", "cause"),
    [
        ("a parser SyntaxError", SyntaxError(f"Unexpected token in {SECRET}")),
        (
            "an SDK JSONParseError",
            SdkError("AI_JSONParseError", SECRET, cause=Exception(SECRET), text=SECRET),
        ),
    ],
)
def test_does_not_copy_raw_input_from_label(label: str, cause: BaseException) -> None:
    rejected = create_rejected_tool_call_error(
        {
            "dynamic": True,
            "error": SdkError(
                "AI_InvalidToolInputError",
                f"Invalid input for tool read_note: {cause}",
                cause=cause,
                tool_input=SECRET,
                tool_name="read_note",
            ),
            "input": SECRET,
            "invalid": True,
            "toolCallId": "call-json",
            "toolName": "read_note",
            "type": "tool-call",
        }
    )
    error = rejected["error"]
    assert str(error) == "Tool input is not valid JSON."
    assert error.name == "AI_InvalidToolInputError"
    assert getattr(error, "cause", None) is None and error.__cause__ is None
    assert SECRET not in js_stringify({**rejected, "error": {"message": str(error)}})


def test_preserves_the_sdk_error_name_for_an_unknown_tool() -> None:
    rejected = create_rejected_tool_call_error(
        {
            "dynamic": True,
            "error": SdkError("AI_NoSuchToolError", "no such tool", tool_name="read_note"),
            "input": {},
            "invalid": True,
            "toolCallId": "call-unknown",
            "toolName": "read_note",
            "type": "tool-call",
        }
    )
    assert str(rejected["error"]) == "Unknown tool: read_note."
    assert rejected["error"].name == "AI_NoSuchToolError"


def test_formats_validation_issues_with_their_paths() -> None:
    issues = [{"message": "Required", "path": ["a", {"key": "b"}]}, {"message": "Bad"}]
    rejected = create_rejected_tool_call_error(
        {
            "error": SdkError(
                "AI_InvalidToolInputError",
                "x",
                cause=SdkError("AI_TypeValidationError", "y", issues=issues),
            ),
            "invalid": True,
            "toolCallId": "c",
            "toolName": "t",
        }
    )
    assert str(rejected["error"]) == "a.b: Required\nBad"
    assert json.dumps(str(rejected["error"]))
