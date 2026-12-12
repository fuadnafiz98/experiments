"""Folding a session stream into its view.

Port of ``protocol/session-projection/fold.ts`` (upstream-eve/packages/eve/src).

``fold_line`` folds one stored line; ``fold_received_event`` folds one event as a reader read it
back (with ``meta``). Facts a view cannot apply (an unknown type, an update of a closed row, a
terminal without an outcome) are skipped, never raised: the checker reports them. With
``retention="operational"`` the view drops closed rows no open work or live turn needs.
"""

from collections.abc import Callable, Iterable, Mapping
from typing import Any, Literal

from eve_python.protocol.events.catalog import FACT_CATALOG, is_fact_type, is_progress_type
from eve_python.protocol.events.json import is_object, js_length, js_stringify
from eve_python.protocol.projection.tables import Row, SessionPreviews, SessionView, UsageTotals
from eve_python.protocol.projection.tree import (
    Family,
    Ref,
    is_open,
    parent_of,
    ref_of,
    rows_of,
    table_of,
    turn_of,
)

Retention = Literal["complete", "operational"]
KeepFilter = Callable[[str, str], bool]

_ZERO: dict[str, Any] = {
    "cacheReadTokens": 0,
    "cacheWriteTokens": 0,
    "inputTokens": 0,
    "outputTokens": 0,
}


def empty_session_view() -> SessionView:
    return {
        "calls": {},
        "changes": {},
        "children": {},
        "data": [],
        "deliveries": {},
        "interactions": {},
        "parts": {},
        "position": 0,
        "responses": {},
        "runs": {},
        "session": {"status": "new", "turnCount": 0},
        "tasks": {},
        "turns": {},
        "usage": {"byKind": {}, "total": dict(_ZERO)},
    }


def empty_previews() -> SessionPreviews:
    return {"calls": {}, "parts": {}}


def copy_view(view: SessionView) -> SessionView:
    """A copy whose tables can change without changing ``view``. Rows are shared: never
    mutate a row in place."""
    out: SessionView = {**view}  # type: ignore[typeddict-item]
    for name in (
        "calls",
        "changes",
        "children",
        "deliveries",
        "interactions",
        "parts",
        "responses",
        "runs",
        "tasks",
        "turns",
    ):
        out[name] = dict(view[name])  # type: ignore[literal-required]
    out["data"] = list(view.get("data", []))
    return out


def fold_line(
    view: SessionView,
    line: Mapping[str, Any],
    position: int,
    *,
    retention: Retention | None = None,
    keep: KeepFilter | None = None,
    previews: SessionPreviews | None = None,
) -> None:
    if position < view["position"]:
        return
    if retention == "operational":
        _prune(view, keep)
    view["position"] = position + 1
    if "progress" in line:
        if previews is not None:
            _fold_progress(view, previews, line["progress"])
        return
    facts = line.get("facts")
    if not isinstance(facts, list):
        return
    for fact in facts:
        _fold_fact(view, previews, fact, line.get("at", ""), position)


def fold_lines(
    view: SessionView,
    lines: Iterable[Mapping[str, Any]],
    start_position: int,
    *,
    retention: Retention | None = None,
    keep: KeepFilter | None = None,
    previews: SessionPreviews | None = None,
) -> None:
    position = start_position
    for line in lines:
        fold_line(view, line, position, retention=retention, keep=keep, previews=previews)
        position += 1


def fold_received_event(
    view: SessionView, event: Mapping[str, Any], previews: SessionPreviews | None = None
) -> None:
    """Folds one event read back with ``meta`` (``position``, ``at``, ``endOfLine``)."""
    meta = event.get("meta") or {}
    position = meta.get("position") or {}
    line = position.get("line")
    if line is None:
        line = view["position"]
    type = event.get("type")
    trailing = (
        is_progress_type(type) and line == view["position"] - 1 and (position.get("index") or 0) > 0
    )
    if line < view["position"] and not trailing:
        return
    if is_fact_type(type):
        _fold_fact(view, previews, event, meta.get("at") or "", line)
    elif previews is not None and is_progress_type(type):
        _fold_progress(view, previews, event)
    if meta.get("endOfLine") is not False:
        view["position"] = line + 1


