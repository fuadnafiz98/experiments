"""Port of ``upstream-eve/packages/eve/src/kernel/principal.test.ts``."""

import re

import pytest

from eve_python.kernel.principal import (
    ANONYMOUS_PRINCIPAL,
    PrincipalAuth,
    continue_turn_auth,
    principal_of,
    resolve_post_deliver_principal,
    resolve_pre_deliver_principal,
    steered_by_after,
)
from eve_python.shared.missing import MISSING


def auth(id: str, type: str = "user") -> PrincipalAuth:
    return {"authenticator": "oauth", "principalId": id, "principalType": type}


def test_normalizes_anonymous_and_authenticated_principals_deterministically() -> None:
    assert principal_of(MISSING) == ANONYMOUS_PRINCIPAL
    assert principal_of(None) == ANONYMOUS_PRINCIPAL
    assert principal_of(auth("anon", "anonymous")) == ANONYMOUS_PRINCIPAL
    assert principal_of(auth("alice")) != principal_of(auth("bob"))


def test_enforces_principal_matching_on_active_turns_unless_policy_is_retain() -> None:
    alice = auth("alice")
    bob = auth("bob")
    assert continue_turn_auth(alice, alice, "match") is alice
    assert continue_turn_auth(alice, bob, "retain") is alice
    with pytest.raises(Exception, match=re.compile("another principal", re.IGNORECASE)):
        continue_turn_auth(alice, bob, "match")


def test_tracks_steered_by_principals_and_clears_when_the_caller_resumes() -> None:
    alice = auth("alice")
    bob = auth("bob")
    anonymous = auth("anon", "anonymous")
    steered = steered_by_after([], alice, bob)
    assert steered == [bob]
    assert steered_by_after(steered, alice, MISSING) is steered
    assert steered_by_after(steered, alice, None) is steered
    assert steered_by_after(steered, None, anonymous) is steered
    assert steered_by_after(steered, anonymous, anonymous) is steered
    assert steered_by_after(steered, alice, bob) is steered
    assert steered_by_after(steered, alice, alice) == []


def test_defers_clearing_steered_by_when_the_caller_messages_during_an_open_approval() -> None:
    alice = auth("alice")
    bob = auth("bob")
    pre = resolve_pre_deliver_principal(
        delivery_auth=alice,
        delivery_steered_by=MISSING,
        has_delivery=True,
        has_message_payload=True,
        has_open_approval=True,
        principal_policy="match",
        previous_auth=alice,
        previous_steered_by=[bob],
        session_started=True,
        started_between_turns=False,
    )
    assert pre["deferCallerSteeredClear"] is True
    assert pre.get("steeredBy") == [bob]

    post = resolve_post_deliver_principal(
        current_auth=pre.get("turnAuth", MISSING),
        defer_caller_steered_clear=pre["deferCallerSteeredClear"],
        delivery_auth=alice,
        delivery_steered_by=MISSING,
        had_initiator=True,
        has_answers=False,
        has_delivery=True,
        ignored_active_delivery=False,
        principal_policy="match",
        previous_auth=alice,
        previous_steered_by=[bob],
        resolved_has_message=True,
        session_started=True,
        started_between_turns=False,
    )
    assert post["shouldDeferCallerClear"] is True
    assert post.get("steeredBy") == [bob]


def test_preserves_turn_owner_auth_and_clears_new_initiator_when_delivery_is_an_attributed_answer() -> (  # noqa: E501
    None
):
    alice = auth("alice")
    bob = auth("bob")
    post = resolve_post_deliver_principal(
        current_auth=bob,
        defer_caller_steered_clear=False,
        delivery_auth=bob,
        delivery_steered_by=MISSING,
        had_initiator=False,
        has_answers=True,
        has_delivery=True,
        ignored_active_delivery=False,
        principal_policy="match",
        previous_auth=alice,
        previous_steered_by=[bob],
        resolved_has_message=False,
        session_started=True,
        started_between_turns=True,
    )
    assert post.get("turnAuth") is alice
    assert post["clearInitiator"] is True
    assert post.get("steeredBy") == []
