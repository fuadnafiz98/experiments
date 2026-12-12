"""Questions a session view answers: the active turn, open work, what a turn waits on.

Port of ``protocol/session-projection/selectors.ts`` (upstream-eve/packages/eve/src).
"""

from collections.abc import Mapping
from typing import Any, Literal, TypedDict

from eve_python.protocol.projection.tables import Row, SessionView
from eve_python.protocol.projection.tree import (
    Family,
    Ref,
    is_open,
    open_under,
    owner_of,
    ref_of,
    row_of,
)


def active_turn(view: SessionView) -> Row | None:
    """The latest turn while it runs and the session is not ended."""
    if view["session"]["status"] == "ended":
        return None
    latest = view["session"].get("latestTurnId")
    row = None if latest is None else view["turns"].get(latest)
    return row if row is not None and row.get("status") != "settled" else None


def open_interactions(
    view: SessionView, *, kind: str | None = None, about: Mapping[str, str] | None = None
) -> list[Row]:
    if view["session"]["status"] == "ended":
        return []
    out: list[Row] = []
    for row in view["interactions"].values():
        if row.get("status") != "open" or (kind is not None and row["request"]["kind"] != kind):
            continue
        if about is not None:
            subject = row["subject"]
            if "callId" in about:
                call = view["calls"].get(about["callId"])
                origin_call = (row.get("origin") or {}).get("call") or {}
                matched = (
                    subject.get("callId") == about["callId"]
                    or origin_call.get("callId") == about["callId"]
                    or (
                        call is not None
                        and call.get("taskId") is not None
                        and interaction_owner(view, row).get("taskId") == call["taskId"]
                    )
                )
            elif "taskId" in about:
                matched = interaction_owner(view, row).get("taskId") == about["taskId"]
            elif "turnId" in about:
                matched = interaction_owner(view, row).get("turnId") == about["turnId"]
            else:
                matched = _same_subject(subject, about)
            if not matched:
                continue
        out.append(row)
    out.sort(key=lambda row: row["introducedAt"])
    return out


def answered_interaction_ids(view: SessionView) -> set[str]:
    return {
        row["interactionId"]
        for row in view["responses"].values()
        if row.get("status") == "admitted"
    }


def _call_owner_root(view: SessionView, entry: Row) -> dict[str, str] | None:
    seen: set[str] = set()
    current: Row | None = entry
    while current is not None and current["callId"] not in seen:
        seen.add(current["callId"])
        owner = current["owner"]
        if "callId" not in owner:
            return owner  # type: ignore[no-any-return]
        current = view["calls"].get(owner["callId"])
    return None


def call_run(view: SessionView, entry: Row) -> str | None:
    owner = _call_owner_root(view, entry)
    return None if owner is None else owner.get("runId")


def call_turn(view: SessionView, entry: Row) -> str | None:
    owner = _call_owner_root(view, entry)
    if owner is None:
        return None
    if "turnId" in owner:
        return owner["turnId"]
    if "runId" not in owner:
        return None
    return None if owner["runId"] not in view["runs"] else run_turn(view, owner["runId"])


def run_turn(view: SessionView, run_id: str) -> str | None:
    return owner_of(view, Ref("run", run_id), "turn")


def interaction_owner(view: SessionView, entry: Row) -> dict[str, str]:
    """The turn, task, run and change an interaction sits under, keyed ``turnId`` and so on."""
    ref = Ref("interaction", entry["interactionId"])
    owner: dict[str, str] = {}
    families: tuple[Family, ...] = ("turn", "task", "run", "change")
    for family in families:
        found = owner_of(view, ref, family)
        if found is not None:
            owner[f"{family}Id"] = found
    return owner


class OpenWork(TypedDict):
    calls: list[Row]
    runs: list[Row]
    changes: list[Row]
    deliveries: list[Row]
    tasks: list[Row]
    interactions: list[Row]
    responses: list[Row]


