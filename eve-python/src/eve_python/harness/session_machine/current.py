"""The live session projection a step keeps per context, and folding what it publishes into it.

Port of ``harness/session-machine/current.ts`` (upstream-eve/packages/eve/src). eve keys the
live projections by the context object in a ``WeakMap``; here a ``WeakKeyDictionary``.
"""

from __future__ import annotations

import weakref
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, Protocol

from eve_python.context.container import context_storage
from eve_python.harness.publication import events_of
from eve_python.harness.session_machine.cascade import cascade
from eve_python.harness.session_machine.commit import commit_of
from eve_python.harness.session_machine.view import stored_projection
from eve_python.harness.types import SessionEvent, SessionPublication
from eve_python.kernel.projection import advance_projection, save_projection
from eve_python.protocol.events.checker_hook import check_stream_line_if_registered
from eve_python.protocol.lines import lines_of
from eve_python.protocol.projection import SessionProjection
from eve_python.protocol.projection.tables import SessionView as PublicSessionView
from eve_python.shared.dev_checks import checks_session_events

advance = advance_projection

__all__ = [
    "StepProjection",
    "advance",
    "applied_session",
    "check_folded_line",
    "current_projection",
    "current_view",
    "ensure_session_projection",
    "enter_session_projection",
    "enter_session_projection_at",
    "entered_view",
    "fold_publication",
    "fold_published_events",
    "live_projection",
    "next_line_position",
    "projection_for",
    "record_applied_session",
    "record_published_line",
    "save_projection",
    "save_session_projection",
    "step_projection",
]


def iso_now() -> str:
    """``new Date().toISOString()``."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def check_folded_line(view: PublicSessionView, line: Mapping[str, Any], position: int) -> None:
    if not checks_session_events() or "facts" not in line:
        return
    check_stream_line_if_registered(view, line, position)


class _Live:
    __slots__ = ("projection",)

    def __init__(self, projection: SessionProjection) -> None:
        self.projection = projection


_live_projections: weakref.WeakKeyDictionary[Any, _Live] = weakref.WeakKeyDictionary()
_applied_sessions: weakref.WeakKeyDictionary[Any, Mapping[str, Any]] = weakref.WeakKeyDictionary()


def enter_session_projection(ctx: Any, state: Mapping[str, Any] | None) -> None:
    _live_projections[ctx] = _Live(stored_projection(state))


def enter_session_projection_at(ctx: Any, projection: SessionProjection | None) -> None:
    _live_projections[ctx] = _Live(
        projection if projection is not None else stored_projection(None)
    )


def ensure_session_projection(ctx: Any, state: Mapping[str, Any] | None) -> None:
    if ctx not in _live_projections:
        enter_session_projection(ctx, state)


def live_projection(ctx: Any | None) -> SessionProjection | None:
    if ctx is None:
        return None
    live = _live_projections.get(ctx)
    return None if live is None else live.projection


def current_projection(ctx: Any | None) -> SessionProjection:
    live = None if ctx is None else _live_projections.get(ctx)
    if live is None:
        raise RuntimeError("Session lifecycle requires an initialized projection.")
    return live.projection


def projection_for(ctx: Any, state: Mapping[str, Any] | None) -> SessionProjection:
    live = _live_projections.get(ctx)
    return live.projection if live is not None else stored_projection(state)


def next_line_position(ctx: Any) -> int:
    position: int = current_projection(ctx)["view"]["position"]
    return position


def record_published_line(
    ctx: Any, line: Mapping[str, Any], position: int, events: Sequence[SessionEvent]
) -> None:
    live = _live_projections.get(ctx)
    if live is None:
        raise RuntimeError("Session publication requires an initialized projection.")
    live.projection = advance_projection(live.projection, line, position, events)


def entered_view(ctx: Any) -> PublicSessionView | None:
    live = _live_projections.get(ctx)
    return None if live is None else live.projection["view"]


_CURRENT: Any = object()


def current_view(ctx: Any = _CURRENT) -> PublicSessionView:
    if ctx is _CURRENT:
        ctx = context_storage.get_store()
    return current_projection(ctx)["view"]


def record_applied_session(ctx: Any, session: Mapping[str, Any]) -> None:
    _applied_sessions[ctx] = session


def applied_session(ctx: Any) -> Any:
    return _applied_sessions.get(ctx)


def save_session_projection[T: Mapping[str, Any]](session: T, ctx: Any) -> T:
    return save_projection(session, current_projection(ctx))


class StepProjection(Protocol):
    def read(self) -> SessionProjection: ...
    def record(self, publication: SessionPublication) -> None: ...


class _StepProjection:
    def __init__(self, ctx: Any) -> None:
        self._ctx = ctx

    def read(self) -> SessionProjection:
        return current_projection(self._ctx)

    def record(self, publication: SessionPublication) -> None:
        fold_publication(self._ctx, publication)


def step_projection(ctx: Any, state: Mapping[str, Any] | None) -> StepProjection:
    ensure_session_projection(ctx, state)
    return _StepProjection(ctx)


def fold_publication(ctx: Any, publication: SessionPublication) -> SessionPublication:
    live = _live_projections.get(ctx)
    if live is None:
        raise RuntimeError("Session lifecycle requires an initialized projection.")
    events = cascade(live.projection["view"], events_of(publication))
    live.projection = _fold_cascaded_events(live.projection, events, iso_now())
    return commit_of(events) if isinstance(publication, list) else publication


def fold_published_events(
    projection: SessionProjection, events: Sequence[SessionEvent], timestamp: str
) -> SessionProjection:
    return _fold_cascaded_events(projection, cascade(projection["view"], events), timestamp)


def _fold_cascaded_events(
    projection: SessionProjection, events: Sequence[SessionEvent], timestamp: str
) -> SessionProjection:
    current = projection
    for line in lines_of(events, timestamp):
        position: int = current["view"]["position"]
        check_folded_line(current["view"], line, position)
        line_events = line["facts"] if "facts" in line else [line["progress"]]  # type: ignore[typeddict-item]
        current = advance_projection(current, line, position, line_events)
    return current
