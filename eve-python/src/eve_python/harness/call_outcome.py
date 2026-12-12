"""The outcome of a call from its action result.

Port of ``harness/call-outcome.ts`` (upstream-eve/packages/eve/src).
"""

import json
from collections.abc import Mapping
from typing import Any

from eve_python.protocol.events.json import js_stringify
from eve_python.shared.missing import MISSING


def call_outcome_of(result: Mapping[str, Any]) -> dict[str, Any]:
    """``{"outcome": "completed"}``, or ``{"outcome": "failed", "error": ErrorInfo}``."""
    if result.get("isError") is True:
        output = result.get("output", MISSING)
        error = _read_output_error(output) or {
            "code": "ACTION_RESULT_FAILED",
            "message": _format_output(output),
        }
        if result.get("errorName") is not None:
            error = {**error, "name": result["errorName"]}
        return {"error": error, "outcome": "failed"}
    return {"outcome": "completed"}


def _read_output_error(output: Any) -> dict[str, Any] | None:
    record = _parse_record(output)
    if record is None:
        return None
    code = record.get("code")
    message = record.get("message")
    if not isinstance(code, str) or len(code) == 0:
        return None
    if not isinstance(message, str) or len(message) == 0:
        return None
    return {"code": code, "message": message}


def _parse_record(output: Any) -> dict[str, Any] | None:
    if isinstance(output, dict):
        return output
    if isinstance(output, list):
        return {}
    if not isinstance(output, str):
        return None
    trimmed = output.strip()
    if len(trimmed) == 0:
        return None
    try:
        parsed = json.loads(trimmed)
    except ValueError:
        return None
    if isinstance(parsed, dict):
        return parsed
    if isinstance(parsed, list):
        return {}
    return None


def _format_output(output: Any) -> str:
    if isinstance(output, str):
        return output
    if output is MISSING:
        return "Action failed."
    serialized = js_stringify(output)
    return serialized if len(serialized) > 0 else "Action failed."
