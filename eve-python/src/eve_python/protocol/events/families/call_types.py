"""Payload types of the ``call`` family. Builders and schemas are in :mod:`.call`.

Port of ``protocol/session-events/families/call-types.ts`` (upstream-eve/packages/eve/src).
"""

from typing import Literal, NotRequired, TypedDict

from eve_python.protocol.events.envelope import Cause, ErrorInfo, Scope, ValueReference
from eve_python.protocol.events.json import JsonValue


class RunCallOwner(TypedDict):
    runId: str


class CallCallOwner(TypedDict):
    callId: str


class TurnCallOwner(TypedDict):
    turnId: str


type CallOwner = RunCallOwner | CallCallOwner | TurnCallOwner
"""What made a call: a model run, the call it runs inside, or its turn."""

CapabilityKind = Literal["tool", "agent", "skill", "control"]
"""What a call can invoke. A newer eve can add one: keep a default branch."""


class Capability(TypedDict):
    kind: CapabilityKind
    name: str
    label: NotRequired[str]
    remote: NotRequired[Literal[True]]
    hidden: NotRequired[Literal[True]]


class CallInputData(TypedDict):
    callId: str
    name: NotRequired[str]
    kind: NotRequired[CapabilityKind]
    delta: str


class CallRequestedData(TypedDict):
    callId: str
    owner: CallOwner
    capability: Capability
    input: NotRequired[JsonValue]
    inputRef: NotRequired[ValueReference]
    inputError: NotRequired[ErrorInfo]


class PolicyClearance(TypedDict):
    policy: str


class InteractionClearance(TypedDict):
    interactionId: str


type ClearedBy = PolicyClearance | InteractionClearance
"""What cleared a call to run. Absent when it needed no approval."""


class CallStartedData(TypedDict):
    callId: str
    clearedBy: NotRequired[ClearedBy]
    taskId: NotRequired[str]


class CallProgressData(TypedDict):
    callId: str
    output: JsonValue
    label: NotRequired[str]


CallOutcome = Literal["completed", "failed", "rejected", "interrupted", "abandoned"]


class OutputOf(TypedDict):
    callId: str


class CallSettledData(TypedDict):
    callId: str
    outcome: CallOutcome
    output: NotRequired[JsonValue]
    outputRef: NotRequired[ValueReference]
    outputOf: NotRequired[OutputOf]
    error: NotRequired[ErrorInfo]
    reason: NotRequired[str]
    cause: NotRequired[Cause]
    label: NotRequired[str]


class CallInput(TypedDict):
    type: Literal["call.input"]
    scope: NotRequired[Scope]
    data: CallInputData


class CallRequested(TypedDict):
    type: Literal["call.requested"]
    scope: NotRequired[Scope]
    data: CallRequestedData


class CallStarted(TypedDict):
    type: Literal["call.started"]
    scope: NotRequired[Scope]
    data: CallStartedData


class CallProgress(TypedDict):
    type: Literal["call.progress"]
    scope: NotRequired[Scope]
    data: CallProgressData


class CallSettled(TypedDict):
    type: Literal["call.settled"]
    scope: NotRequired[Scope]
    data: CallSettledData


type CallFact = CallRequested | CallStarted | CallSettled
type CallProgressRecord = CallInput | CallProgress
