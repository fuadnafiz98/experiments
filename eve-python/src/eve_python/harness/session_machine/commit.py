"""Transitions: the facts a step commits together with its turn-state and history changes.

Port of ``harness/session-machine/commit.ts`` (upstream-eve/packages/eve/src). A
``Transition`` is a dict: ``turn``, ``events``, optionally ``history`` (a ``HistoryChange``) and
the ``HitlStateChange`` keys (``signIns``, ``relays``, ``responders``, ``responderContext``).
Some transitions carry extra result keys (``answered``, ``stopped``, ...).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, NotRequired, TypedDict

from eve_python.harness.hitl.requests import read_hitl_state, write_hitl_state
from eve_python.harness.interaction_facts import sign_in_interaction_id
from eve_python.harness.session_machine.history import HistoryChange, change_history
from eve_python.harness.session_machine.state import TurnState, read_turn_state, write_turn_state
from eve_python.harness.session_machine.suspended_steps import batch_continuations
from eve_python.harness.session_machine.view import SessionView
from eve_python.harness.types import Commit, ModelMessage, SessionEvent, SessionPublication
from eve_python.protocol.projection import SessionProjection


class Transition(TypedDict):
    turn: TurnState
    events: list[SessionEvent]
    history: NotRequired[HistoryChange]
    signIns: NotRequired[list[dict[str, Any]]]
    relays: NotRequired[dict[str, Any]]
    responders: NotRequired[dict[str, Any]]
    responderContext: NotRequired[dict[str, list[str] | None]]


def transition(**change: Any) -> Any:
    """Builds a transition from keyword fields named as eve names them (``turn``, ``events``,
    ``history``, ``signIns``, ...). Fields given as ``None`` are left out (TS ``undefined``)."""
    return {key: value for key, value in change.items() if value is not None}


def transition_of(change: Mapping[str, Any]) -> Any:
    """``transition(change)`` for a change built as a dict."""
    return dict(change)


def unchanged_by(commit: Commit, turn: TurnState) -> Transition:
    return {"events": list(commit), "turn": turn}


type Publish = Callable[[SessionPublication, Sequence[ModelMessage] | None], Awaitable[None]]


def commit_of(facts: Sequence[SessionEvent]) -> Commit:
    return list(facts)


def commit_transitions(transitions: Sequence[Mapping[str, Any]]) -> Commit:
    return commit_of([event for change in transitions for event in change["events"]])


def join_commits(publications: Sequence[SessionPublication]) -> list[SessionPublication]:
    joined: list[SessionPublication] = []
    for publication in publications:
        last = joined[-1] if joined else None
        if isinstance(publication, list) and isinstance(last, list):
            joined[-1] = commit_of([*last, *publication])
        elif not isinstance(publication, list) or len(publication) > 0:
            joined.append(publication)
    return joined


def session_view(projection: SessionProjection, state: Mapping[str, Any] | None) -> SessionView:
    hitl = read_hitl_state(state)
    turn = read_turn_state(state)
    continuations = batch_continuations(turn["batches"])
    interactions = projection["view"]["interactions"]
    return {
        "projection": projection,
        "relayedRequestIds": set(hitl["relays"]),
        "responders": hitl["responders"],
        "responderContext": hitl["responderContext"],
        "signIns": [
            challenge
            for challenge in hitl["signIns"]
            if (interactions.get(sign_in_interaction_id(challenge)) or {}).get("status")
            != "settled"
        ],
        "turn": {**turn, "continuations": continuations} if len(continuations) > 0 else turn,  # type: ignore[typeddict-item]
    }


async def apply_transition[T: Mapping[str, Any]](
    session: T,
    change: Mapping[str, Any],
    publish: Publish,
    messages: Sequence[ModelMessage] | None = None,
) -> T:
    if len(change["events"]) > 0:
        await publish(commit_of(change["events"]), messages)
    return save_transition(session, change)


def save_transition[T: Mapping[str, Any]](session: T, change: Mapping[str, Any]) -> T:
    next = write_turn_state(write_hitl_state(session, change), change["turn"])
    if change.get("history") is None:
        return next
    if "history" not in next:
        raise RuntimeError("A transition that changes history needs the session's history.")
    return change_history(next, change["history"])


def committed_messages(change: Mapping[str, Any]) -> list[ModelMessage]:
    history = change.get("history")
    return list(history["append"]) if history is not None and "append" in history else []


def drop_closed_records[T: Mapping[str, Any]](session: T, projection: SessionProjection) -> T:
    return write_hitl_state(session, {}, projection["view"])
