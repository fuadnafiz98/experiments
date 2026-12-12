"""Folding received events, grouped by line, into a session view.

Port of ``protocol/session-projection/fold-events.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, TypedDict

from eve_python.protocol.events.catalog import is_progress_type
from eve_python.protocol.projection.fold import (
    KeepFilter,
    Retention,
    empty_previews,
    empty_session_view,
    fold_line,
    fold_received_event,
)
from eve_python.protocol.projection.tables import SessionPreviews, SessionView


def fold_events[TEvent: Mapping[str, Any]](
    view: SessionView,
    events: Sequence[TEvent],
    *,
    retention: Retention | None = None,
    keep: KeepFilter | None = None,
    previews: SessionPreviews | None = None,
) -> list[TEvent]:
    """Folds whole lines into ``view`` and returns the events of a trailing unfinished line."""
    start = 0
    while start < len(events):
        line = events[start]["meta"]["position"]["line"]
        end = start + 1
        while end < len(events) and events[end]["meta"]["position"]["line"] == line:
            end += 1
        group = events[start:end]
        last = group[-1]
        if last["meta"].get("endOfLine") is False:
            return list(events[start:])

        def trailing(event: Mapping[str, Any]) -> bool:
            return is_progress_type(event["type"]) and event["meta"]["position"]["index"] > 0

        committed = [event for event in group if not trailing(event)]
        if len(committed) > 0:
            first = committed[0]
            stored: dict[str, Any] = (
                {"progress": first}
                if len(committed) == 1 and is_progress_type(first["type"])
                else {"at": first["meta"]["at"], "facts": committed}
            )
            fold_line(view, stored, line, retention=retention, keep=keep, previews=previews)
        for event in group:
            if trailing(event):
                fold_received_event(view, event, previews)
        start = end
    return []


class ViewOfEvents(TypedDict):
    view: SessionView
    previews: SessionPreviews


def view_of_events(events: Sequence[Mapping[str, Any]]) -> ViewOfEvents:
    view = empty_session_view()
    previews = empty_previews()
    fold_events(view, events, previews=previews)
    return {"previews": previews, "view": view}