_LIFECYCLE: dict[str, dict[str, Any]] = {
    "call.requested": {"status": "requested", "table": "calls"},
    "call.settled": {"status": "settled", "table": "calls"},
    "call.started": {"from": "requested", "status": "running", "table": "calls"},
    "child.opened": {"table": "children"},
    "content.completed": {"table": "parts"},
    "context.settled": {"status": "settled", "table": "changes"},
    "context.started": {"status": "running", "table": "changes"},
    "delivery.admitted": {"status": "admitted", "table": "deliveries"},
    "delivery.consumed": {
        "from": "admitted",
        "omit": ("history",),
        "status": "consumed",
        "table": "deliveries",
    },
    "delivery.settled": {"status": "settled", "table": "deliveries"},
    "interaction.opened": {"status": "open", "table": "interactions"},
    "interaction.settled": {"status": "settled", "table": "interactions"},
    "model.requested": {"status": "requested", "table": "runs"},
    "model.settled": {"status": "settled", "table": "runs"},
    "model.started": {"status": "running", "table": "runs"},
    "response.admitted": {"from": "submitted", "status": "admitted", "table": "responses"},
    "response.settled": {"status": "settled", "table": "responses"},
    "response.submitted": {"status": "submitted", "table": "responses"},
    "task.ended": {"status": "ended", "table": "tasks"},
    "task.started": {"status": "running", "table": "tasks"},
    "turn.settled": {"rename": {"cause": "endedBy"}, "status": "settled", "table": "turns"},
    "turn.started": {"omit": ("trace",), "status": "running", "table": "turns"},
}

_FOLD_FIELDS = frozenset(
    {"introducedAt", "startedAt", "closedAt", "endedAt", "consumedAt", "step", "runs", "status"}
)


def _closed(row: Row) -> bool:
    return row.get("status") in ("settled", "ended")


def _fold_fact(
    view: SessionView,
    previews: SessionPreviews | None,
    raw: object,
    at: str,
    position: int,
) -> None:
    if not isinstance(raw, Mapping):
        return
    type = raw.get("type")
    data = raw.get("data")
    if not is_fact_type(type) or not isinstance(data, dict):
        return
    if view["session"]["status"] == "ended":
        return
    if type in ("model.requested", "call.requested", "child.opened") and not is_object(
        data.get("owner")
    ):
        return
    introduced = {"introducedAt": position, "startedAt": at}

    if _fold_lifecycle(view, raw, introduced, at, position):
        _fold_specifics(view, previews, raw, position)
        return

    if type == "session.started":
        if view["session"]["status"] != "new":
            return
        session: dict[str, Any] = {**view["session"]}
        for key in ("parent", "runtime"):
            if key in data:
                session[key] = data[key]
        session["startedAt"] = at
        session["status"] = "open"
        view["session"] = session  # type: ignore[typeddict-item]
        return
    if type == "session.ended":
        outcome = data.get("outcome")
        if not isinstance(outcome, str):
            return
        session = {**view["session"]}
        for key in ("cause", "error"):
            if key in data:
                session[key] = data[key]
        session.update(closedAt=position, endedAt=at, outcome=outcome, status="ended")
        view["session"] = session  # type: ignore[typeddict-item]
        return
    if type == "child.sent":
        child = view["children"].get(data.get("sessionId", ""))
        delivery_id = data.get("childDeliveryId")
        if child is None or any(
            sent["deliveryId"] == delivery_id for sent in child.get("deliveries") or []
        ):
            return
        view["children"][child["sessionId"]] = {
            **child,
            "deliveries": [
                *(child.get("deliveries") or []),
                {"callId": data.get("callId"), "deliveryId": delivery_id},
            ],
        }
        return
    if type == "data.emitted":
        _fold_data(view, raw, data, introduced, at, position)
        return
    if type == "usage.recorded":
        _fold_usage(view, data)
        return


