"""Details of a failed workflow stream write, read from an error's cause chain.

Port of ``harness/workflow-stream-error.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from typing import Any

from eve_python.shared.guards import is_object

_WORKFLOW_STREAM_WRITE_ERROR_PATTERN = re.compile(
    r"^Stream (write|close) failed: HTTP (\d+)(?: \(([^)]*)\))?"
)


def extract_workflow_stream_write_error_details(error: Any) -> dict[str, Any] | None:
    for message in _cause_chain_messages(error):
        details = _parse_stream_error_message(message)
        if details is not None:
            return details
    return None


def _parse_stream_error_message(message: str) -> dict[str, Any] | None:
    match = _WORKFLOW_STREAM_WRITE_ERROR_PATTERN.match(message)
    if match is None:
        return None
    status_code = float(match.group(2))
    details: dict[str, Any] = {"operation": match.group(1) or ""}
    if math.isfinite(status_code):
        details["statusCode"] = int(status_code)
    for segment in (match.group(3) or "").split("; "):
        if segment.startswith("PUT "):
            details["url"] = segment[len("PUT ") :]
        elif segment.startswith("x-vercel-id="):
            details["vercelId"] = segment[len("x-vercel-id=") :]
        elif segment.startswith("x-vercel-error="):
            details["vercelError"] = segment[len("x-vercel-error=") :]
    return details


def _cause_chain_messages(error: Any) -> Iterator[str]:
    seen: set[int] = set()
    current: Any = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, BaseException):
            yield str(current)
            current = getattr(current, "cause", None) or current.__cause__
            continue
        if is_object(current) and isinstance(current.get("message"), str):
            yield current["message"]
            current = current.get("cause")
            continue
        return
