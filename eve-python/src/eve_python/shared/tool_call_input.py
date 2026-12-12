"""Parsing a tool call's input into a JSON object.

Port of ``shared/tool-call-input.ts`` (upstream-eve/packages/eve/src).
"""

import json
from typing import Any

from eve_python.shared.json import JsonObject, parse_json_object
from eve_python.shared.missing import MISSING


class ToolCallInputError(TypeError):
    """eve throws a ``TypeError``; this subclass carries the ``cause``."""

    def __init__(self, message: str, cause: BaseException) -> None:
        super().__init__(message)
        self.cause = cause
        self.__cause__ = cause


def resolve_tool_call_input_object(value: Any, *, call_id: str, tool_name: str) -> JsonObject:
    if value is None or value is MISSING:
        return {}
    if isinstance(value, str) and value.strip() == "":
        return {}
    try:
        return parse_json_object(json.loads(value) if isinstance(value, str) else value)
    except Exception as error:
        raise ToolCallInputError(
            f'Failed to parse tool-call arguments for "{tool_name}" ({call_id}): {error}', error
        ) from error
