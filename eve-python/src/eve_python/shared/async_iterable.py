"""Port of ``shared/async-iterable.ts`` (upstream-eve/packages/eve/src)."""

from typing import Any, TypeGuard
from collections.abc import AsyncIterable


def is_async_iterable(value: Any) -> TypeGuard[AsyncIterable[Any]]:
    return callable(getattr(value, "__aiter__", None))
