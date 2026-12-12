"""Commits for deliveries: admitting, settling, control deliveries, and ending the session.

Port of ``harness/session-machine/deliveries.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from eve_python.harness.facts import (
    ControlSettlement,
    control_admitted,
    control_settled,
    delivery_applied,
    fact,
    session_ended_facts,
)
from eve_python.harness.session_machine.commit import commit_of
from eve_python.harness.types import Commit, ControlDelivery
from eve_python.shared.missing import MISSING


def admit_deliveries(
    deliveries: Sequence[Mapping[str, Any]], *, start: Mapping[str, Any] | None = None
) -> Commit:
    """Each delivery is ``DeliveryAdmittedData`` with optional ``recorded`` and ``ignored``."""
    facts = [] if start is None else [fact("session.started", start)]
    for delivery in deliveries:
        admitted = {k: v for k, v in delivery.items() if k not in ("ignored", "recorded")}
        if delivery.get("recorded") is not True:
            facts.append(fact("delivery.admitted", admitted))
        ignored = delivery.get("ignored")
        if ignored is not None:
            facts.append(
                fact(
                    "delivery.settled",
                    {
                        "deliveryId": admitted["deliveryId"],
                        "outcome": "ignored",
                        "reason": ignored.get("reason", MISSING),
                    },
                )
            )
    return commit_of(facts)


def admit_control(
    delivery: ControlDelivery, control: str, *, applied: bool | None = None
) -> Commit:
    return commit_of(
        [
            control_admitted(delivery, control),
            *([delivery_applied(delivery["deliveryId"])] if applied is True else []),
        ]
    )


def settle_control(settlement: ControlSettlement) -> Commit:
    return commit_of(control_settled(settlement))


def fail_interrupted_control(delivery: ControlDelivery, control: str, *, recorded: bool) -> Commit:
    return commit_of(
        [
            *([] if recorded else [control_admitted(delivery, control)]),
            fact(
                "delivery.settled",
                {
                    "deliveryId": delivery["deliveryId"],
                    "outcome": "failed",
                    "reason": f"{control}-interrupted",
                },
            ),
        ]
    )


def settle_delivery(
    delivery_id: str, outcome: Literal["applied", "failed"], reason: str | None = None
) -> Commit:
    return commit_of(
        [
            fact(
                "delivery.settled",
                {
                    "deliveryId": delivery_id,
                    "outcome": outcome,
                    "reason": MISSING if reason is None else reason,
                },
            )
        ]
    )


def end_session(projection: Mapping[str, Any] | None, **ending: Any) -> Commit:
    """``ending`` as ``session_ended_facts`` takes it (``outcome``, ``cause``, ``control``,
    ``settles``, ``error``)."""
    return commit_of(session_ended_facts(projection, **ending))