def _fold_data(
    view: SessionView,
    raw: Mapping[str, Any],
    data: dict[str, Any],
    introduced: dict[str, Any],
    at: str,
    position: int,
) -> None:
    kind = data.get("kind")
    if not isinstance(kind, str) or not kind:
        return
    data_id = data.get("id")
    scope = raw.get("scope") or {}
    existing = view.get("data") or []
    index = -1
    if data_id is not None:
        for i, row in enumerate(existing):
            if (
                row.get("kind") == kind
                and row.get("id") == data_id
                and row.get("turnId") == scope.get("turnId")
            ):
                index = i
                break
    prev = None if index == -1 else existing[index]
    row = {
        "introducedAt": introduced["introducedAt"] if prev is None else prev["introducedAt"],
        "startedAt": introduced["startedAt"] if prev is None else prev["startedAt"],
    }
    if data_id is not None:
        row["id"] = data_id
    row["kind"] = kind
    for key in ("turnId", "taskId", "runId", "changeId"):
        if scope.get(key) is not None:
            row[key] = scope[key]
    row.update(updatedAt=position, updatedAtTime=at, value=data.get("value"))
    nxt = list(existing)
    if index == -1:
        nxt.append(row)
    else:
        nxt[index] = row
    view["data"] = nxt


def _fold_usage(view: SessionView, data: dict[str, Any]) -> None:
    kind = data.get("kind")
    owner = data.get("owner")
    spent = data.get("usage")
    if not isinstance(spent, dict):
        return
    view["usage"] = _add_to_totals(view["usage"], str(kind), spent)
    if not is_object(owner):
        return
    if "runId" in owner:
        run = view["runs"].get(owner["runId"])
        if run is not None:
            view["runs"][run["runId"]] = {**run, "usage": _add_usage(run.get("usage"), spent)}
    elif "callId" in owner:
        call = view["calls"].get(owner["callId"])
        if call is not None:
            view["calls"][call["callId"]] = {
                **call,
                "usage": _add_usage(call.get("usage"), spent),
            }


def _fold_lifecycle(
    view: SessionView,
    fact: Mapping[str, Any],
    introduced: dict[str, Any],
    at: str,
    position: int,
) -> bool:
    type = fact["type"]
    rule = _LIFECYCLE.get(type)
    if rule is None:
        return False
    descriptor = FACT_CATALOG[type]
    omit = rule.get("omit", ())
    rename = rule.get("rename", {})
    data: dict[str, Any] = {}
    for key, value in fact["data"].items():
        if key in _FOLD_FIELDS or key in omit:
            continue
        data[rename.get(key, key)] = value
    id = data.get(descriptor.id_field)
    if not isinstance(id, str):
        return False
    rows: dict[str, Row] = view[rule["table"]]  # type: ignore[literal-required]
    row = rows.get(id)
    if "status" in rule:
        data["status"] = rule["status"]
    role = descriptor.role
    if role in ("introduces", "complete"):
        if row is not None:
            return False
        rows[id] = {**introduced, **data}
        return True
    if role == "updates":
        if row is None:
            return False
        if "from" in rule:
            if row.get("status") != rule["from"]:
                return False
        elif _closed(row):
            return False
        rows[id] = {**row, **data}
        return True
    if role == "terminal":
        if row is None or _closed(row) or not isinstance(data.get("outcome"), str):
            return False
        rows[id] = {**row, **data, "closedAt": position, "endedAt": at}
        return True
    return False


