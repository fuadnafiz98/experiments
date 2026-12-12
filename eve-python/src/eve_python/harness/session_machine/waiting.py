"""Announcing that a turn now waits on a person.

Port of ``harness/session-machine/waiting.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from eve_python.harness.session_machine.commit import commit_of
from eve_python.harness.types import Commit, SessionEvent
from eve_python.protocol.projection.selectors import active_turn, open_work, waiting
from eve_python.protocol.projection.tables import SessionView


def announce_waiting(before: SessionView, after: SessionView) -> Commit:
    return commit_of(_waiting_announcements(before, after))


def _waiting_announcements(before: SessionView, after: SessionView) -> list[SessionEvent]:
    turn = active_turn(after)
    if turn is None:
        return []
    turn_id = turn["turnId"]
    now = waiting(after, turn_id)
    if now is None or now.get("on") != "interaction":
        return []
    was = waiting(before, turn_id)
    asked = (
        {row["interactionId"] for row in was["interactions"]}
        if was is not None and was.get("on") == "interaction"
        else set()
    )
    answered = [row["deliveryId"] for row in open_work(after, {"turnId": turn_id})["deliveries"]]
    arrived = any(
        row.get("status") != "settled"
        and (before["deliveries"].get(row["deliveryId"]) or {}).get("status") != row.get("status")
        for row in after["deliveries"].values()
    )
    if not arrived and all(row["interactionId"] in asked for row in now["interactions"]):
        return []
    return [
        {
            "data": {
                "awaiting": [
                    {"interactionId": row["interactionId"]} for row in now["interactions"]
                ],
                "turnId": turn_id,
            },
            "type": "turn.paused",
        },
        *(
            {
                "data": {"deliveryId": delivery_id, "outcome": "awaiting-input", "turnId": turn_id},
                "type": "delivery.settled",
            }
            for delivery_id in answered
        ),
    ]
