"""The plain-data protocol modules: ``delivery.ts``, ``turn-mode.ts``, ``session-control.ts``,
``interaction-options.ts`` (upstream-eve/packages/eve/src/protocol). eve ships no tests for
these; the checks pin the values the wire carries."""

from typing import get_args

from eve_python.protocol.delivery import DELIVERY_RESPONSE_SCHEMA
from eve_python.protocol.interaction_options import APPROVE_OPTION_ID, DENY_OPTION_ID
from eve_python.protocol.session_control import ClearStatus, CompactStatus
from eve_python.protocol.turn_mode import TurnMode


def test_values() -> None:
    assert set(get_args(TurnMode)) == {"steer", "queue"}
    assert set(get_args(ClearStatus)) == set(get_args(CompactStatus))
    assert set(get_args(ClearStatus)) == {"accepted", "no_active_session"}
    assert (APPROVE_OPTION_ID, DENY_OPTION_ID) == ("approve", "deny")


def test_delivery_response_schema_is_what_the_client_accepts_from_a_control_route() -> None:
    body = {"ok": True, "sessionId": "s", "deliveryId": "d", "inbox": "i"}
    assert DELIVERY_RESPONSE_SCHEMA.parse(body) == {"ok": True, "sessionId": "s", "deliveryId": "d"}
    assert not DELIVERY_RESPONSE_SCHEMA.is_valid({"ok": True, "sessionId": "s"})
    assert not DELIVERY_RESPONSE_SCHEMA.is_valid({"ok": False, "sessionId": "s", "deliveryId": "d"})
    assert not DELIVERY_RESPONSE_SCHEMA.is_valid({"ok": True, "sessionId": "", "deliveryId": "d"})
