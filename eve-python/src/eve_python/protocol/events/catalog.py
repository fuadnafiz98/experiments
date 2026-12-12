"""The catalog of fact and progress types: family, lifecycle role, id field, and outcomes.

Port of ``protocol/session-events/catalog.ts`` (upstream-eve/packages/eve/src).
"""

from typing import Final, Literal, NamedTuple, get_args

from eve_python.protocol.events.families.call_types import CallOutcome
from eve_python.protocol.events.families.context import ContextOutcome
from eve_python.protocol.events.families.delivery import DeliveryOutcome
from eve_python.protocol.events.families.interaction import InteractionOutcome
from eve_python.protocol.events.families.model import ModelOutcome
from eve_python.protocol.events.families.response import ResponseOutcome
from eve_python.protocol.events.families.session import SessionOutcome
from eve_python.protocol.events.families.task import TaskOutcome
from eve_python.protocol.events.families.turn import TurnOutcome

Family = Literal[
    "session",
    "delivery",
    "turn",
    "model",
    "content",
    "call",
    "task",
    "interaction",
    "response",
    "child",
    "context",
    "data",
    "usage",
]
"""The ``family`` part of a ``family.verb`` type."""

FactRole = Literal["introduces", "updates", "terminal", "complete", "record"]
"""A fact's role in its family's lifecycle. ``complete`` introduces and ends at once (a content
part); ``record`` has no lifecycle."""


class FactDescriptor(NamedTuple):
    family: Family
    role: FactRole
    id_field: str
    """The payload field that names the entity the fact is about; empty when there is none."""


class ProgressDescriptor(NamedTuple):
    family: Family
    id_field: str


SESSION_OUTCOMES: Final[tuple[str, ...]] = get_args(SessionOutcome)
DELIVERY_OUTCOMES: Final[tuple[str, ...]] = get_args(DeliveryOutcome)
TURN_OUTCOMES: Final[tuple[str, ...]] = get_args(TurnOutcome)
MODEL_OUTCOMES: Final[tuple[str, ...]] = get_args(ModelOutcome)
CALL_OUTCOMES: Final[tuple[str, ...]] = get_args(CallOutcome)
TASK_OUTCOMES: Final[tuple[str, ...]] = get_args(TaskOutcome)
INTERACTION_OUTCOMES: Final[tuple[str, ...]] = get_args(InteractionOutcome)
RESPONSE_OUTCOMES: Final[tuple[str, ...]] = get_args(ResponseOutcome)
CONTEXT_OUTCOMES: Final[tuple[str, ...]] = get_args(ContextOutcome)

TERMINAL_OUTCOMES: Final[dict[str, tuple[str, ...]]] = {
    "call.settled": CALL_OUTCOMES,
    "context.settled": CONTEXT_OUTCOMES,
    "delivery.settled": DELIVERY_OUTCOMES,
    "interaction.settled": INTERACTION_OUTCOMES,
    "model.settled": MODEL_OUTCOMES,
    "response.settled": RESPONSE_OUTCOMES,
    "session.ended": SESSION_OUTCOMES,
    "task.ended": TASK_OUTCOMES,
    "turn.settled": TURN_OUTCOMES,
}
"""Each terminal's closed outcome set. A value outside it is a contract violation."""

FACT_CATALOG: Final[dict[str, FactDescriptor]] = {
    "call.requested": FactDescriptor("call", "introduces", "callId"),
    "call.settled": FactDescriptor("call", "terminal", "callId"),
    "call.started": FactDescriptor("call", "updates", "callId"),
    "child.opened": FactDescriptor("child", "introduces", "sessionId"),
    "child.sent": FactDescriptor("child", "record", "sessionId"),
    "content.completed": FactDescriptor("content", "complete", "partId"),
    "context.settled": FactDescriptor("context", "terminal", "changeId"),
    "context.started": FactDescriptor("context", "introduces", "changeId"),
    "data.emitted": FactDescriptor("data", "record", ""),
    "delivery.admitted": FactDescriptor("delivery", "introduces", "deliveryId"),
    "delivery.consumed": FactDescriptor("delivery", "updates", "deliveryId"),
    "delivery.settled": FactDescriptor("delivery", "terminal", "deliveryId"),
    "interaction.opened": FactDescriptor("interaction", "introduces", "interactionId"),
    "interaction.settled": FactDescriptor("interaction", "terminal", "interactionId"),
    "model.requested": FactDescriptor("model", "introduces", "runId"),
    "model.retried": FactDescriptor("model", "updates", "runId"),
    "model.settled": FactDescriptor("model", "terminal", "runId"),
    "model.started": FactDescriptor("model", "updates", "runId"),
    "response.admitted": FactDescriptor("response", "updates", "responseId"),
    "response.settled": FactDescriptor("response", "terminal", "responseId"),
    "response.submitted": FactDescriptor("response", "introduces", "responseId"),
    "session.ended": FactDescriptor("session", "terminal", ""),
    "session.started": FactDescriptor("session", "introduces", ""),
    "task.ended": FactDescriptor("task", "terminal", "taskId"),
    "task.started": FactDescriptor("task", "introduces", "taskId"),
    "turn.paused": FactDescriptor("turn", "updates", "turnId"),
    "turn.settled": FactDescriptor("turn", "terminal", "turnId"),
    "turn.started": FactDescriptor("turn", "introduces", "turnId"),
    "usage.recorded": FactDescriptor("usage", "record", ""),
}
"""Every fact type the session stream records."""

PROGRESS_CATALOG: Final[dict[str, ProgressDescriptor]] = {
    "call.input": ProgressDescriptor("call", "callId"),
    "call.progress": ProgressDescriptor("call", "callId"),
    "content.delta": ProgressDescriptor("content", "partId"),
}
"""Every progress record type."""

FactType = str
ProgressType = str


def is_fact_type(type: object) -> bool:
    return isinstance(type, str) and type in FACT_CATALOG


def is_progress_type(type: object) -> bool:
    return isinstance(type, str) and type in PROGRESS_CATALOG


def is_terminal_type(type: object) -> bool:
    return isinstance(type, str) and type in TERMINAL_OUTCOMES


def is_known_outcome(type: str, outcome: object) -> bool:
    return isinstance(outcome, str) and outcome in TERMINAL_OUTCOMES[type]


def content_phase(phase: object) -> Literal["narration", "reply"]:
    """A part's phase as readers treat it: anything but ``reply`` narrates."""
    return "reply" if phase == "reply" else "narration"
