"""Port of ``upstream-eve/packages/eve/src/kernel/projection.test.ts``."""

from typing import Any

from eve_python.kernel.projection import (
    SESSION_PROJECTION_STATE_KEY,
    advance_projection,
    save_projection,
)
from eve_python.protocol.projection import initial_session_projection
from eve_python.testing.matchers import match_object

at = "2026-01-01T00:00:00.000Z"
session_started: dict[str, Any] = {
    "data": {"runtime": {"agentId": "agent", "eveVersion": "1.0.0"}},
    "scope": {},
    "type": "session.started",
}


def test_uses_the_line_timestamp_and_advances_the_projection_position() -> None:
    initial = initial_session_projection()
    facts = [
        session_started,
        {
            "data": {"cause": {"deliveryId": "del_1"}, "follows": None, "turnId": "turn_1"},
            "scope": {"turnId": "turn_1"},
            "type": "turn.started",
        },
    ]
    folded = advance_projection(initial, {"at": at, "facts": facts}, 0, facts)

    match_object(folded["view"]["session"], {"startedAt": at, "status": "open"})
    assert folded["view"]["position"] == 1
    match_object(folded["view"]["turns"]["turn_1"], {"startedAt": at, "status": "running"})


def test_ignores_stale_line_positions_idempotently_in_advance_projection() -> None:
    facts = [session_started]
    line = {"at": at, "facts": facts}
    folded = advance_projection(initial_session_projection(), line, 0, facts)

    assert advance_projection(folded, line, 0, facts) is folded


def test_writes_the_projection_under_session_projection_state_key() -> None:
    projection = initial_session_projection()
    saved = save_projection({"id": "s1", "state": {"existing": True}}, projection)
    assert saved["state"] == {"existing": True, SESSION_PROJECTION_STATE_KEY: projection}
