"""Port of ``upstream-eve/packages/eve/src/kernel/admission.test.ts``."""

from typing import Any

from eve_python.kernel.admission import (
    can_coalesce_followup,
    cancels_running_turn,
    classify_repeated_stale_answers,
    is_steering_delivery,
    is_steering_message,
)
from eve_python.kernel.principal import PrincipalAuth, principal_of

alice: PrincipalAuth = {"authenticator": "oauth", "principalId": "alice", "principalType": "user"}
bob: PrincipalAuth = {"authenticator": "oauth", "principalId": "bob", "principalType": "user"}


def delivery(**overrides: Any) -> dict[str, Any]:
    return {"auth": alice, "payloads": [{"message": "hello"}], **overrides}


turn = {"callerCallId": "call_1", "principal": principal_of(alice)}


def test_blocks_subscription_and_mcp_event_channels_from_steering_even_when_held_on_person() -> (
    None
):
    sub = delivery(deliveryMetadata=[{"channelKind": "channel-subscriptions"}], turnPolicy="queue")
    mcp = delivery(deliveryMetadata=[{"channelKind": "mcp-events"}], turnPolicy="queue")
    assert is_steering_delivery(delivery(turnPolicy="queue"), turn, held_on_person=True) is True
    assert (
        is_steering_delivery(
            delivery(deliveryMetadata=[{"channelKind": "slack"}], turnPolicy="queue"),
            turn,
            held_on_person=True,
        )
        is True
    )
    for event_delivery in [sub, mcp]:
        assert is_steering_delivery(event_delivery, turn, held_on_person=True) is False
        assert is_steering_delivery(event_delivery, turn) is False
        without_policy = {k: v for k, v in event_delivery.items() if k != "turnPolicy"}
        assert is_steering_delivery(without_policy, turn) is False


def test_lets_another_authenticated_principal_steer_with_retain_policy_unless_paused() -> None:
    retained = delivery(auth=bob, principalPolicy="retain")
    assert is_steering_message(retained, turn) is True
    assert is_steering_message(retained, turn, paused=True) is False
    assert is_steering_message(delivery(auth=bob, principalPolicy="match"), turn) is False


def test_coalesces_consecutive_deliveries_only_for_matching_non_anonymous_principal_and_call_id() -> (  # noqa: E501
    None
):
    assert (
        can_coalesce_followup(
            principal_of(alice), "call_1", {"auth": alice, "caller": {"callId": "call_1"}}
        )
        is True
    )
    assert (
        can_coalesce_followup(
            principal_of(alice), "call_1", {"auth": alice, "caller": {"callId": "call_2"}}
        )
        is False
    )
    assert can_coalesce_followup(principal_of(alice), "call_1", {"auth": bob}) is False
    assert can_coalesce_followup("anonymous", None, {"auth": None}) is False


def test_decides_turn_cancellation_for_reset_clear_control_turns_and_targeted_turn_id_cancels() -> (
    None
):
    assert cancels_running_turn({"kind": "reset"}, {"control": True, "expectedTurnId": "t1"})
    assert not cancels_running_turn({"kind": "clear"}, {"control": True, "expectedTurnId": "t1"})
    assert cancels_running_turn({"kind": "clear"}, {"control": False, "expectedTurnId": "t1"})
    assert cancels_running_turn(
        {"kind": "cancel", "turnId": "t1"}, {"control": False, "expectedTurnId": "t1"}
    )
    assert cancels_running_turn(
        {"kind": "cancel", "turnId": None}, {"control": False, "expectedTurnId": "t1"}
    )
    assert not cancels_running_turn(
        {"kind": "cancel", "turnId": "t2"}, {"control": False, "expectedTurnId": "t1"}
    )


def test_ignores_repeated_answers_to_previously_answered_interactions_while_awaiting_a_person_but_keeps_answers_to_unanswered_closed_interactions() -> (  # noqa: E501
    None
):
    assert classify_repeated_stale_answers(
        awaiting_person=True,
        current_delivery_ids=[],
        deliveries=[{"deliveryId": "d-repeat", "hasHistory": False, "hasParts": False}],
        has_message=False,
        stale_answers=[{"deliveryId": "d-repeat", "previouslyAnswered": True}],
    ) == {"action": "ignore", "ignoredDeliveryIds": ["d-repeat"]}

    assert classify_repeated_stale_answers(
        awaiting_person=True,
        current_delivery_ids=["d-live"],
        deliveries=[
            {"deliveryId": "d-live", "hasHistory": False, "hasParts": False},
            {"deliveryId": "d-repeat", "hasHistory": False, "hasParts": False},
        ],
        has_message=False,
        stale_answers=[{"deliveryId": "d-repeat", "previouslyAnswered": True}],
    ) == {"action": "ignore", "ignoredDeliveryIds": ["d-repeat"]}

    assert classify_repeated_stale_answers(
        awaiting_person=True,
        current_delivery_ids=[],
        has_message=True,
        stale_answers=[{"deliveryId": "d-repeat", "previouslyAnswered": True}],
    ) == {"action": "convert_to_message"}

    assert classify_repeated_stale_answers(
        awaiting_person=False,
        current_delivery_ids=[],
        has_message=False,
        stale_answers=[{"deliveryId": "d-repeat", "previouslyAnswered": True}],
    ) == {"action": "convert_to_message"}

    assert classify_repeated_stale_answers(
        awaiting_person=True,
        current_delivery_ids=[],
        has_message=False,
        stale_answers=[{"deliveryId": "d-withdrawn", "previouslyAnswered": False}],
    ) == {"action": "convert_to_message"}
