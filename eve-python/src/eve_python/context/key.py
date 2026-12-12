"""Typed context keys, registered by name.

Port of ``context/key.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Protocol, TypeVar, overload

T = TypeVar("T")


class ContextReader(Protocol):
    def get(self, key: ContextKey[T]) -> T | None: ...
    def require(self, key: ContextKey[T]) -> T: ...
    def has(self, key: ContextKey[Any]) -> bool: ...


class ContextAccessor(ContextReader, Protocol):
    @overload
    def set(self, key: ContextKey[T], value: Callable[[T | None], T]) -> T: ...
    @overload
    def set(self, key: ContextKey[T], value: T) -> T: ...
    def ensure(self, key: ContextKey[T], create: Callable[[], T]) -> T: ...


class ContextKeyCodec(Protocol[T]):
    def serialize(self, value: T) -> object: ...
    def deserialize(self, data: object, ctx: ContextReader) -> T: ...


_key_registry: dict[str, ContextKey[Any]] = {}


class ContextKey[V]:
    def __init__(self, name: str, *, codec: ContextKeyCodec[V] | None = None) -> None:
        self.name = name
        self.codec = codec
        existing = _key_registry.get(name)
        if existing is not None and (existing.codec is None) != (self.codec is None):
            raise ValueError(
                f'ContextKey name collision: "{name}" is already registered '
                f"{'with' if existing.codec else 'without'} a codec, but a key "
                f"{'with' if self.codec else 'without'} a codec is being registered under the "
                "same name. This silently breaks context serialization — use a distinct name."
            )
        _key_registry[name] = self

    def __repr__(self) -> str:
        return f"ContextKey({self.name!r})"


def resolve_key(name: str) -> ContextKey[Any] | None:
    return _key_registry.get(name)
