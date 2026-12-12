"""Failpoints: named places where a test can crash or fail the process.

Production code calls `hit(name)`; it does nothing unless a test armed the
name. Arm in-process with `arm(name, action)`, or across a process boundary
with the environment variable `EVE_FAILPOINTS="name=action,..."`.

Actions: `exit` (os._exit(137), like kill -9: no cleanup, no flush),
`raise` (raise `FailpointError`), or a callable.

Every reachable row of docs/design/crash-matrix.md gets a failpoint test.
"""

from __future__ import annotations

import os
from collections.abc import Callable

_armed: dict[str, str | Callable[[], None]] = {}
_counts: dict[str, int] = {}


class FailpointError(Exception):
    pass


def _load_env() -> None:
    spec = os.environ.get("EVE_FAILPOINTS", "")
    for item in filter(None, (p.strip() for p in spec.split(","))):
        name, _, action = item.partition("=")
        _armed[name] = action or "exit"


_load_env()


def arm(name: str, action: str | Callable[[], None] = "raise") -> None:
    _armed[name] = action


def disarm(name: str | None = None) -> None:
    if name is None:
        _armed.clear()
    else:
        _armed.pop(name, None)


def hits(name: str) -> int:
    return _counts.get(name, 0)


def hit(name: str) -> None:
    _counts[name] = _counts.get(name, 0) + 1
    action = _armed.get(name)
    if action is None:
        return
    if callable(action):
        action()
    elif action == "exit":
        os._exit(137)
    elif action == "raise":
        raise FailpointError(name)
