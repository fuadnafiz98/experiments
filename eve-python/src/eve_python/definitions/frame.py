"""The session frame dynamic values and harness stages read.

Port of ``definitions/frame.ts`` (upstream-eve/packages/eve/src). The frame is a dict with eve's
keys: ``channel``, ``conversation``?, ``now`` (a ``datetime``), ``session``, ``turn`` and
``view``. eve's ``view`` is an opaque immutable snapshot (``snapshotOf``); here it is the session
tables, which callers must not mutate.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from eve_python.context.conversation_context import (
    ConversationContextKey,
    normalize_instrumentation_channel_kind,
)
from eve_python.context.key import resolve_key
from eve_python.context.key_names import CHANNEL_CONTEXT_KEY_NAME
from eve_python.context.keys import (
    ChannelInstrumentationKey,
    ContinuationTokenKey,
    ParentSessionKey,
    SessionIdKey,
    SessionPredecessorKey,
)
from eve_python.context.session_schedule import read_session_schedule
from eve_python.context.turn_authority import session_auth_summary
from eve_python.definitions.turn import latest_turn
from eve_python.harness.session_machine.current import current_view


def channel_of(ctx: Any) -> dict[str, Any]:
    channel_key = resolve_key(CHANNEL_CONTEXT_KEY_NAME)
    adapter = None if channel_key is None else ctx.get(channel_key)
    instrumentation = ctx.get(ChannelInstrumentationKey)
    raw_kind = (instrumentation or {}).get("kind")
    if raw_kind is None and adapter is not None:
        raw_kind = (
            getattr(adapter, "kind", None)
            or (adapter.get("kind") if isinstance(adapter, dict) else None)
            or "unknown"
        )
    return {
        "continuationToken": ctx.get(ContinuationTokenKey),
        "kind": normalize_instrumentation_channel_kind(raw_kind),
        "metadata": (instrumentation or {}).get("metadata") or {},
    }


def _parse_at(at: Any) -> datetime:
    if isinstance(at, str):
        return datetime.fromisoformat(at.replace("Z", "+00:00"))
    return datetime.fromtimestamp((at or 0) / 1000, UTC)


def session_frame_of(
    ctx: Any, *, view: dict[str, Any] | None = None, at: str | None = None
) -> dict[str, Any]:
    id = ctx.get(SessionIdKey)
    if not isinstance(id, str) or len(id) == 0:
        raise ValueError("Reaction state requires a session ID.")
    conversation = ctx.get(ConversationContextKey)
    parent = ctx.get(ParentSessionKey)
    tables = view if view is not None else current_view(ctx)
    reactions_key = resolve_key("eve.reactions")
    reactions = None if reactions_key is None else ctx.get(reactions_key)
    when = (
        at
        if at is not None
        else (reactions or {}).get("at")
        if (reactions or {}).get("at") is not None
        else tables["session"].get("startedAt")
    )
    session: dict[str, Any] = {"auth": session_auth_summary(ctx), "id": id}
    if parent is not None:
        session["parent"] = parent
    session["predecessor"] = ctx.get(SessionPredecessorKey)
    session["schedule"] = read_session_schedule(ctx)
    frame: dict[str, Any] = {"channel": channel_of(ctx)}
    if conversation is not None:
        frame["conversation"] = conversation
    frame["now"] = _parse_at(when)
    frame["session"] = session
    frame["turn"] = latest_turn(tables)
    frame["view"] = tables
    return frame
