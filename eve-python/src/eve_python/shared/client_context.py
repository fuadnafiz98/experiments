"""Client context carried on a turn input under ``__eveClientContext``.

Port of ``shared/client-context.ts`` (upstream-eve/packages/eve/src). eve sets the key on the
input object in place; ``attach_client_context`` does the same on the dict.
"""

from collections.abc import Mapping, Sequence
from typing import Any

CLIENT_CONTEXT_KEY = "__eveClientContext"


def attach_client_context[T: Mapping[str, Any]](target: T, context: Sequence[str] | None) -> T:
    if context is not None:
        target[CLIENT_CONTEXT_KEY] = context  # type: ignore[index]
    return target


def read_client_context(target: Mapping[str, Any] | None) -> list[str] | None:
    if target is None:
        return None
    context: list[str] | None = target.get(CLIENT_CONTEXT_KEY)
    return context


def has_ephemeral_client_context(target: Mapping[str, Any] | None) -> bool:
    return read_client_context(target) is not None


def omit_client_context[T: Mapping[str, Any]](target: T) -> T:
    if read_client_context(target) is None:
        return target
    rest: Any = {k: v for k, v in target.items() if k != CLIENT_CONTEXT_KEY}
    return rest  # type: ignore[no-any-return]


def preserve_client_context[T: Mapping[str, Any]](target: T, source: Mapping[str, Any] | None) -> T:
    return attach_client_context(omit_client_context(target), read_client_context(source))


def has_waking_turn_input(input: Mapping[str, Any] | None) -> bool:
    return input is not None and (
        input.get("message") is not None
        or len(input.get("context") or []) > 0
        or input.get("outputSchema") is not None
        or len(input.get("runtimeActionResults") or []) > 0
    )
