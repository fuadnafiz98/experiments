"""Test helpers that give a session committed usage, and accept a session budget.

Port of ``testing/session-usage.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.harness.facts import usage_of
from eve_python.harness.session_machine.view import stored_projection
from eve_python.harness.session_usage import with_model_usage
from eve_python.kernel.projection import (
    SESSION_PROJECTION_STATE_KEY,
    advance_projection,
    save_projection,
)


def with_session_usage[T: Mapping[str, Any]](session: T, usage: Mapping[str, Any]) -> T:
    projection = stored_projection(session.get("state"))
    return save_projection(
        session,
        {**projection, "view": with_model_usage(projection["view"], usage_of(usage))},  # type: ignore[typeddict-item]
    )


def accept_session_budget[T: Mapping[str, Any]](session: T) -> T:
    projection = stored_projection(session.get("state"))
    interaction_id = f"budget_{projection['view']['position']}"
    facts: list[dict[str, Any]] = [
        *(
            [{"type": "session.started", "data": {}}]
            if projection["view"]["session"]["status"] == "new"
            else []
        ),
        {
            "type": "interaction.opened",
            "data": {
                "interactionId": interaction_id,
                "subject": {"turnId": "turn_0"},
                "request": {"kind": "budget", "prompt": "Continue?"},
            },
        },
        {
            "type": "interaction.settled",
            "data": {"interactionId": interaction_id, "outcome": "accepted"},
        },
    ]
    out: Any = {
        **session,
        "state": {
            **(session.get("state") or {}),
            SESSION_PROJECTION_STATE_KEY: advance_projection(
                projection,
                {"at": "2026-10-22T00:00:00.000Z", "facts": facts},
                projection["view"]["position"],
                facts,
            ),
        },
    }
    return out  # type: ignore[no-any-return]