def open_work(view: SessionView, owner: Mapping[str, Any]) -> OpenWork:
    """Open work under ``owner``: ``{runId}``, ``{changeId}``, ``{turnId}``, ``{taskId}`` or
    ``{"session": True}``."""
    if view["session"]["status"] == "ended":
        return {
            "calls": [],
            "changes": [],
            "deliveries": [],
            "interactions": [],
            "responses": [],
            "runs": [],
            "tasks": [],
        }
    ref: Ref | Literal["session"]
    if "session" in owner:
        ref = "session"
    else:
        found = ref_of(owner)
        assert found is not None
        ref = found
    opened = open_under(view, ref)
    if ref != "session" and ref.family != "turn" and is_open(view, ref):
        opened.append(ref)

    def rows(family: Family) -> list[Row]:
        out: list[Row] = []
        for entry in opened:
            if entry.family != family:
                continue
            row = row_of(view, family, entry.id)
            if row is not None:
                out.append(row)
        return out

    answering: set[str] = set()
    if ref != "session" and ref.family == "turn":
        for response in view["responses"].values():
            owned = owner_of(view, Ref("response", response["responseId"]), "turn")
            asked = view["interactions"].get(response["interactionId"])
            if owned == ref.id or (asked is not None and subject_turn(view, asked) == ref.id):
                answering.add(response["deliveryId"])
    deliveries = rows("delivery") + [
        row
        for row in view["deliveries"].values()
        if row.get("status") == "admitted" and row["deliveryId"] in answering
    ]
    return {
        "calls": rows("call"),
        "changes": rows("change"),
        "deliveries": deliveries,
        "interactions": rows("interaction"),
        "responses": rows("response"),
        "runs": rows("run"),
        "tasks": rows("task"),
    }


def subject_turn(view: SessionView, entry: Row) -> str | None:
    subject = entry["subject"]
    if "turnId" in subject:
        return subject["turnId"]  # type: ignore[no-any-return]
    if "callId" in subject:
        call = view["calls"].get(subject["callId"])
        return None if call is None else call_turn(view, call)
    return None


def _same_subject(a: Mapping[str, str], b: Mapping[str, str]) -> bool:
    first_a = next(iter(a.items()), None)
    first_b = next(iter(b.items()), None)
    return first_a == first_b


class Waiting(TypedDict, total=False):
    """What a turn waits on: ``on`` is ``session`` (the session's own work), ``interaction``
    (a person; ``interactions`` lists them) or ``work`` (``calls`` and ``tasks``)."""

    on: Literal["session", "interaction", "work"]
    interactions: list[Row]
    calls: list[Row]
    tasks: list[Row]


