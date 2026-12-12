"""The session projection: folding a stream into tables, and selectors over them.

Ports the parts of ``protocol/session-projection/`` (upstream-eve/packages/eve/src) that the
stream contract checker uses: ``tables.ts``, ``tree.ts``, ``fold.ts`` and ``selectors.ts``; and
``protocol/session-projection.ts`` itself (the stored ``SessionProjection``: the view plus run and
change counters, at the end of this module).
"""

import re
from collections.abc import Mapping, Sequence
from typing import Any, NotRequired, TypedDict

# Load the events package first: ``fold`` imports ``events.catalog``, and ``events/__init__``
# imports the checker, which imports ``fold``. Starting from here would see ``fold`` half-built.
import eve_python.protocol.events  # noqa: F401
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
    "SessionProjection",
    "SessionView",
    "UsageWindow",
    "active_turn",
    "active_turn_id_of",
    "copy_view",
    "empty_previews",
    "empty_session_view",
    "fold_line",
    "fold_lines",
    "fold_received_event",
    "fold_session",
    "initial_session_projection",
    "interaction_owner",
    "is_open",
    "latest_turn_id_of",
    "next_change_id",
    "next_run_id",
    "open_interactions",
    "open_run_of",
    "open_under",
    "open_work",
    "ref_of",
    "row_of",
    "run_turn_id",
    "scope_of",
    "subject_turn",
    "turn_coordinates",
    "turn_coordinates_of",
    "waiting",
]


# --- protocol/session-projection.ts ---


class SessionProjectionCounters(TypedDict):
    runs: int
    changes: int


class UsageWindow(TypedDict):
    interactionId: str
    index: int
    start: dict[str, Any]


class SessionProjection(TypedDict):
    view: SessionView
    counters: SessionProjectionCounters
    outputStarted: NotRequired[str]
    usageWindow: NotRequired[UsageWindow]


def initial_session_projection() -> SessionProjection:
    return {"counters": {"changes": 0, "runs": 0}, "view": empty_session_view()}


def fold_session[S: Mapping[str, Any]](state: S, events: Sequence[Mapping[str, Any]]) -> S:
    """Advances the counters, the usage window and ``outputStarted`` over ``events`` (whose
    facts are already folded into ``state["view"]``)."""
    out: Any = state
    settled: dict[str, None] = {}
    for event in events:
        type = event.get("type")
        data = event.get("data") or {}
        if type == "model.requested":
            out = {**out, "counters": {**out["counters"], "runs": out["counters"]["runs"] + 1}}
        elif type == "context.started":
            out = {
                **out,
                "counters": {**out["counters"], "changes": out["counters"]["changes"] + 1},
            }
        elif type == "interaction.settled":
            row = out["view"]["interactions"].get(data.get("interactionId"))
            if (
                row is None
                or row["request"].get("kind") != "budget"
                or row.get("origin") is not None
                or "turnId" not in row["subject"]
                or row.get("outcome") != "accepted"
                or data.get("outcome") != "accepted"
                or row.get("closedAt") != out["view"]["position"] - 1
                or row["interactionId"] in settled
            ):
                continue
            settled[row["interactionId"]] = None
            window = out.get("usageWindow")
            out = {
                **out,
                "usageWindow": {
                    "interactionId": row["interactionId"],
                    "index": (window["index"] if window is not None else 0) + 1,
                    "start": out["view"]["usage"]["total"],
                },
            }
        elif type == "content.delta":
            if data.get("kind") == "text" and len(data.get("delta", "")) > 0:
                out = _mark_output_started(out, (event.get("scope") or {}).get("runId"))
        elif type == "content.completed":
            kind = data.get("kind")
            value = data.get("value")
            if kind == "result" or (kind == "text" and isinstance(value, str) and len(value) > 0):
                out = _mark_output_started(out, data.get("runId"))
    result: S = out
    return result


def _mark_output_started(state: Any, run_id: str | None) -> Any:
    turn_id = active_turn_id_of(state) if run_id is None else run_turn_id(state, run_id)
    if turn_id is None or state.get("outputStarted") == turn_id:
        return state
    return {**state, "outputStarted": turn_id}


def active_turn_id_of(state: Mapping[str, Any]) -> str | None:
    row = active_turn(state["view"])
    return None if row is None else row["turnId"]


def latest_turn_id_of(state: Mapping[str, Any]) -> str | None:
    latest: str | None = state["view"]["session"].get("latestTurnId")
    return latest


def run_turn_id(state: Mapping[str, Any], run_id: str) -> str | None:
    run = state["view"]["runs"].get(run_id)
    owner = None if run is None else run.get("owner")
    if owner is not None and "turnId" in owner:
        turn_id: str = owner["turnId"]
        return turn_id
    return None


def next_run_id(state: Mapping[str, Any]) -> str:
    return f"run_{state['counters']['runs']}"


def next_change_id(state: Mapping[str, Any]) -> str:
    return f"change_{state['counters']['changes']}"


def open_run_of(state: Mapping[str, Any], turn_id: str) -> str | None:
    found: tuple[str, int] | None = None
    for run in state["view"]["runs"].values():
        owner = run["owner"]
        if run["status"] == "settled" or "turnId" not in owner or owner["turnId"] != turn_id:
            continue
        step = run.get("step")
        step = 0 if step is None else step
        if found is None or step >= found[1]:
            found = (run["runId"], step)
    return None if found is None else found[0]


_TURN_SEQUENCE = re.compile(r"^turn_(\d+)$")


def _turn_sequence(turn_id: str) -> int | None:
    match = _TURN_SEQUENCE.match(turn_id)
    return None if match is None else int(match.group(1))


class TurnCoordinates(TypedDict):
    sequence: int
    stepIndex: int
    turnId: str


def turn_coordinates(state: Mapping[str, Any]) -> TurnCoordinates:
    turn_id = active_turn_id_of(state)
    if turn_id is not None:
        return turn_coordinates_of(state, turn_id)
    sequence: int = state["view"]["session"]["turnCount"]
    return {"sequence": sequence, "stepIndex": 0, "turnId": f"turn_{sequence}"}


def turn_coordinates_of(state: Mapping[str, Any], turn_id: str) -> TurnCoordinates:
    turn = state["view"]["turns"].get(turn_id)
    runs = (turn.get("runs") if turn is not None else None) or 0
    session = state["view"]["session"]
    turn_count: int = session["turnCount"]
    latest = max(0, turn_count - 1) if turn_id == session.get("latestTurnId") else None
    if latest is not None:
        sequence = latest
    else:
        parsed = _turn_sequence(turn_id)
        sequence = parsed if parsed is not None else max(0, turn_count - 1)
    return {"sequence": sequence, "stepIndex": max(0, runs - 1), "turnId": turn_id}
