"""The human-in-the-loop records a session keeps in its state: sign-ins, responders, relays.

Port of ``harness/hitl/requests.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any, TypedDict

from eve_python.harness.authorization import AuthorizationChallenge
from eve_python.harness.hitl.relays import Relay, parse_relay
from eve_python.harness.hitl.sign_ins import resolve_active_authorization_challenges
from eve_python.harness.interaction_facts import sign_in_interaction_id
from eve_python.harness.types import with_state
from eve_python.kernel.session_state import SESSION_STATE_KEYS
from eve_python.protocol.projection.tables import SessionView
from eve_python.shared.guards import is_object

REQUESTS_KEY = SESSION_STATE_KEYS["hitlRequests"]


class HitlState(TypedDict):
    signIns: list[AuthorizationChallenge]
    responders: dict[str, Any]
    responderContext: dict[str, list[str]]
    relays: dict[str, Relay]


class HitlStateChange(TypedDict, total=False):
    """A change to the stored records. In ``responderContext``, ``None`` deletes the entry
    (TS ``undefined``)."""

    signIns: list[AuthorizationChallenge]
    relays: dict[str, Relay]
    responders: dict[str, Any]
    responderContext: dict[str, list[str] | None]


def _read_requests(state: Mapping[str, Any] | None) -> dict[str, Any]:
    requests = None if state is None else state.get(REQUESTS_KEY)
    return requests if is_object(requests) else {}


def _record(value: object) -> dict[str, Any]:
    return value if is_object(value) else {}


def _relays_of(raw: Mapping[str, Any]) -> dict[str, Relay]:
    relays: dict[str, Relay] = {}
    for id, value in _record(raw.get("relays")).items():
        relay = parse_relay(value)
        if relay is not None:
            relays[id] = relay
    return relays


def read_hitl_state(state: Mapping[str, Any] | None) -> HitlState:
    raw = _read_requests(state)
    sign_ins = raw.get("signIns")
    return {
        "signIns": sign_ins if isinstance(sign_ins, list) else [],
        "responders": _record(raw.get("responders")),
        "responderContext": _record(raw.get("responderContext")),
        "relays": _relays_of(raw),
    }


def holds_hitl_requests(state: Mapping[str, Any] | None) -> bool:
    if state is None or REQUESTS_KEY not in state:
        return False
    requests = state[REQUESTS_KEY]
    if requests is None:
        return False
    if not is_object(requests):
        return True
    relays = requests.get("relays", _ABSENT)
    return "signIns" in requests or (
        relays is not _ABSENT and (not is_object(relays) or len(relays) > 0)
    )


_ABSENT: Any = object()


def _kept[V](values: Mapping[str, V], keep: Callable[[str], bool]) -> dict[str, V]:
    return {id: value for id, value in values.items() if keep(id)}


def write_hitl_state[T: Mapping[str, Any]](
    session: T, change: Mapping[str, Any], view: SessionView | None = None
) -> T:
    state = session.get("state")
    stored = _ABSENT if state is None or REQUESTS_KEY not in state else state[REQUESTS_KEY]
    if (
        change.get("signIns") is None
        and change.get("relays") is None
        and change.get("responders") is None
        and change.get("responderContext") is None
        and stored is not _ABSENT
        and stored is not None
        and not is_object(stored)
    ):
        return session
    raw = _read_requests(state)
    current = read_hitl_state(state)
    next: dict[str, Any] = dict(raw)

    def put(kind: str, value: Any) -> None:
        if len(value) > 0:
            next[kind] = value
        else:
            next.pop(kind, None)

    if change.get("signIns") is not None or (view is not None and len(current["signIns"]) > 0):
        sign_ins = change.get("signIns")
        put(
            "signIns",
            [
                challenge
                for challenge in resolve_active_authorization_challenges(
                    current["signIns"] if sign_ins is None else sign_ins
                )
                if view is None
                or (view["interactions"].get(sign_in_interaction_id(challenge)) or {}).get("status")
                != "settled"
            ],
        )
    if change.get("relays") is not None or (view is not None and len(current["relays"]) > 0):
        relays = {**_record(raw.get("relays")), **(change.get("relays") or {})}

        def keep_relay(id: str) -> bool:
            return (
                view is None
                or parse_relay(relays[id]) is None
                or (view["interactions"].get(id) or {}).get("status") == "open"
            )

        put("relays", _kept(relays, keep_relay))
    responders = current["responders"]
    if change.get("responders") is not None or view is not None:

        def keep_responder(id: str) -> bool:
            if view is None:
                return True
            row = view["responses"].get(id)
            status = "settled" if row is None or row.get("status") is None else row["status"]
            return bool(status != "settled")

        responders = _kept(
            {**current["responders"], **(change.get("responders") or {})}, keep_responder
        )
        put("responders", responders)
    if change.get("responderContext") is not None or view is not None:
        live_context_ids = (
            None
            if view is None
            else {
                entry["contextId"]
                for entry in responders.values()
                if entry.get("contextId") is not None
            }
        )
        merged: dict[str, list[str]] = dict(current["responderContext"])
        for id, context in (change.get("responderContext") or {}).items():
            if context is None:
                merged.pop(id, None)
            else:
                merged[id] = context
        put(
            "responderContext",
            _kept(merged, lambda id: live_context_ids is None or id in live_context_ids),
        )
    out_state: dict[str, Any] = dict(state or {})
    out_state.pop(REQUESTS_KEY, None)
    if len(next) > 0:
        out_state[REQUESTS_KEY] = next
    return with_state(session, out_state if len(out_state) > 0 else None)
