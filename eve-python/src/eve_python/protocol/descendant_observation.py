"""Coordinates of a descendant session's stream, read through its ancestors.

Port of ``protocol/descendant-observation.ts`` (upstream-eve/packages/eve/src), with the path
check of ``eve-channel/descendant-stream.ts`` (``parseDescendantPath``), which the
``GET /eve/v1/session/:id/descendants/stream?children=...`` route applies.

A path is a JSON array of hops ``{"sessionId", "position"}``, from the root's child down. Each
hop's ``position`` is the line of its parent's stream that holds the ``child.opened`` fact for
``sessionId``; the server reads that line to verify the hop, so coordinates are data, not trust.
"""

import json
from typing import Final, NamedTuple

from eve_python.protocol.events.json import js_stringify

DESCENDANT_MAX_DEPTH: Final = 8
DESCENDANT_MAX_SESSIONS: Final = 128
DESCENDANT_MAX_READS: Final = 8
DESCENDANT_PATH_MAX_LENGTH: Final = 4096
"""The longest ``children`` query value the route accepts, in characters."""

EVE_OBSERVATION_KEY_HEADER: Final = "x-eve-observation-key"

_MAX_SAFE_INTEGER = 2**53 - 1


class DescendantHop(NamedTuple):
    session_id: str
    position: int


def local_observation_key(session_id: str) -> str:
    """``JSON.stringify(["local", sessionId])``."""
    return js_stringify(["local", session_id])


def remote_observation_key(parent_id: str, child_id: str, key: str) -> str:
    """The key of a child served by a remote agent: ``["remote", parent, child, key]``."""
    return js_stringify(["remote", parent_id, child_id, key])


def parse_descendant_path(raw: str | None) -> list[DescendantHop] | None:
    """The hops of a ``children`` query value, or ``None`` when it is invalid (the route then
    answers ``400 {"error": "Invalid descendant path.", "ok": false}``)."""
    if raw is None or len(raw) > DESCENDANT_PATH_MAX_LENGTH:
        return None
    try:
        value = json.loads(raw)
    except ValueError:
        return None
    if not isinstance(value, list) or not value or len(value) > DESCENDANT_MAX_DEPTH:
        return None
    hops: list[DescendantHop] = []
    for hop in value:
        if not isinstance(hop, dict):
            return None
        session_id = hop.get("sessionId")
        position = hop.get("position")
        if not isinstance(session_id, str) or not 0 < len(session_id) <= 256:
            return None
        if isinstance(position, bool) or not isinstance(position, int | float):
            return None
        if position != int(position) or not 0 <= position <= _MAX_SAFE_INTEGER:
            return None
        hops.append(DescendantHop(session_id, int(position)))
    return hops


def descendant_unavailable_body(code: str = "descendant_unavailable") -> dict[str, object]:
    """The body of the route's refusals: ``404`` by default, ``422`` with ``cycle`` or
    ``unsupported``, ``410`` with ``session_expired``."""
    return {"ok": False, "code": code, "error": "Descendant history is unavailable."}
