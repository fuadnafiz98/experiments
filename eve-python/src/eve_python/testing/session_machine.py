"""Helpers for tests that drive the session machine: published facts folded into a session's
stored projection, open turns, parked steps and queued input.

Port of ``testing/session-machine.ts`` (upstream-eve/packages/eve/src). ``with_parked_step``
with ``requests`` uses ``ask_approvals`` from ``harness/hitl/approvals.py``, which is imported
when called.
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any

from eve_python.context.container import context_storage
from eve_python.harness.hitl.requests import write_hitl_state
from eve_python.harness.publication import events_of
from eve_python.harness.session_machine.commit import save_transition, session_view
from eve_python.harness.session_machine.current import (
    ensure_session_projection,
    fold_publication,
    fold_published_events,
)
from eve_python.harness.session_machine.state import (
    Batch,
    StepCoordinates,
    read_turn_state,
    write_turn_state,
)
from eve_python.harness.session_machine.transitions import suspend_step
from eve_python.harness.session_machine.view import stored_projection, suspended_steps
from eve_python.harness.types import (
    HarnessEmitFn,
    HarnessStepInput,
    ModelMessage,
    SessionEvent,
    SessionPublication,
    SessionStateMap,
)
from eve_python.kernel.projection import SESSION_PROJECTION_STATE_KEY, save_projection
from eve_python.protocol.projection import (
    SessionProjection,
    active_turn_id_of,
    initial_session_projection,
    latest_turn_id_of,
)
from eve_python.protocol.projection.fold_events import view_of_events
from eve_python.protocol.projection.tables import SessionView as PublicSessionView
from eve_python.shared.missing import MISSING


def with_published[S: Mapping[str, Any]](session: S, events: Sequence[SessionEvent]) -> S:
    projection = stored_projection(session.get("state"))
    return save_projection(
        session, fold_published_events(projection, events, "2026-01-01T00:00:00.000Z")
    )


def with_open_turn[S: Mapping[str, Any]](session: S, position: Mapping[str, Any]) -> S:
    """``position``: ``sequence``, ``turnId`` and ``stepIndex``?."""
    stored = stored_projection(session.get("state"))
    projection: SessionProjection = (
        {
            **stored,
            "view": {
                **stored["view"],
                "session": {**stored["view"]["session"], "turnCount": position["sequence"]},
            },
        }  # type: ignore[typeddict-item]
        if stored["view"]["session"]["turnCount"] < position["sequence"]
        and active_turn_id_of(stored) != position["turnId"]
        else stored
    )
    session = save_projection(session, projection)
    events: list[SessionEvent] = []
    if projection["view"]["session"]["status"] == "new":
        events.append({"type": "session.started", "data": {}})
    if active_turn_id_of(projection) != position["turnId"]:
        events.append(
            {
                "type": "turn.started",
                "data": {
                    "turnId": position["turnId"],
                    "follows": latest_turn_id_of(projection),
                    "cause": {"hook": "test"},
                },
            }
        )
    step_index = position.get("stepIndex")
    if step_index is not None:
        run_id = f"test_{position['turnId']}_{step_index}"
        scope = {"runId": run_id, "turnId": position["turnId"]}
        events.append(
            {
                "type": "model.requested",
                "data": {"runId": run_id, "owner": {"turnId": position["turnId"]}},
                "scope": scope,
            }
        )
        events.append(
            {
                "type": "model.started",
                "data": {"attempt": 0, "runId": run_id, "modelId": "test-model"},
                "scope": scope,
            }
        )
    return with_published(session, events)


def with_parked_step[S: Mapping[str, Any]](
    session: S,
    *,
    event: StepCoordinates | None = None,
    messages: Sequence[ModelMessage] | None = None,
    requests: Sequence[Mapping[str, Any]] | None = None,
    tasks: Sequence[Mapping[str, Any]] | None = None,
    response_auth_required_request_ids: Sequence[str] | None = None,
    requester: Any = MISSING,
) -> S:
    coordinates: StepCoordinates = (
        event if event is not None else {"sequence": 1, "stepIndex": 0, "turnId": "turn-1"}
    )
    opened = with_open_turn(session, coordinates)
    view = session_view(stored_projection(opened.get("state")), opened.get("state"))
    parked_messages = list(messages or [])
    parked_tasks = list(tasks or [])
    if len(requests or []) == 0:
        transition = suspend_step(
            view, event=coordinates, messages=parked_messages, tasks=parked_tasks
        )
    else:
        from eve_python.harness.hitl.approvals import ask_approvals  # type: ignore[import-not-found]

        transition = ask_approvals(
            view,
            event=coordinates,
            messages=parked_messages,
            tasks=parked_tasks,
            requester=requester,
            requests=list(requests or []),
            response_auth_required_request_ids=response_auth_required_request_ids,
        )
    return with_published(save_transition(opened, transition), transition["events"])


type TestEventHandler = Callable[
    [SessionEvent, Sequence[ModelMessage] | None], Awaitable[None] | None
]


def folding_handler(handle_event: TestEventHandler | None = None) -> HarnessEmitFn:
    async def emit(
        publication: SessionPublication, messages: Sequence[ModelMessage] | None = None
    ) -> None:
        ctx = context_storage.get_store()
        if ctx is not None:
            ensure_session_projection(ctx, None)
            fold_publication(ctx, publication)
        if handle_event is not None:
            await each_event(handle_event)(publication, messages)

    return emit  # type: ignore[return-value]


def each_event(handler: TestEventHandler) -> HarnessEmitFn:
    async def emit(
        publication: SessionPublication, messages: Sequence[ModelMessage] | None = None
    ) -> None:
        for event in events_of(publication):
            result = handler(event, messages)
            if inspect.isawaitable(result):
                await result

    return emit  # type: ignore[return-value]


def position_state(position: Mapping[str, Any]) -> SessionStateMap:
    """``position``: ``sequence``, ``turnId`` and ``stepIndex``?."""
    if position["turnId"] != "":
        return with_open_turn({"state": None}, position).get("state") or {}
    initial = initial_session_projection()
    return {
        SESSION_PROJECTION_STATE_KEY: {
            **initial,
            "view": {
                **initial["view"],
                "session": {"status": "open", "turnCount": position["sequence"]},
            },
        }
    }


def with_queued_input[S: Mapping[str, Any]](session: S, input: HarnessStepInput) -> S:
    return write_turn_state(session, {**read_turn_state(session.get("state")), "queued": input})


def parked_steps(session: Mapping[str, Any]) -> list[Batch]:
    return suspended_steps(session.get("state"))


def with_relays[S: Mapping[str, Any]](session: S, relays: Mapping[str, Any]) -> S:
    return write_hitl_state(session, {"relays": relays})


def tables_of(events: Sequence[SessionEvent]) -> PublicSessionView:
    return view_of_events(
        [
            {
                **event,
                "meta": {
                    "at": "2026-10-09T00:00:00.000Z",
                    "endOfLine": True,
                    "position": {"index": 0, "line": line},
                },
            }
            for line, event in enumerate(events)
        ]
    )["view"]
