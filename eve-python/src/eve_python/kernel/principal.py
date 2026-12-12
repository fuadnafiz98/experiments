"""Principals: who a turn runs for, who may join it, and who steered it.

Port of ``kernel/principal.ts`` (upstream-eve/packages/eve/src).

A ``PrincipalAuth`` argument may be ``MISSING`` (TS ``undefined``) or ``None`` (TS ``null``);
where eve tells them apart, so does this module.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Final, Literal, NotRequired, TypedDict

from eve_python.protocol.events.json import js_stringify
from eve_python.shared.missing import MISSING, Missing

ANONYMOUS_PRINCIPAL: Final = "anonymous"


class PrincipalAuth(TypedDict):
    authenticator: str
    issuer: NotRequired[str]
    principalId: str
    principalType: str


type TurnPrincipalPolicy = Literal["match", "retain"]

type MaybeAuth = PrincipalAuth | Missing | None
"""``PrincipalAuth | null | undefined``."""


def _undefined_if_none[V](value: V | Missing | None) -> V | Missing:
    """For a parameter whose TS type has no ``null``: ``None`` also means ``undefined``."""
    return MISSING if value is None else value


def principal_of(auth: MaybeAuth) -> str:
    if auth is None or isinstance(auth, Missing) or auth["principalType"] == "anonymous":
        return ANONYMOUS_PRINCIPAL
    return js_stringify(
        [auth["authenticator"], auth.get("issuer"), auth["principalType"], auth["principalId"]]
    )


def continue_turn_auth(
    turn_auth: MaybeAuth,
    auth: MaybeAuth = MISSING,
    policy: TurnPrincipalPolicy | None = None,
) -> MaybeAuth:
    if auth is MISSING:
        return turn_auth
    if principal_of(auth) != principal_of(turn_auth):
        if policy == "retain" and auth is not None and principal_of(auth) != ANONYMOUS_PRINCIPAL:
            return turn_auth
        raise Exception(
            "A message from another principal cannot join a running turn. Gate it with "
            "isSteeringDelivery so it waits for the turn to end."
        )
    return auth


def steered_by_after(
    steered_by: Sequence[PrincipalAuth],
    caller: MaybeAuth,
    sender: MaybeAuth,
) -> Sequence[PrincipalAuth]:
    """Returns ``steered_by`` itself when it does not change."""
    if isinstance(sender, Missing) or sender is None or principal_of(sender) == ANONYMOUS_PRINCIPAL:
        return steered_by
    if principal_of(sender) == principal_of(caller):
        return []
    return (
        steered_by
        if any(principal_of(person) == principal_of(sender) for person in steered_by)
        else [*steered_by, sender]
    )


class TurnPrincipalContext(TypedDict):
    """The shared inputs of ``resolve_pre_deliver_principal`` and
    ``resolve_post_deliver_principal``, as their keyword arguments name them."""

    deliveryAuth: NotRequired[PrincipalAuth | None]
    deliverySteeredBy: NotRequired[list[PrincipalAuth]]
    hasDelivery: bool
    principalPolicy: NotRequired[TurnPrincipalPolicy]
    previousAuth: NotRequired[PrincipalAuth | None]
    previousSteeredBy: NotRequired[list[PrincipalAuth]]
    sessionStarted: bool
    startedBetweenTurns: bool


class PreDeliverPrincipal(TypedDict):
    """Keys whose TS value is ``undefined`` are absent."""

    deferCallerSteeredClear: bool
    setInitiator: NotRequired[PrincipalAuth | None]
    steeredBy: NotRequired[Sequence[PrincipalAuth]]
    turnAuth: NotRequired[PrincipalAuth | None]


class PostDeliverPrincipal(TypedDict):
    """Keys whose TS value is ``undefined`` are absent."""

    clearInitiator: bool
    shouldDeferCallerClear: bool
    steeredBy: NotRequired[Sequence[PrincipalAuth]]
    turnAuth: NotRequired[PrincipalAuth | None]


def _put(out: dict[str, object], key: str, value: object) -> None:
    if value is not MISSING:
        out[key] = value


def resolve_pre_deliver_principal(
    *,
    delivery_auth: MaybeAuth = MISSING,
    delivery_steered_by: Sequence[PrincipalAuth] | Missing | None = MISSING,
    has_delivery: bool,
    principal_policy: TurnPrincipalPolicy | Missing | None = MISSING,
    previous_auth: MaybeAuth = MISSING,
    previous_steered_by: Sequence[PrincipalAuth] | Missing | None = MISSING,
    session_started: bool,
    started_between_turns: bool,
    has_message_payload: bool,
    has_open_approval: bool,
) -> PreDeliverPrincipal:
    delivery_steered_by = _undefined_if_none(delivery_steered_by)
    principal_policy = _undefined_if_none(principal_policy)
    previous_steered_by = _undefined_if_none(previous_steered_by)
    same_as_previous = principal_of(delivery_auth) == principal_of(previous_auth)
    defer_caller_steered_clear = (
        has_open_approval
        and has_message_payload
        and (0 if isinstance(previous_steered_by, Missing) else len(previous_steered_by)) > 0
        and delivery_steered_by is MISSING
        and delivery_auth is not MISSING
        and delivery_auth is not None
        and principal_of(delivery_auth) != ANONYMOUS_PRINCIPAL
        and same_as_previous
    )

    turn_auth: MaybeAuth = previous_auth
    set_initiator: MaybeAuth = MISSING
    if delivery_auth is not MISSING:
        if started_between_turns:
            turn_auth = delivery_auth
            set_initiator = delivery_auth
        elif has_message_payload and same_as_previous:
            turn_auth = delivery_auth

    steered_by: Sequence[PrincipalAuth] | Missing = (
        [] if started_between_turns and session_started else previous_steered_by
    )
    if has_delivery and has_message_payload:
        if delivery_steered_by is not MISSING:
            steered_by = delivery_steered_by
        elif (
            not started_between_turns
            and not defer_caller_steered_clear
            and (
                principal_policy == "retain" or (delivery_auth is not MISSING and same_as_previous)
            )
        ):
            steered_by = steered_by_after(
                [] if isinstance(previous_steered_by, Missing) else previous_steered_by,
                previous_auth,
                delivery_auth,
            )

    out: dict[str, object] = {"deferCallerSteeredClear": defer_caller_steered_clear}
    _put(out, "setInitiator", set_initiator)
    _put(out, "steeredBy", steered_by)
    _put(out, "turnAuth", turn_auth)
    return out  # type: ignore[return-value]


def resolve_post_deliver_principal(
    *,
    delivery_auth: MaybeAuth = MISSING,
    delivery_steered_by: Sequence[PrincipalAuth] | Missing | None = MISSING,
    has_delivery: bool,
    principal_policy: TurnPrincipalPolicy | Missing | None = MISSING,
    previous_auth: MaybeAuth = MISSING,
    previous_steered_by: Sequence[PrincipalAuth] | Missing | None = MISSING,
    session_started: bool,
    started_between_turns: bool,
    current_auth: MaybeAuth = MISSING,
    defer_caller_steered_clear: bool,
    had_initiator: bool,
    has_answers: bool,
    ignored_active_delivery: bool,
    resolved_has_message: bool,
) -> PostDeliverPrincipal:
    delivery_steered_by = _undefined_if_none(delivery_steered_by)
    principal_policy = _undefined_if_none(principal_policy)
    previous_steered_by = _undefined_if_none(previous_steered_by)
    clear_initiator = has_answers and not had_initiator
    turn_auth: MaybeAuth = (
        previous_auth
        if has_answers or ignored_active_delivery
        else (
            (
                continue_turn_auth(
                    previous_auth,
                    delivery_auth,
                    None if isinstance(principal_policy, Missing) else principal_policy,
                )
                if resolved_has_message
                else previous_auth
            )
            if has_delivery and not started_between_turns
            else current_auth
        )
    )

    is_steer_message = (
        has_delivery and not has_answers and not ignored_active_delivery and resolved_has_message
    )
    should_defer_caller_clear = defer_caller_steered_clear and is_steer_message

    steered_by: Sequence[PrincipalAuth] | Missing = (
        [] if started_between_turns and session_started else previous_steered_by
    )
    if is_steer_message:
        if delivery_steered_by is not MISSING:
            steered_by = delivery_steered_by
        elif not started_between_turns and not should_defer_caller_clear:
            steered_by = steered_by_after(
                [] if isinstance(previous_steered_by, Missing) else previous_steered_by,
                turn_auth,
                delivery_auth,
            )
    elif not started_between_turns:
        steered_by = [] if isinstance(previous_steered_by, Missing) else previous_steered_by

    out: dict[str, object] = {
        "clearInitiator": clear_initiator,
        "shouldDeferCallerClear": should_defer_caller_clear,
    }
    _put(out, "steeredBy", steered_by)
    _put(out, "turnAuth", turn_auth)
    return out  # type: ignore[return-value]
