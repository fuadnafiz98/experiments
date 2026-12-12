"""The unions of every fact and every progress record, and the event a reader reads back.

Port of ``protocol/session-events/facts.ts`` and ``protocol/session-event.ts``
(upstream-eve/packages/eve/src).
"""

from typing import Any, NotRequired, TypedDict

from eve_python.protocol.events.envelope import FactPosition
from eve_python.protocol.events.families.call import CallFact, CallProgressRecord
from eve_python.protocol.events.families.child import ChildFact
from eve_python.protocol.events.families.content import ContentFact, ContentProgress
from eve_python.protocol.events.families.context import ContextFact
from eve_python.protocol.events.families.data import DataFact
from eve_python.protocol.events.families.delivery import DeliveryFact
from eve_python.protocol.events.families.interaction import InteractionFact
from eve_python.protocol.events.families.model import ModelFact
from eve_python.protocol.events.families.response import ResponseFact
from eve_python.protocol.events.families.session import SessionFact
from eve_python.protocol.events.families.task import TaskFact
from eve_python.protocol.events.families.turn import TurnFact
from eve_python.protocol.events.families.usage import UsageFact

type Fact = (
    SessionFact
    | DeliveryFact
    | TurnFact
    | ModelFact
    | ContentFact
    | CallFact
    | TaskFact
    | InteractionFact
    | ResponseFact
    | ChildFact
    | ContextFact
    | DataFact
    | UsageFact
)
"""A decision the machine made, or an observation it accepted. Facts are grouped by commit."""

type Progress = ContentProgress | CallProgressRecord
"""A preview of a value a fact will complete. Never folded into the lifecycle tables."""

type SessionEvent = Fact | Progress
"""What a session publishes: v27 facts and progress records."""


class SessionEventMeta(TypedDict):
    """Where and when a reader read one event back. Never on the wire: readers attach it."""

    position: FactPosition
    at: str
    endOfLine: NotRequired[bool]
    next: NotRequired[int]


class SessionStreamEvent(TypedDict):
    """One event as a reader reads it back: the envelope plus ``meta``."""

    type: str
    scope: NotRequired[Any]
    data: Any
    meta: SessionEventMeta
