"""A process-wide hook a session writer calls on every line it commits.

Port of ``protocol/session-events/checker-hook.ts`` (upstream-eve/packages/eve/src). Tests
register the contract checker (``register_stream_contract_checker``); production leaves it unset.
"""

from collections.abc import Callable
from typing import Any

from eve_python.protocol.projection.tables import SessionView

type StreamLineChecker = Callable[[SessionView, Any, int], None]

_registered: list[StreamLineChecker] = []


def register_stream_line_checker(checker: StreamLineChecker | None) -> None:
    """Registers the checker, replacing any earlier one. ``None`` removes it."""
    _registered.clear()
    if checker is not None:
        _registered.append(checker)


def check_stream_line_if_registered(view: SessionView, line: Any, position: int) -> None:
    """Calls the registered checker with the view before ``line`` was folded."""
    for checker in _registered:
        checker(view, line, position)
