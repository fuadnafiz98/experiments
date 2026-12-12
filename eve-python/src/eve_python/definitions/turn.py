"""The latest turn of a session view, as dynamic values see it.

Port of ``definitions/turn.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def latest_turn(view: Mapping[str, Any]) -> dict[str, Any] | None:
    id = view["session"].get("latestTurnId")
    row = None if id is None else view["turns"].get(id)
    if row is None:
        return None
    return {"id": row["turnId"], "input": turn_input(view, row), "status": row["status"]}


def turn_input(view: Mapping[str, Any], row: Mapping[str, Any]) -> list[Any]:
    cause = row["cause"].get("deliveryId") if "deliveryId" in row["cause"] else None
    deliveries = sorted(
        (
            delivery
            for delivery in view["deliveries"].values()
            if delivery.get("turnId") == row["turnId"]
            and delivery.get("parts") is not None
            and (delivery["deliveryId"] == cause or delivery["introducedAt"] < row["introducedAt"])
        ),
        key=lambda delivery: delivery["introducedAt"],
    )
    return [part for delivery in deliveries for part in delivery.get("parts") or []]


def turn_input_text(turn: Mapping[str, Any]) -> str:
    return "\n".join(part["text"] for part in turn["input"] if part.get("kind") == "text")
