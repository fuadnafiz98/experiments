"""Admission: whether a delivery steers the running turn, coalesces, cancels, or is stale.

Port of ``kernel/admission.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from typing import Any, Final, Literal, NotRequired, TypedDict

from eve_python.kernel.principal import (
    ANONYMOUS_PRINCIPAL,
    PrincipalAuth,
    TurnPrincipalPolicy,
    principal_of,
)
from eve_python.shared.missing import MISSING

_EVENT_CHANNEL_KINDS: Final = frozenset({"channel-subscriptions", "mcp-events"})


class SteeringTurn(TypedDict):
    callerCallId: NotRequired[str]
    principal: str


class SteeringOptions(TypedDict, total=False):
    heldOnPersonSequences: Collection[int]
    heldSince: int
    paused: bool


class _Caller(TypedDict):
    callId: str


class _DeliveryMetadata(TypedDict):
    channelKind: str


class AdmissionDelivery(TypedDict):
    auth: NotRequired[PrincipalAuth | None]
    caller: NotRequired[_Caller]
    deliveryMetadata: NotRequired[Sequence[_DeliveryMetadata]]
    payloads: Sequence[Mapping[str, Any]]
    principalPolicy: NotRequired[TurnPrincipalPolicy]
    reply: NotRequired[bool]
    turnPolicy: NotRequired[Literal["steer", "queue"]]


def is_event_channel_kind(channel_kind: str) -> bool:
    return channel_kind in _EVENT_CHANNEL_KINDS


def is_steering_delivery(
    delivery: Mapping[str, Any],
    turn: Mapping[str, Any],
    *,
    held_on_person: bool = False,
    paused: bool = False,
) -> bool:
    metadata = delivery.get("deliveryMetadata")
    if metadata is not None and any(
        is_event_channel_kind(entry["channelKind"]) for entry in metadata
    ):
        return False
    if delivery.get("reply") is True:
        return False
    is_paused = paused is True or held_on_person is True
    auth = delivery.get("auth", MISSING)
    joins_another_turn = (
        delivery.get("principalPolicy") == "retain"
        and auth is not MISSING
        and auth is not None
        and principal_of(auth) != ANONYMOUS_PRINCIPAL
    )
    caller = delivery.get("caller")
    turn_policy = delivery.get("turnPolicy")
    return (
        (held_on_person is True or (turn_policy if turn_policy is not None else "steer") == "steer")
        and (caller is None or caller["callId"] == turn.get("callerCallId"))
        and (
            auth is MISSING
            or principal_of(auth) == turn["principal"]
            or (not is_paused and joins_another_turn)
        )
    )


def is_steering_message(
    delivery: Mapping[str, Any],
    turn: Mapping[str, Any],
    *,
    paused: bool = False,
) -> bool:
    return is_steering_delivery(delivery, turn, paused=paused) and any(
        "message" in payload and "answers" not in payload for payload in delivery["payloads"]
    )


def can_coalesce_followup(
    first_principal: str,
    active_call_id: str | None,
    next: Mapping[str, Any],
) -> bool:
    if first_principal == ANONYMOUS_PRINCIPAL:
        return False
    if next.get("reply") is True:
        return False
    if principal_of(next.get("auth")) != first_principal:
        return False
    caller = next.get("caller")
    return active_call_id is None or caller is None or caller["callId"] == active_call_id


def cancels_running_turn(event: Mapping[str, Any], state: Mapping[str, Any]) -> bool:
    kind = event["kind"]
    if kind in ("reset", "session-failure"):
        return True
    if state["control"]:
        return False
    if kind == "clear":
        return True
    if kind != "cancel":
        return False
    turn_id = event.get("turnId")
    return turn_id is None or turn_id == state["expectedTurnId"]


class ConvertToMessage(TypedDict):
    action: Literal["convert_to_message"]


class IgnoreStaleAnswers(TypedDict):
    action: Literal["ignore"]
    ignoredDeliveryIds: list[str]


type StaleAnswerDisposition = ConvertToMessage | IgnoreStaleAnswers


def classify_repeated_stale_answers(
    *,
    awaiting_person: bool,
    current_delivery_ids: Sequence[str | None],
    deliveries: Sequence[Mapping[str, Any]] | None = None,
    has_message: bool,
    stale_answers: Sequence[Mapping[str, Any]],
) -> StaleAnswerDisposition:
    """``deliveries`` rows carry ``deliveryId``, ``hasHistory`` and ``hasParts``;
    ``stale_answers`` rows carry ``previouslyAnswered`` and maybe ``deliveryId``."""
    repeats_only = not has_message and all(
        answer["previouslyAnswered"] for answer in stale_answers
    )
    if not awaiting_person or not repeats_only:
        return {"action": "convert_to_message"}
    kept_delivery_ids = set(current_delivery_ids)
    dropped_delivery_ids = {answer.get("deliveryId") for answer in stale_answers}
    ignored_delivery_ids = [
        delivery["deliveryId"]
        for delivery in (deliveries or [])
        if delivery["deliveryId"] in dropped_delivery_ids
        and delivery["deliveryId"] not in kept_delivery_ids
        and not delivery["hasParts"]
        and not delivery["hasHistory"]
    ]
    return {"action": "ignore", "ignoredDeliveryIds": ignored_delivery_ids}


# ``\d`` is ASCII in JavaScript, and ``$`` without the ``m`` flag is the end of input only.
_LIMIT_REQUEST_ID: Final = re.compile(r":limit:(?:usage|input|output):[0-9]+\Z")
_TOKEN_COST_REQUEST_ID: Final = re.compile(
    r":limit:token-cost:[0-9]+(?:\.[0-9]+)?(?:e[+-]?[0-9]+)?\Z", re.IGNORECASE
)


def is_session_limit_continuation_request_id(request_id: str) -> bool:
    return (
        _LIMIT_REQUEST_ID.search(request_id) is not None
        or _TOKEN_COST_REQUEST_ID.search(request_id) is not None
    )
