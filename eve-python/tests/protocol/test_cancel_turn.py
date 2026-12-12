"""Port of ``upstream-eve/packages/eve/src/protocol/cancel-turn.test.ts``."""

from eve_python.protocol.cancel_turn import CANCEL_TURN_RESPONSE_SCHEMA


def test_accepts_the_asynchronous_accepted_outcome() -> None:
    assert CANCEL_TURN_RESPONSE_SCHEMA.is_valid(
        {"ok": True, "sessionId": "session-1", "status": "accepted"}
    )


def test_accepts_an_inactive_outcome_without_a_session_id() -> None:
    assert CANCEL_TURN_RESPONSE_SCHEMA.is_valid({"ok": True, "status": "no_active_turn"})


def test_rejects_a_session_id_on_an_inactive_outcome() -> None:
    assert not CANCEL_TURN_RESPONSE_SCHEMA.is_valid(
        {"ok": True, "sessionId": "session-1", "status": "no_active_turn"}
    )


def test_rejects_the_former_in_progress_wording() -> None:
    assert not CANCEL_TURN_RESPONSE_SCHEMA.is_valid(
        {"ok": True, "sessionId": "session-1", "status": "cancelling"}
    )
