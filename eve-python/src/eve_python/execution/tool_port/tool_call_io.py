"""Checking a tool call's input and projecting its output for the model.

Port of ``execution/tool-port/tool-call-io.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import inspect
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.execution.tool_port.coordination import resolve_tool_call_input_object
from eve_python.execution.tool_port.tool_model_output import (
    ToolModelOutputValue,
    normalize_tool_model_output,
    tool_model_output_context,
)
from eve_python.harness.authorization import (
    authorization_pending_model_text,
    is_authorization_pending_model_output,
)
from eve_python.shared.errors import to_error_message
from eve_python.shared.json import JsonObject
from eve_python.tools.model_output import default_tool_model_output
from eve_python.tools.schema import TypeValidationError, to_model_schema


class ToolCallInputCheck(TypedDict):
    """``{"kind": "valid", "value"}``, ``{"kind": "invalid", "issues", "message"}`` or
    ``{"kind": "threw", "error"}``."""

    kind: Literal["valid", "invalid", "threw"]
    value: NotRequired[JsonObject]
    issues: NotRequired[list[Any]]
    message: NotRequired[str]
    error: NotRequired[Any]


async def check_tool_call_input(definition: Any, input: Any, call_id: str) -> ToolCallInputCheck:
    try:
        value = resolve_tool_call_input_object(input, call_id=call_id, tool_name=definition.name)
    except Exception as error:
        return _invalid_input(definition.name, error)
    try:
        schema = to_model_schema(definition.input_schema, "input")
        if schema is None or getattr(schema, "validate", None) is None:
            return {"kind": "valid", "value": value}
        result = await schema.validate(value)
    except Exception as error:
        return {"error": error, "kind": "threw"}
    if result["success"]:
        return {"kind": "valid", "value": result["value"]}
    return _invalid_input(definition.name, result["error"])


def _invalid_input(tool_name: str, error: Any) -> ToolCallInputCheck:
    return {
        "issues": _schema_issues(error),
        "kind": "invalid",
        "message": f'Invalid input for tool "{tool_name}": {to_error_message(error)}',
    }


def _schema_issues(error: Any) -> list[Any]:
    cause = error.cause if isinstance(error, TypeValidationError) else None
    if isinstance(cause, list) and all(_is_issue(issue) for issue in cause):
        return cause
    return [{"message": to_error_message(error)}]


def _is_issue(value: Any) -> bool:
    return isinstance(value, dict) and isinstance(value.get("message"), str)


async def tool_call_model_output(
    ctx: Any,
    definition: Any,
    output: Any,
    tool_call_id: str,
    *,
    sandbox_outlives_call: bool = True,
) -> ToolModelOutputValue:
    if is_authorization_pending_model_output(output):
        return {"type": "text", "value": authorization_pending_model_text(output["connections"])}
    to_model_output = getattr(definition, "to_model_output", None)
    if to_model_output is not None:
        projected = to_model_output(
            output,
            tool_model_output_context(
                ctx, definition.name, tool_call_id, sandbox_outlives_call=sandbox_outlives_call
            ),
        )
        if inspect.isawaitable(projected):
            projected = await projected
        return normalize_tool_model_output(
            output=projected, tool_call_id=tool_call_id, tool_name=definition.name
        )
    if isinstance(output, str):
        return {"type": "text", "value": output}
    return normalize_tool_model_output(
        output=default_tool_model_output(output),
        tool_call_id=tool_call_id,
        tool_name=definition.name,
    )
