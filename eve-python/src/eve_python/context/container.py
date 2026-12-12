"""The per-session context container and the async-local storage that carries it.

Port of ``context/container.ts`` (upstream-eve/packages/eve/src). eve keeps the active context
in ``AsyncLocalStorage``; here it is a ``contextvars.ContextVar``, which asyncio copies into each
task the same way. eve's fallback storage for runtimes without async context is not needed.
"""

from __future__ import annotations

import contextvars
import inspect
from collections.abc import Awaitable, Callable, Iterator
from typing import Any, TypeVar, cast

from eve_python.context.key import ContextKey, resolve_key
from eve_python.context.keys import LocalDevRequestKey, LocalDevRequestProvenance
from eve_python.shared.missing import MISSING

T = TypeVar("T")
R = TypeVar("R")


class ContextContainer:
    def __init__(self, *, local_dev_request: Any = MISSING) -> None:
        self._durable_values: dict[str, Any] = {}
        self._virtual_values: dict[str, Any] = {}
        if local_dev_request is MISSING:
            active = context_storage.get_store()
            local_dev_request = None if active is None else active.local_dev_request
        if local_dev_request is not None:
            self._durable_values[LocalDevRequestKey.name] = local_dev_request

    @property
    def local_dev_request(self) -> LocalDevRequestProvenance | None:
        return self.get(LocalDevRequestKey)

    def get(self, key: ContextKey[T]) -> T | None:
        if key.name in self._virtual_values:
            return cast(T, self._virtual_values[key.name])
        return cast("T | None", self._durable_values.get(key.name))

    def require(self, key: ContextKey[T]) -> T:
        if not self.has(key):
            raise LookupError(f'Context key "{key.name}" is not set.')
        return cast(T, self.get(key))

    def has(self, key: ContextKey[Any]) -> bool:
        return key.name in self._virtual_values or key.name in self._durable_values

    def set(self, key: ContextKey[T], value_or_updater: Any) -> T:
        value = value_or_updater(self.get(key)) if callable(value_or_updater) else value_or_updater
        self._durable_values[key.name] = value
        return cast(T, value)

    def ensure(self, key: ContextKey[T], create: Callable[[], T]) -> T:
        if self.has(key):
            return self.require(key)
        return self.set(key, create())

    def delete(self, key: ContextKey[Any]) -> bool:
        deleted_durable = self._durable_values.pop(key.name, MISSING) is not MISSING
        deleted_virtual = self._virtual_values.pop(key.name, MISSING) is not MISSING
        return deleted_durable or deleted_virtual

    def clear_virtual_context(self) -> None:
        self._virtual_values.clear()

    def set_virtual_context(self, key: ContextKey[T], value: T) -> None:
        self._virtual_values[key.name] = value

    def entries(self) -> Iterator[tuple[ContextKey[Any], Any]]:
        for name, value in list(self._durable_values.items()):
            key = resolve_key(name)
            if key is not None:
                yield key, value


AlsContext = ContextContainer


class _Scope:
    __slots__ = ("context", "values")

    def __init__(self, context: ContextContainer | None, values: dict[object, Any] | None) -> None:
        self.context = context
        self.values = values


_storage: contextvars.ContextVar[_Scope | None] = contextvars.ContextVar(
    "eve.context-storage", default=None
)


def _run_scope[R](scope: _Scope, fn: Callable[[], R]) -> R:
    """Calls ``fn`` with ``scope`` active. When ``fn`` is a coroutine function (returns an
    awaitable), the scope stays active while the awaitable runs, as with ``AsyncLocalStorage``."""
    token = _storage.set(scope)
    try:
        result = fn()
    finally:
        _storage.reset(token)
    if inspect.isawaitable(result):
        return cast(R, _scoped(scope, result))
    return result


async def _scoped(scope: _Scope, awaitable: Awaitable[Any]) -> Any:
    token = _storage.set(scope)
    try:
        return await awaitable
    finally:
        _storage.reset(token)


class _ContextStorage:
    @staticmethod
    def get_store() -> ContextContainer | None:
        scope = _storage.get()
        return None if scope is None else scope.context

    @staticmethod
    def run(context: ContextContainer, fn: Callable[[], R]) -> R:
        parent = _storage.get()
        values = None if parent is None else parent.values
        return _run_scope(_Scope(context, values), fn)


context_storage = _ContextStorage()


def context_scope_value(key: object) -> Any:
    scope = _storage.get()
    return None if scope is None or scope.values is None else scope.values.get(key)


def with_context_scope_value[R](key: object, value: Any, fn: Callable[[], R]) -> R:
    parent = _storage.get()
    values = dict(parent.values) if parent is not None and parent.values is not None else {}
    values[key] = value
    return _run_scope(_Scope(None if parent is None else parent.context, values), fn)


def load_context() -> ContextContainer:
    ctx = context_storage.get_store()
    if ctx is None:
        raise RuntimeError(
            "No active eve context. "
            "Call this function only from code eve runs, such as tools, hooks, channel handlers, "
            "and model callbacks."
        )
    return ctx
