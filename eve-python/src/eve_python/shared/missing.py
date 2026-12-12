"""`MISSING`: an argument that was not given, as TS `undefined` where `None` means null."""

from __future__ import annotations

from typing import Final


class _Missing:
    __slots__ = ()

    def __repr__(self) -> str:
        return "MISSING"

    def __bool__(self) -> bool:
        return False


MISSING: Final = _Missing()
Missing = _Missing
