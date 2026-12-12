"""Advancing the session projection a session keeps in its state, one stored line at a time.

Port of ``kernel/projection.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Final

from eve_python.kernel.session_state import SESSION_STATE_KEYS
from eve_python.protocol.projection import SessionProjection, fold_session
from eve_python.protocol.projection.fold import copy_view, fold_line

SESSION_PROJECTION_STATE_KEY: Final = SESSION_STATE_KEYS["sessionProjection"]


def advance_projection(
    projection: SessionProjection,
    line: Mapping[str, Any],
    position: int,
    events: Sequence[Mapping[str, Any]],
) -> SessionProjection:
    """Returns ``projection`` itself for a line at a position already folded."""
    if position < projection["view"]["position"]:
        return projection
    if "facts" in line:
        next_view = copy_view(projection["view"])
        fold_line(next_view, line, position, retention="operational")
    else:
        next_view = {
            **projection["view"],
            "position": max(projection["view"]["position"], position + 1),
        }
    advanced: SessionProjection = {**projection, "view": next_view}  # type: ignore[typeddict-item]
    return fold_session(advanced, events)


def save_projection[S: Mapping[str, Any]](session: S, projection: SessionProjection) -> S:
    out: Any = {
        **session,
        "state": {**(session.get("state") or {}), SESSION_PROJECTION_STATE_KEY: projection},
    }
    return out