def waiting(view: SessionView, turn_id: str) -> Waiting | None:
    if view["session"]["status"] == "ended":
        return None
    row = view["turns"].get(turn_id)
    if row is None or row.get("status") == "settled":
        return None
    work = open_work(view, {"turnId": turn_id})
    if work["runs"] or work["changes"]:
        return {"on": "session"}
    signing_in = {
        entry["subject"]["responseId"]
        for entry in open_interactions(view)
        if "responseId" in entry["subject"]
    }

    def response_turn(response: Row) -> str | None:
        owned = owner_of(view, Ref("response", response["responseId"]), "turn")
        if owned is not None:
            return owned
        delivery_turn = (view["deliveries"].get(response["deliveryId"]) or {}).get("turnId")
        if delivery_turn is not None:
            return delivery_turn  # type: ignore[no-any-return]
        asked = view["interactions"].get(response["interactionId"])
        return None if asked is None else subject_turn(view, asked)

    if any(
        response.get("status") == "submitted"
        and (view["interactions"].get(response["interactionId"]) or {}).get("status") == "open"
        and response["responseId"] not in signing_in
        and response_turn(response) == turn_id
        for response in view["responses"].values()
    ):
        return {"on": "session"}
    decided = max(
        [
            -1,
            *(
                run["introducedAt"]
                for run in view["runs"].values()
                if run_turn(view, run["runId"]) == turn_id
            ),
            *(
                entry["introducedAt"]
                for entry in view["interactions"].values()
                if interaction_owner(view, entry).get("turnId") == turn_id
                or subject_turn(view, entry) == turn_id
            ),
            *(
                response["introducedAt"]
                for response in view["responses"].values()
                if response.get("status") != "submitted"
                and (view["deliveries"].get(response["deliveryId"]) or {}).get("turnId")
                == turn_id
            ),
        ]
    )
    unread = any(
        delivery.get("status") == "consumed"
        and delivery.get("turnId") == turn_id
        and (delivery.get("consumedAt") if delivery.get("consumedAt") is not None else -1)
        > decided
        for delivery in view["deliveries"].values()
    )
    if unread:
        return {"on": "session"}
    interactions = list(view["interactions"].values())

    def about(outcome: Any) -> set[str]:
        out: set[str] = set()
        for entry in interactions:
            if not outcome(entry):
                continue
            if "callId" in entry["subject"]:
                out.add(entry["subject"]["callId"])
            origin_call = (entry.get("origin") or {}).get("call")
            if origin_call is not None:
                out.add(origin_call["callId"])
        return out

    asked = about(lambda entry: entry.get("status") == "open")
    for call_id in list(asked):
        owner = (view["calls"].get(call_id) or {}).get("owner")
        while owner is not None and "callId" in owner and owner["callId"] not in asked:
            asked.add(owner["callId"])
            owner = (view["calls"].get(owner["callId"]) or {}).get("owner")
    approved = about(
        lambda entry: entry.get("status") == "settled" and entry.get("outcome") == "accepted"
    )
    turn_calls = [
        entry
        for entry in view["calls"].values()
        if entry.get("status") != "settled" and call_turn(view, entry) == turn_id
    ]
    calls = [entry for entry in turn_calls if entry.get("status") == "running"]
    answered = answered_interaction_ids(view)
    sign_in_holds = any(
        entry.get("status") == "open"
        and entry["request"]["kind"] == "sign-in"
        and entry["subject"].get("turnId") == turn_id
        and entry["interactionId"] not in answered
        for entry in interactions
    )
    if not sign_in_holds and any(
        entry.get("taskId") is None
        and entry["capability"]["name"] != "eve__task_wait"
        and entry["callId"] not in asked
        for entry in calls
    ):
        return {"on": "session"}
    pending = [
        entry
        for entry in turn_calls
        if entry.get("status") == "requested" and entry["callId"] not in asked
    ]
    if any(entry["callId"] in approved for entry in pending):
        return {"on": "session"}
    if any(
        entry["capability"]["kind"] == "control"
        and entry["capability"]["name"] == "eve__task_cancel"
        for entry in pending
    ):
        return {"on": "session"}
    if pending and not calls:
        return {"on": "session"}
    interactions_waiting = [
        entry
        for entry in open_interactions(view)
        if entry["interactionId"] not in answered
        and not _heard_back(view, entry)
        and not (
            "callId" in entry["subject"]
            and (view["calls"].get(entry["subject"]["callId"]) or {}).get("status") == "settled"
        )
        and (
            interaction_owner(view, entry).get("turnId") == turn_id
            or subject_turn(view, entry) == turn_id
        )
    ]
    if interactions_waiting:
        return {"interactions": interactions_waiting, "on": "interaction"}
    if calls:
        task_ids: list[str] = []
        for call in calls:
            if call.get("taskId") is not None and call["taskId"] not in task_ids:
                task_ids.append(call["taskId"])
        if any(call["capability"]["name"] == "eve__task_wait" for call in calls):
            for task in view["tasks"].values():
                if task.get("status") == "running" and task["taskId"] not in task_ids:
                    task_ids.append(task["taskId"])
        return {
            "calls": calls,
            "on": "work",
            "tasks": [view["tasks"][t] for t in task_ids if t in view["tasks"]],
        }
    return {"on": "session"}


def _heard_back(view: SessionView, row: Row) -> bool:
    shown = (row["request"].get("signIn") or {}).get("waitsOn")
    return shown is not None and (view["interactions"].get(shown) or {}).get("status") == "settled"
