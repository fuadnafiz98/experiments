"""The turn state a session keeps between steps: parked batches of tool work, queued input,
remembered approvals.

Port of ``harness/session-machine/state.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Literal, NotRequired, TypedDict

from eve_python.approval.evaluation import RememberedApproval, RememberRequest
from eve_python.harness.types import HarnessStepInput, ModelMessage, with_state
from eve_python.kernel.session_state import SESSION_STATE_KEYS, session_state_slot


class StepCoordinates(TypedDict):
    sequence: int
    stepIndex: int
    turnId: str


class ApprovalAskCall(TypedDict):
    callId: str
    toolName: str
    input: dict[str, Any]
    version: NotRequired[str]


class ApprovalAsk(TypedDict):
    interactionId: str
    call: ApprovalAskCall
    request: dict[str, Any]
    callerOnly: NotRequired[Literal[True]]
    remember: NotRequired[RememberRequest]


class ApprovedCall(TypedDict):
    call: ApprovalAskCall
    interactionId: NotRequired[str]
    signIns: NotRequired[list[dict[str, Any]]]
    responder: NotRequired[dict[str, Any]]


class ApprovalHold(TypedDict):
    interactionId: str
    request: dict[str, Any]
    remember: NotRequired[RememberRequest]
    callerOnly: NotRequired[Literal[True]]
    responseAuth: NotRequired[Literal[True]]


type WorkPhase = dict[str, Any]
"""A ``GenericWorkPhase`` (``kernel/work-phase``): ``{"kind": ..., ...}``."""


class WorkCall(TypedDict):
    toolName: str
    input: dict[str, Any]
    version: NotRequired[str]


class Work(TypedDict):
    call: WorkCall
    phase: WorkPhase


class Batch(TypedDict):
    key: StepCoordinates
    assistant: list[ModelMessage]
    work: dict[str, Work]
    owner: NotRequired[str]
    excludedTools: NotRequired[list[str]]
    endsTurn: NotRequired[Literal[True]]
    requester: NotRequired[dict[str, Any] | None]


class HarnessNextState(TypedDict):
    continuations: dict[str, int]
    tags: dict[str, str]
    steps: int
    lastReason: NotRequired[Literal["call"]]


class TurnState(TypedDict):
    batches: list[Batch]
    remembered: Mapping[str, RememberedApproval]
    queued: NotRequired[HarnessStepInput]
    next: NotRequired[HarnessNextState]


EMPTY_TURN_STATE: TurnState = {"batches": [], "remembered": {}}

_TURN_STATE = session_state_slot(SESSION_STATE_KEYS["turnState"])


def read_turn_state(state: Mapping[str, Any] | None) -> TurnState:
    raw = _TURN_STATE.read(state)
    if raw is None:
        return EMPTY_TURN_STATE
    if not isinstance(raw.get("batches"), list) or "suspended" in raw:
        raise ValueError(
            f'Session state "{_TURN_STATE.key}" holds a pre-v20 turn shape without batches; '
            "migrate the checkpoint before reading it."
        )
    turn: TurnState = raw
    return turn


def write_turn_state[T: Mapping[str, Any]](session: T, turn: Mapping[str, Any]) -> T:
    persisted: dict[str, Any] = {"batches": turn["batches"], "remembered": turn["remembered"]}
    if turn.get("queued") is not None:
        persisted["queued"] = turn["queued"]
    if turn.get("next") is not None:
        persisted["next"] = turn["next"]
    empty = (
        len(persisted["batches"]) == 0
        and "queued" not in persisted
        and "next" not in persisted
        and len(persisted["remembered"]) == 0
    )
    return with_state(
        session, _TURN_STATE.write(session.get("state"), None if empty else persisted)
    )
