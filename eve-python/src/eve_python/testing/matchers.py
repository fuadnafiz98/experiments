"""vitest-style matchers for ported tests."""

from __future__ import annotations

from typing import Any


class _Any:
    def __init__(self, kind: type | tuple[type, ...] | None = None) -> None:
        self.kind = kind

    def __eq__(self, other: object) -> bool:
        return self.kind is None or isinstance(other, self.kind)

    def __repr__(self) -> str:
        return f"ANY({self.kind})"


def any_of(kind: type | tuple[type, ...] | None = None) -> Any:
    """`expect.any(Kind)`; `any_of()` is `expect.anything()`."""
    return _Any(kind)


def matches_object(actual: Any, expected: Any) -> bool:
    """`toMatchObject`: dicts match on the expected keys only, recursively;
    lists must have the same length and match item by item."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(
            k in actual and matches_object(actual[k], v) for k, v in expected.items()
        )
    if isinstance(expected, (list, tuple)):
        return (
            isinstance(actual, (list, tuple))
            and len(actual) == len(expected)
            and all(matches_object(a, e) for a, e in zip(actual, expected, strict=True))
        )
    return bool(expected == actual)


def match_object(actual: Any, expected: Any) -> None:
    assert matches_object(actual, expected), f"{actual!r}\n  does not match\n{expected!r}"
