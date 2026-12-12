"""A small port of the web `AbortController` and `AbortSignal`."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable
from typing import Any


class AbortError(Exception):
    """Raised by `throw_if_aborted` when the signal has no exception as its reason."""

    def __init__(self, reason: Any = None) -> None:
        super().__init__("This operation was aborted")
        self.reason = reason


class AbortSignal:
    def __init__(self) -> None:
        self.aborted = False
        self.reason: Any = None
        self._listeners: list[Callable[[], None]] = []
        self._event: asyncio.Event | None = None

    def _abort(self, reason: Any) -> None:
        if self.aborted:
            return
        self.aborted = True
        self.reason = reason if reason is not None else AbortError()
        if self._event is not None:
            self._event.set()
        for fn in self._listeners:
            fn()
        self._listeners.clear()

    def add_listener(self, fn: Callable[[], None]) -> Callable[[], None]:
        """Call `fn` once on abort (at once if already aborted). Returns a remover."""
        if self.aborted:
            fn()
            return lambda: None
        self._listeners.append(fn)
        return lambda: self._listeners.remove(fn) if fn in self._listeners else None

    def throw_if_aborted(self) -> None:
        if self.aborted:
            if isinstance(self.reason, BaseException):
                raise self.reason
            raise AbortError(self.reason)

    async def wait(self) -> None:
        if self.aborted:
            return
        if self._event is None:
            self._event = asyncio.Event()
        await self._event.wait()

    @staticmethod
    def abort(reason: Any = None) -> AbortSignal:
        s = AbortSignal()
        s._abort(reason)
        return s

    @staticmethod
    def any(signals: Iterable[AbortSignal]) -> AbortSignal:
        out = AbortSignal()
        for s in signals:
            if s.aborted:
                out._abort(s.reason)
                return out

        def forward(signal: AbortSignal) -> Callable[[], None]:
            return lambda: out._abort(signal.reason)

        for s in signals:
            s.add_listener(forward(s))
        return out


class AbortController:
    def __init__(self) -> None:
        self.signal = AbortSignal()

    def abort(self, reason: Any = None) -> None:
        self.signal._abort(reason)
