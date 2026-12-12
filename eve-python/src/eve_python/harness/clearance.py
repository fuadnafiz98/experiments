"""Clearances: proof that a call may start.

Port of ``harness/clearance.ts`` (upstream-eve/packages/eve/src).
"""

from typing import Any, NotRequired, TypedDict

from eve_python.protocol.projection.tables import SessionView


class Clearance(TypedDict):
    callId: str
    clearedBy: NotRequired[dict[str, Any]]


def mint_clearance(call_id: str, cleared_by: dict[str, Any] | None = None) -> Clearance:
    return (
        {"callId": call_id} if cleared_by is None else {"callId": call_id, "clearedBy": cleared_by}
    )


def approved_clearance(view: SessionView, call_id: str) -> Clearance | None:
    rows = sorted(
        (
            row
            for row in view["interactions"].values()
            if row["request"]["kind"] == "approval"
            and row.get("origin") is None
            and "callId" in row["subject"]
            and row["subject"]["callId"] == call_id
        ),
        key=lambda row: row["introducedAt"],
    )
    latest = rows[-1] if rows else None
    if latest is None or latest.get("status") != "settled" or latest.get("outcome") != "accepted":
        return None
    return mint_clearance(call_id, {"interactionId": latest["interactionId"]})


def require_clearance(clearance: Clearance, call_id: str) -> None:
    if clearance["callId"] != call_id:
        raise RuntimeError(
            f'Call "{call_id}" can\'t run on the clearance of call "{clearance["callId"]}".'
        )
