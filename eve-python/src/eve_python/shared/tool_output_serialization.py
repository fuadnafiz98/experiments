"""The error for tool output that is not JSON.

Port of ``shared/tool-output-serialization.ts`` (upstream-eve/packages/eve/src).
"""

from collections.abc import Callable
from typing import Literal

from eve_python.shared.json import JsonValue, parse_json_value

type ToolOutputSerializationBoundary = Literal["action.result", "execute", "toModelOutput"]


class ToolOutputSerializationError(TypeError):
    def __init__(
        self,
        *,
        boundary: ToolOutputSerializationBoundary,
        tool_name: str,
        cause: object = None,
        tool_call_id: str | None = None,
    ) -> None:
        super().__init__(
            _format_message(
                boundary=boundary, cause=cause, tool_call_id=tool_call_id, tool_name=tool_name
            )
        )
        self.name = "ToolOutputSerializationError"
        self.tool_call_id = tool_call_id
        self.tool_name = tool_name
        if cause is not None:
            self.cause = cause
            if isinstance(cause, BaseException):
                self.__cause__ = cause


def _format_message(
    *,
    boundary: ToolOutputSerializationBoundary,
    cause: object,
    tool_call_id: str | None,
    tool_name: str,
) -> str:
    subject = (
        f'Tool "{tool_name}"'
        if tool_call_id is None
        else f'Tool "{tool_name}" call "{tool_call_id}"'
    )
    action = (
        "returned a non-JSON-serializable result"
        if boundary == "execute"
        else "returned a non-JSON-serializable model output"
        if boundary == "toModelOutput"
        else "produced a non-JSON-serializable action result"
    )
    detail = f" {cause}" if isinstance(cause, BaseException) and len(str(cause)) > 0 else ""
    return f"{subject} {action}.{detail}"


def with_tool_output_serialization_error[T](
    fn: Callable[[], T],
    *,
    boundary: ToolOutputSerializationBoundary,
    tool_name: str,
    tool_call_id: str | None = None,
) -> T:
    try:
        return fn()
    except ToolOutputSerializationError:
        raise
    except Exception as error:
        raise ToolOutputSerializationError(
            boundary=boundary, cause=error, tool_call_id=tool_call_id, tool_name=tool_name
        ) from error


def normalize_tool_json_output(
    output: object,
    *,
    boundary: Literal["execute", "toModelOutput"],
    tool_name: str,
    tool_call_id: str | None = None,
) -> JsonValue:
    from eve_python.shared.missing import MISSING

    candidate = None if output is MISSING else output

    def check() -> JsonValue:
        parse_json_value(candidate)
        return candidate  # type: ignore[return-value]

    return with_tool_output_serialization_error(
        check, boundary=boundary, tool_call_id=tool_call_id, tool_name=tool_name
    )