def _fold_specifics(
    view: SessionView,
    previews: SessionPreviews | None,
    fact: Mapping[str, Any],
    position: int,
) -> None:
    type = fact["type"]
    data = fact["data"]
    if type == "delivery.consumed":
        row = view["deliveries"][data["deliveryId"]]
        view["deliveries"][row["deliveryId"]] = {**row, "consumedAt": position}
    elif type == "turn.started":
        view["session"] = {  # type: ignore[typeddict-item]
            **view["session"],
            "latestTurnId": data["turnId"],
            "turnCount": view["session"]["turnCount"] + 1,
        }
        view.pop("selection", None)
    elif type == "model.requested":
        owner = data["owner"]
        turn = view["turns"].get(owner["turnId"]) if "turnId" in owner else None
        if turn is None:
            return
        step = turn.get("runs") or 0
        view["turns"][turn["turnId"]] = {**turn, "runs": step + 1}
        run_id = data["runId"]
        view["runs"][run_id] = {**view["runs"][run_id], "step": step}
    elif type == "model.settled":
        run_id = data["runId"]
        if previews is not None:
            _drop_run_previews(view, previews, run_id)
        if data.get("outcome") != "abandoned":
            return
        run = view["runs"].get(run_id)
        owner = None if run is None else run.get("owner")
        turn = (
            view["turns"].get(owner["turnId"])
            if isinstance(owner, dict) and "turnId" in owner
            else None
        )
        if turn is None or turn.get("status") == "settled":
            return
        reply = turn.get("reply")
        if reply is not None and any(
            (view["parts"].get(pid) or {}).get("runId") == run_id for pid in reply
        ):
            view["turns"][turn["turnId"]] = {k: v for k, v in turn.items() if k != "reply"}
    elif type in ("call.requested", "call.settled"):
        if previews is not None:
            previews["calls"].pop(data["callId"], None)
    elif type == "content.completed":
        _fold_part(view, previews, fact)
    elif type == "task.started":
        call_id = data["startedBy"]["callId"]
        call = view["calls"].get(call_id)
        if call is not None and call.get("status") == "running" and call.get("taskId") is None:
            view["calls"][call_id] = {**call, "taskId": data["taskId"]}
    elif type == "context.settled":
        if data.get("outcome") == "completed" and "selects" in data:
            view["selection"] = data["selects"]


def _fold_part(
    view: SessionView, previews: SessionPreviews | None, fact: Mapping[str, Any]
) -> None:
    data = fact["data"]
    part_id = data["partId"]
    phase = data.get("phase")
    run_id = data.get("runId")
    if previews is not None:
        previews["parts"].pop(part_id, None)
    run = None if run_id is None else view["runs"].get(run_id)
    run_owner = None if run is None else run.get("owner")
    if run_id is None:
        turn_id = (fact.get("scope") or {}).get("turnId")
    else:
        turn_id = (
            run_owner["turnId"] if isinstance(run_owner, dict) and "turnId" in run_owner else None
        )
    if run_id is None and turn_id is not None:
        view["parts"][part_id] = {**view["parts"][part_id], "turnId": turn_id}
    turn = None if turn_id is None else view["turns"].get(turn_id)
    if phase == "reply" and turn is not None and turn.get("status") != "settled":
        same_step = [
            pid
            for pid in turn.get("reply") or []
            if pid in view["parts"] and view["parts"][pid].get("runId") == run_id
        ]
        view["turns"][turn["turnId"]] = {**turn, "reply": [*same_step, part_id]}


def _fold_progress(view: SessionView, previews: SessionPreviews, raw: object) -> None:
    if not isinstance(raw, Mapping):
        return
    type = raw.get("type")
    if not is_progress_type(type) or not isinstance(raw.get("data"), dict):
        return
    data: dict[str, Any] = raw["data"]
    if view["session"]["status"] == "ended":
        return
    scope = raw.get("scope") or {}
    if type == "content.delta":
        part_id: Any = data.get("partId")
        delta, kind = data.get("delta"), data.get("kind")
        if part_id in view["parts"] or not isinstance(delta, str):
            return
        preview = previews["parts"].get(part_id)
        if preview is not None:
            previews["parts"][part_id] = {**preview, "text": preview["text"] + delta}
        elif kind is not None:
            run_id = scope.get("runId")
            if run_id is not None and (view["runs"].get(run_id) or {}).get("status") == "settled":
                return
            previews["parts"][part_id] = {
                "kind": kind,
                "partId": part_id,
                "runId": run_id,
                "text": delta,
            }
    elif type == "call.input":
        call_id: Any = data.get("callId")
        delta = data.get("delta")
        kind, name = data.get("kind"), data.get("name")
        if call_id in view["calls"] or not isinstance(delta, str):
            return
        preview = previews["calls"].get(call_id)
        if preview is not None:
            previews["calls"][call_id] = {**preview, "input": preview["input"] + delta}
        elif name is not None:
            run_id = scope.get("runId")
            if run_id is not None and (view["runs"].get(run_id) or {}).get("status") == "settled":
                return
            announced: Row = {"callId": call_id, "input": delta, "name": name, "runId": run_id}
            if kind is not None:
                announced["kind"] = kind
            previews["calls"][call_id] = announced
    elif type == "call.progress":
        call_id = data["callId"] if isinstance(data.get("callId"), str) else ""
        call = view["calls"].get(call_id)
        if call is None or call.get("status") == "settled":
            return
        preview = previews["calls"].get(call_id)
        owner = call.get("owner") or {}
        entry: Row = {
            "callId": call_id,
            "input": "" if preview is None else preview["input"],
            "name": call["capability"]["name"],
            "output": data.get("output"),
            "runId": owner.get("runId"),
        }
        if data.get("label") is not None:
            entry["label"] = data["label"]
        previews["calls"][call_id] = entry


