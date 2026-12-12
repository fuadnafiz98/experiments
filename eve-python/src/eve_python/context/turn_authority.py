"""Who the running turn acts for.

Port of ``context/turn-authority.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from typing import Any, TypedDict

from eve_python.context.keys import AuthKey, InitiatorAuthKey, SteeredByKey, TurnDeliveryIdsKey


class TurnAuthority(TypedDict):
    current: dict[str, Any] | None
    deliveryIds: list[str]
    initiator: dict[str, Any] | None
    steeredBy: list[dict[str, Any]]


def read_turn_authority(ctx: Any) -> TurnAuthority:
    return {
        "current": ctx.get(AuthKey),
        "deliveryIds": ctx.get(TurnDeliveryIdsKey) or [],
        "initiator": ctx.get(InitiatorAuthKey),
        "steeredBy": ctx.get(SteeredByKey) or [],
    }


def is_turn_steered(ctx: Any | None) -> bool:
    return len((None if ctx is None else ctx.get(SteeredByKey)) or []) > 0


def session_auth_summary(
    ctx: Any, *, fallback_initiator_to_current: bool = False
) -> dict[str, Any]:
    authority = read_turn_authority(ctx)
    initiator = (
        (authority["initiator"] or authority["current"])
        if fallback_initiator_to_current
        else authority["initiator"]
    )
    summary: dict[str, Any] = {"current": authority["current"], "initiator": initiator}
    if len(authority["steeredBy"]) > 0:
        summary["steeredBy"] = authority["steeredBy"]
    return summary


def clear_turn_steered_by(ctx: Any) -> None:
    ctx.delete(SteeredByKey)
