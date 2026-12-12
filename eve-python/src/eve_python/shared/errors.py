"""Turning anything thrown into an error and its message.

Port of ``shared/errors.ts`` (upstream-eve/packages/eve/src). eve's ``Error`` is Python's
``BaseException``; ``error.message`` is ``str(error)``.
"""

import json
from collections.abc import Iterator

from eve_python.shared.guards import is_object


def to_error_message(error: object) -> str:
    if isinstance(error, BaseException):
        return str(error)
    if isinstance(error, str):
        return error
    if error is None:
        return "null"
    if is_object(error):
        message = error.get("message")
        if isinstance(message, str) and len(message) > 0:
            return message
        return _safe_json_stringify(error)
    if isinstance(error, bool):
        return "true" if error else "false"
    return str(error)


def to_error(raw: object) -> BaseException:
    if isinstance(raw, BaseException):
        return raw
    error = Exception(to_error_message(raw))
    if not is_object(raw):
        return error
    name = raw.get("name")
    if isinstance(name, str) and len(name) > 0:
        error.name = name  # type: ignore[attr-defined]
    if "cause" in raw and raw["cause"] is not None and raw["cause"] is not raw:
        error.__cause__ = raw["cause"] if isinstance(raw["cause"], BaseException) else None
        error.cause = raw["cause"]  # type: ignore[attr-defined]
    return error


def walk_cause_chain(error: object) -> Iterator[object]:
    seen: set[int] = set()
    current: object = error
    while current is not None and id(current) not in seen:
        if isinstance(current, BaseException):
            seen.add(id(current))
            yield current
            current = getattr(current, "cause", None) or current.__cause__
        elif is_object(current):
            seen.add(id(current))
            yield current
            current = current.get("cause")
        else:
            return


def _safe_json_stringify(value: object) -> str:
    try:
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)