def _drop_run_previews(view: SessionView, previews: SessionPreviews, run_id: str) -> None:
    for part_id, preview in list(previews["parts"].items()):
        if preview.get("runId") == run_id:
            del previews["parts"][part_id]
    for call_id, preview in list(previews["calls"].items()):
        if preview.get("runId") == run_id and call_id not in view["calls"]:
            del previews["calls"][call_id]


_MAX_KEPT_VALUE_LENGTH = 16_384
_MAX_KEPT_DATA_ROWS = 64


def _prune(view: SessionView, keep: KeepFilter | None) -> None:
    pinned: set[str] = set()

    def pin_path(start: Ref | None) -> None:
        stack = [] if start is None else [start]
        while stack:
            ref = stack.pop()
            key = f"{table_of(ref.family)}:{ref.id}"
            if key in pinned:
                continue
            pinned.add(key)
            parent = parent_of(view, ref)
            if parent is not None:
                stack.append(parent)
            if ref.family == "call":
                made_by = ref_of((view["calls"].get(ref.id) or {}).get("owner"))
                if made_by is not None:
                    stack.append(made_by)

    families: tuple[Family, ...] = ("call", "run", "change", "interaction", "delivery")
    for family in families:
        for entity_id in list(rows_of(view, family)):
            if is_open(view, Ref(family, entity_id)):
                pin_path(Ref(family, entity_id))
    for row in view["responses"].values():
        if row.get("status") == "settled":
            continue
        pin_path(Ref("response", row["responseId"]))
        pin_path(Ref("delivery", row["deliveryId"]))
    turns = _live_turns(view)
    latest = view["session"].get("latestTurnId")
    latest_turn = None if latest is None else view["turns"].get(latest)
    for part_id in (latest_turn or {}).get("reply") or []:
        pinned.add(f"parts:{part_id}")

    def retained(family: Family, id: str) -> bool:
        table_name = table_of(family)
        if f"{table_name}:{id}" in pinned or (keep is not None and keep(table_name, id)):
            return True
        if family == "part":
            turn_id = None
        elif family == "delivery":
            turn_id = (view["deliveries"].get(id) or {}).get("turnId")
        else:
            turn_id = turn_of(view, Ref(family, id))
        return turn_id is not None and turn_id in turns

    def drop_where(family: Family, closed: Callable[[Row], bool]) -> None:
        rows = rows_of(view, family)
        for id in list(rows):
            if closed(rows[id]) and not retained(family, id):
                del rows[id]

    def is_settled(row: Row) -> bool:
        return row.get("status") == "settled"

    drop_where("delivery", is_settled)
    drop_where("turn", is_settled)
    drop_where("run", is_settled)
    drop_where("part", lambda _row: True)
    drop_where("call", is_settled)
    drop_where("task", lambda row: row.get("status") == "ended")
    drop_where("interaction", is_settled)
    drop_where("response", is_settled)
    drop_where("change", is_settled)
    for child_id, row in list(view["children"].items()):
        owner = row["owner"]
        found = (
            view["calls"].get(owner["callId"])
            if "callId" in owner
            else view["tasks"].get(owner.get("taskId", ""))
        )
        if found is None:
            del view["children"][child_id]
        elif "deliveries" in row:
            view["children"][child_id] = {k: v for k, v in row.items() if k != "deliveries"}
    for row in list(view["calls"].values()):
        if row.get("status") == "settled" and f"calls:{row['callId']}" not in pinned:
            _withhold_large(view, row)
    data_rows = view.get("data") or []
    if data_rows:

        def size(row: Row) -> int:
            return (
                js_length(row["kind"])
                + js_length(row.get("id") or "")
                + js_length(js_stringify(row.get("value")))
            )

        kept = []
        for row in data_rows:
            if size(row) > _MAX_KEPT_VALUE_LENGTH:
                continue
            if row.get("turnId") is not None:
                if row["turnId"] in turns:
                    kept.append(row)
            elif row.get("id") is not None:
                kept.append(row)
        session_rows = [row for row in kept if row.get("turnId") is None]
        turn_rows = [row for row in kept if row.get("turnId") is not None]

        def retain_latest(rows: list[Row]) -> list[Row]:
            if len(rows) <= _MAX_KEPT_DATA_ROWS:
                return rows
            return sorted(rows, key=lambda row: row["updatedAt"])[-_MAX_KEPT_DATA_ROWS:]

        if len(session_rows) > _MAX_KEPT_DATA_ROWS or len(turn_rows) > _MAX_KEPT_DATA_ROWS:
            keep_ids = {id(row) for row in retain_latest(session_rows)} | {
                id(row) for row in retain_latest(turn_rows)
            }
            view["data"] = [row for row in kept if id(row) in keep_ids]
        else:
            view["data"] = kept


