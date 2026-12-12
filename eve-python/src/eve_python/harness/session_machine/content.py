"""Commits for completed content parts, and posting a reply.

Port of ``harness/session-machine/content.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.harness.facts import fact
from eve_python.harness.session_machine.commit import Transition, commit_of
from eve_python.harness.session_machine.view import SessionView, active_turn_id, turn_position
from eve_python.harness.types import Commit


def complete_parts(
    parts: Sequence[Mapping[str, Any]], scope: Mapping[str, Any] | None = None
) -> Commit:
    return commit_of(
        [
            fact("content.completed", part)
            if scope is None
            else {**fact("content.completed", part), "scope": scope}
            for part in parts
        ]
    )


def post_reply(view: SessionView, text: str) -> Transition:
    turn_id = active_turn_id(turn_position(view["projection"]))
    part = fact(
        "content.completed",
        {"kind": "text", "partId": f"{turn_id}.reply", "phase": "reply", "value": text},
    )
    return {
        "events": [{**part, "scope": {"turnId": turn_id}}],
        "history": {"append": [{"content": text, "role": "assistant"}]},
        "turn": view["turn"],
    }
