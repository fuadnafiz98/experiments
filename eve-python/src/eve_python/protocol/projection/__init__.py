"""The session projection: folding a stream into tables, and selectors over them.

Ports the parts of ``protocol/session-projection/`` (upstream-eve/packages/eve/src) that the
stream contract checker uses: ``tables.ts``, ``tree.ts``, ``fold.ts`` and ``selectors.ts``.
"""

from eve_python.protocol.projection.fold import (
    copy_view,
    empty_previews,
    empty_session_view,
    fold_line,
    fold_lines,
    fold_received_event,
)
from eve_python.protocol.projection.selectors import (
    active_turn,
    interaction_owner,
    open_interactions,
    open_work,
    subject_turn,
    waiting,
)
from eve_python.protocol.projection.tables import SessionPreviews, SessionView
from eve_python.protocol.projection.tree import Ref, is_open, open_under, ref_of, row_of, scope_of

__all__ = [
    "Ref",
    "SessionPreviews",
    "SessionView",
    "active_turn",
    "copy_view",
    "empty_previews",
    "empty_session_view",
    "fold_line",
    "fold_lines",
    "fold_received_event",
    "interaction_owner",
    "is_open",
    "open_interactions",
    "open_under",
    "open_work",
    "ref_of",
    "row_of",
    "scope_of",
    "subject_turn",
    "waiting",
]
