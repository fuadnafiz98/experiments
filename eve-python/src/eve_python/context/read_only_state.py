"""Marks code that may read but not write authored state (harness observers).

Port of ``context/read-only-state.ts`` (upstream-eve/packages/eve/src).
"""

from collections.abc import Callable

from eve_python.context.container import context_scope_value, with_context_scope_value

_READ_ONLY_STATE = "eve.readOnlyState"


def run_in_read_only_state[T](fn: Callable[[], T]) -> T:
    return with_context_scope_value(_READ_ONLY_STATE, True, fn)


def is_in_read_only_state() -> bool:
    return context_scope_value(_READ_ONLY_STATE) is True
