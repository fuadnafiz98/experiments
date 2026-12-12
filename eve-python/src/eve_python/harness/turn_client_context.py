"""The client context of the running turn, kept in session state.

Port of ``harness/turn-client-context.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, TypedDict

from eve_python.kernel.session_state import SESSION_STATE_KEYS

_TURN_CLIENT_CONTEXT_STATE_KEY = SESSION_STATE_KEYS["turnClientContext"]


class TurnClientContextState(TypedDict):
    insertionIndex: int
    messages: list[str]
    turnId: str


def get_turn_client_context_state(
    state: Mapping[str, Any] | None, turn_id: str
) -> TurnClientContextState | None:
    client_context = None if state is None else state.get(_TURN_CLIENT_CONTEXT_STATE_KEY)
    if client_context is not None and client_context.get("turnId") == turn_id:
        out: TurnClientContextState = client_context
        return out
    return None


def set_turn_client_context_state[T: Mapping[str, Any]](
    session: T, client_context: Mapping[str, Any]
) -> T:
    out: Any = {
        **session,
        "state": {**(session.get("state") or {}), _TURN_CLIENT_CONTEXT_STATE_KEY: client_context},
    }
    return out  # type: ignore[no-any-return]


def clear_turn_client_context_state[T: Mapping[str, Any]](session: T) -> T:
    state = session.get("state")
    if state is None or state.get(_TURN_CLIENT_CONTEXT_STATE_KEY) is None:
        return session
    rest = {key: value for key, value in state.items() if key != _TURN_CLIENT_CONTEXT_STATE_KEY}
    out: Any = {**session, "state": rest}
    return out  # type: ignore[no-any-return]
