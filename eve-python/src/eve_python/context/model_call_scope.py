"""Marks code that runs inside a model call's tool execution.

Port of ``context/model-call-scope.ts`` (upstream-eve/packages/eve/src).
"""

from collections.abc import Callable

from eve_python.context.container import context_scope_value, with_context_scope_value

_MODEL_CALL = "eve.modelCall"


def with_model_call[T](fn: Callable[[], T]) -> T:
    return with_context_scope_value(_MODEL_CALL, True, fn)


def is_in_model_call_scope() -> bool:
    return context_scope_value(_MODEL_CALL) is True
