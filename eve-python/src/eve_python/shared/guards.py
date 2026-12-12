"""Small type guards.

Port of ``shared/guards.ts`` (upstream-eve/packages/eve/src).
"""

from typing import Any, TypeGuard


def is_object(value: object) -> TypeGuard[dict[str, Any]]:
    """A JSON-like object: a dict (not a list, not null)."""
    return isinstance(value, dict)


def is_non_empty_string(value: object) -> TypeGuard[str]:
    return isinstance(value, str) and len(value) > 0


def read_non_empty_string(value: object) -> str | None:
    return value if is_non_empty_string(value) else None


def is_plain_record(value: object) -> TypeGuard[dict[str, Any]]:
    return isinstance(value, dict)