def _live_turns(view: SessionView) -> set[str]:
    turns: set[str] = set()
    latest = view["session"].get("latestTurnId")
    if latest is not None:
        turns.add(latest)
    for row in view["calls"].values():
        if row.get("status") == "settled":
            continue
        turn_id = turn_of(view, Ref("call", row["callId"]))
        if turn_id is not None:
            turns.add(turn_id)
    return turns


def _withhold_large(view: SessionView, row: Row) -> None:
    def size(value: object) -> int:
        return 0 if value is None else js_length(js_stringify(value))

    input_size = size(row.get("input"))
    output_size = size(row.get("output"))
    if input_size <= _MAX_KEPT_VALUE_LENGTH and output_size <= _MAX_KEPT_VALUE_LENGTH:
        return
    nxt = {k: v for k, v in row.items() if k not in ("input", "output")}
    if input_size <= _MAX_KEPT_VALUE_LENGTH:
        if "input" in row:
            nxt["input"] = row["input"]
    else:
        nxt["inputRef"] = {"size": input_size, "mediaType": "application/json"}
    if output_size <= _MAX_KEPT_VALUE_LENGTH:
        if "output" in row:
            nxt["output"] = row["output"]
    else:
        nxt["outputRef"] = {"size": output_size, "mediaType": "application/json"}
    view["calls"][row["callId"]] = nxt


def _add_usage(a: dict[str, Any] | None, b: dict[str, Any]) -> dict[str, Any]:
    if a is None:
        return b
    total = {
        "cacheReadTokens": a["cacheReadTokens"] + b["cacheReadTokens"],
        "cacheWriteTokens": a["cacheWriteTokens"] + b["cacheWriteTokens"],
        "inputTokens": a["inputTokens"] + b["inputTokens"],
        "outputTokens": a["outputTokens"] + b["outputTokens"],
    }
    if a.get("costUsd") is not None or b.get("costUsd") is not None:
        total["costUsd"] = (a.get("costUsd") or 0) + (b.get("costUsd") or 0)
    return total


def _add_to_totals(totals: UsageTotals, kind: str, spent: dict[str, Any]) -> UsageTotals:
    return {
        "byKind": {**totals["byKind"], kind: _add_usage(totals["byKind"].get(kind), spent)},
        "total": _add_usage(totals["total"], spent),
    }
