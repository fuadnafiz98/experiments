"""Port of ``harness/turn-cancellation.test.ts``."""

import pytest

from eve_python.harness.turn_cancellation import (
    SessionLimitDeclinedError,
    TurnCancelledError,
    is_turn_cancellation,
    throw_if_turn_aborted,
)
from eve_python.shared.abort import AbortController


class _Error(Exception):
    def __init__(self, message: str, *, cause: object = None, name: str = "Error") -> None:
        super().__init__(message)
        self.name = name
        self.cause = cause


def test_turn_cancelled_error_carries_the_stable_name_and_a_default_message() -> None:
    error = TurnCancelledError()
    assert error.name == "TurnCancelledError"
    assert str(error) == "The turn was cancelled."
    assert getattr(error, "cause", None) is None


def test_matches_the_canonical_error_and_name_preserving_copies() -> None:
    assert is_turn_cancellation(TurnCancelledError()) is True
    copy = _Error("The turn was cancelled.", name="TurnCancelledError")
    assert is_turn_cancellation(copy) is True
    assert is_turn_cancellation({"name": "TurnCancelledError"}) is True


def test_walks_the_cause_chain() -> None:
    wrapped = _Error("model call failed", cause=TurnCancelledError())
    assert is_turn_cancellation(wrapped) is True
    deep = _Error("outer", cause=_Error("inner", cause=wrapped))
    assert is_turn_cancellation(deep) is True


def test_survives_a_cause_cycle() -> None:
    a = _Error("a")
    b = _Error("b", cause=a)
    a.cause = b
    assert is_turn_cancellation(a) is False


def test_does_not_match_generic_abort_shapes() -> None:
    assert is_turn_cancellation(_Error("aborted", name="AbortError")) is False
    assert is_turn_cancellation(_Error("timeout", name="TimeoutError")) is False
    assert is_turn_cancellation(Exception("aborted")) is False
    assert is_turn_cancellation(None) is False
    assert is_turn_cancellation("TurnCancelledError") is False


def test_session_limit_declined_error_is_a_turn_cancellation_with_the_canonical_name() -> None:
    error = SessionLimitDeclinedError()
    assert error.name == "TurnCancelledError"
    assert is_turn_cancellation(error) is True


def test_throw_if_turn_aborted_is_a_no_op_for_a_missing_or_live_signal() -> None:
    throw_if_turn_aborted(None)
    throw_if_turn_aborted(AbortController().signal)


def test_rethrows_a_cancellation_reason_as_is() -> None:
    reason = TurnCancelledError()
    controller = AbortController()
    controller.abort(reason)
    with pytest.raises(TurnCancelledError) as caught:
        throw_if_turn_aborted(controller.signal)
    assert caught.value is reason


def test_normalizes_non_cancellation_reasons_to_the_canonical_error() -> None:
    bare = AbortController()
    bare.abort()
    with pytest.raises(TurnCancelledError):
        throw_if_turn_aborted(bare.signal)
    custom = AbortController()
    custom.abort(Exception("stop it"))
    with pytest.raises(TurnCancelledError):
        throw_if_turn_aborted(custom.signal)
