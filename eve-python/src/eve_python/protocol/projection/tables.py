"""The session view: one table per entity family, folded from the stream.

Port of ``protocol/session-projection/tables.ts`` (upstream-eve/packages/eve/src).

Rows are plain dicts holding the fields of the facts that introduced and updated them, in
eve's camelCase, plus ``status``, ``introducedAt``/``startedAt`` (position and time of the line
that introduced the row) and ``closedAt``/``endedAt`` once it ended. Rows are replaced, never
mutated, so a shallow copy of the view (``copy_view``) is independent of the original.
"""

from typing import Any, NotRequired, TypedDict

type Row = dict[str, Any]
type Table = dict[str, Row]


class SessionRow(TypedDict):
    status: str
    """``new``, ``open`` or ``ended``."""
    turnCount: int
    startedAt: NotRequired[str]
    parent: NotRequired[dict[str, str]]
    runtime: NotRequired[dict[str, Any]]
    outcome: NotRequired[str]
    cause: NotRequired[dict[str, str]]
    error: NotRequired[dict[str, Any]]
    latestTurnId: NotRequired[str]
    closedAt: NotRequired[int]
    endedAt: NotRequired[str]


class UsageTotals(TypedDict):
    total: dict[str, Any]
    byKind: dict[str, dict[str, Any]]


class SessionView(TypedDict):
    position: int
    """The position of the next line to fold."""
    session: SessionRow
    deliveries: Table
    turns: Table
    runs: Table
    parts: Table
    calls: Table
    tasks: Table
    interactions: Table
    responses: Table
    children: Table
    changes: Table
    data: list[Row]
    usage: UsageTotals
    selection: NotRequired[dict[str, str] | None]


class SessionPreviews(TypedDict):
    """What progress records previewed, for parts and calls not yet complete."""

    parts: Table
    calls: Table


TABLE_NAMES = (
    "deliveries",
    "turns",
    "runs",
    "parts",
    "calls",
    "tasks",
    "interactions",
    "responses",
    "children",
    "changes",
)
