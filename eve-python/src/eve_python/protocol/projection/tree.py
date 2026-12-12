"""The ownership tree of a session view: which entity each row belongs to.

Port of ``protocol/session-projection/tree.ts`` (upstream-eve/packages/eve/src).
"""

from collections.abc import Mapping
from typing import Any, Literal, NamedTuple

from eve_python.protocol.projection.tables import Row, SessionView

Family = Literal[
    "turn", "run", "change", "call", "task", "interaction", "response", "delivery", "child", "part"
]


class Ref(NamedTuple):
    family: Family
    id: str


TABLES: dict[Family, str] = {
    "call": "calls",
    "change": "changes",
    "child": "children",
    "delivery": "deliveries",
    "interaction": "interactions",
    "part": "parts",
    "response": "responses",
    "run": "runs",
    "task": "tasks",
    "turn": "turns",
}

CLOSABLE: tuple[Family, ...] = (
    "interaction",
    "response",
    "call",
    "run",
    "task",
    "change",
    "delivery",
    "turn",
)


def table_of(family: Family) -> str:
    return TABLES[family]


def rows_of(view: SessionView, family: Family) -> dict[str, Row]:
    table: dict[str, Row] = view[TABLES[family]]  # type: ignore[literal-required]
    return table


def row_of(view: SessionView, family: Family, id: str) -> Row | None:
    return rows_of(view, family).get(id)


def ref_of(keyed: object) -> Ref | None:
    """The entity a single-key dict such as ``{"runId": ...}`` names."""
    if not isinstance(keyed, Mapping):
        return None
    if "turnId" in keyed:
        return Ref("turn", keyed["turnId"])
    if "runId" in keyed:
        return Ref("run", keyed["runId"])
    if "changeId" in keyed:
        return Ref("change", keyed["changeId"])
    if "callId" in keyed:
        return Ref("call", keyed["callId"])
    if "taskId" in keyed:
        return Ref("task", keyed["taskId"])
    if "responseId" in keyed:
        return Ref("response", keyed["responseId"])
    if "interactionId" in keyed:
        return Ref("interaction", keyed["interactionId"])
    return None


def _get(row: Row | None, key: str) -> Any:
    return None if row is None else row.get(key)


def parent_of(view: SessionView, ref: Ref) -> Ref | None:
    family = ref.family
    if family == "run":
        return ref_of(_get(row_of(view, "run", ref.id), "owner"))
    if family == "change":
        turn_id = _get(row_of(view, "change", ref.id), "turnId")
        return None if turn_id is None else Ref("turn", turn_id)
    if family == "call":
        row = row_of(view, "call", ref.id)
        if row is None:
            return None
        if row.get("taskId") is not None:
            return Ref("task", row["taskId"])
        made_by = ref_of(row.get("owner"))
        if made_by is None or made_by.family != "run":
            return made_by
        run = row_of(view, "run", made_by.id)
        if run is not None and run.get("status") == "settled" and run.get("outcome") == "completed":
            return ref_of(run.get("owner"))
        return made_by
    if family == "interaction":
        return ref_of(_get(row_of(view, "interaction", ref.id), "subject"))
    if family == "response":
        interaction_id = _get(row_of(view, "response", ref.id), "interactionId")
        return None if interaction_id is None else Ref("interaction", interaction_id)
    if family == "delivery":
        row = row_of(view, "delivery", ref.id)
        if row is not None and row.get("status") == "consumed" and row.get("turnId") is not None:
            return Ref("turn", row["turnId"])
        return None
    if family == "child":
        return ref_of(_get(row_of(view, "child", ref.id), "owner"))
    if family == "part":
        row = row_of(view, "part", ref.id)
        if row is not None and row.get("runId") is not None:
            return Ref("run", row["runId"])
        if row is None or row.get("turnId") is None:
            return None
        return Ref("turn", row["turnId"])
    return None


def ancestors(view: SessionView, ref: Ref) -> list[Ref]:
    found: list[Ref] = []
    seen = {ref}
    current = parent_of(view, ref)
    while current is not None and current not in seen:
        seen.add(current)
        found.append(current)
        current = parent_of(view, current)
    return found


def owner_of(view: SessionView, ref: Ref, family: Family) -> str | None:
    if ref.family == family:
        return ref.id
    for owner in ancestors(view, ref):
        if owner.family == family:
            return owner.id
    return None


def is_open(view: SessionView, ref: Ref) -> bool:
    status = _get(row_of(view, ref.family, ref.id), "status")
    return status is not None and status not in ("settled", "ended")


def open_under(view: SessionView, owner: Ref | Literal["session"]) -> list[Ref]:
    """Every open entity under ``owner`` (or in the session), deepest and latest first."""
    found: list[tuple[int, int, Ref]] = []
    for family in CLOSABLE:
        for id, row in rows_of(view, family).items():
            ref = Ref(family, id)
            if not is_open(view, ref):
                continue
            above = ancestors(view, ref)
            if owner != "session" and owner not in above:
                continue
            found.append((len(above), row.get("introducedAt", 0), ref))
    found.sort(key=lambda entry: (-entry[0], -entry[1]))
    return [entry[2] for entry in found]


def scope_of(view: SessionView, ref: Ref) -> dict[str, str]:
    """The scope a publisher stamps on a fact about ``ref``: its turn, task, run and change."""
    scope: dict[str, str] = {}
    for owner in [ref, *ancestors(view, ref)]:
        if owner.family == "turn":
            scope.setdefault("turnId", owner.id)
        elif owner.family == "task":
            scope.setdefault("taskId", owner.id)
        elif owner.family == "run":
            scope.setdefault("runId", owner.id)
        elif owner.family == "change":
            scope.setdefault("changeId", owner.id)
    made_by = ref_of(_get(row_of(view, "call", ref.id), "owner")) if ref.family == "call" else None
    if made_by is not None:
        if made_by.family == "run":
            scope.setdefault("runId", made_by.id)
        if "turnId" not in scope:
            turn_id = owner_of(view, made_by, "turn")
            if turn_id is not None:
                scope["turnId"] = turn_id
    return scope


def turn_of(view: SessionView, ref: Ref) -> str | None:
    scope = scope_of(view, ref)
    if "turnId" in scope or "taskId" not in scope:
        return scope.get("turnId")
    task = row_of(view, "task", scope["taskId"])
    started_by = None if task is None else task["startedBy"]["callId"]
    if started_by is None:
        return None
    return scope_of(view, Ref("call", started_by)).get("turnId")
