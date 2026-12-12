"""The harness's shared types: the session, step inputs, publications.

Port of the parts of ``harness/types.ts`` (upstream-eve/packages/eve/src) that the session
machine uses. Everything persisted is a plain dict with eve's camelCase keys. Events (facts and
progress records) are dicts too; ``Commit`` is a list of facts and ``SessionPublication`` a commit
or one progress record.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, NotRequired, Protocol, TypedDict

type SessionEvent = dict[str, Any]
"""A fact or progress record, ``{"type", "data", "scope"?}``."""

type ModelMessage = dict[str, Any]
"""An AI SDK ``ModelMessage`` as JSON."""

type SessionStateMap = Mapping[str, Any]

type Commit = list[SessionEvent]
"""The facts of one commit, in order."""

type SessionPublication = Commit | SessionEvent
"""A commit (a list of facts) or one progress record (a dict)."""

type HandleEventFn = Callable[[SessionPublication, Sequence[ModelMessage] | None], Awaitable[None]]
type HarnessEmitFn = HandleEventFn


class PromptMeasurement(TypedDict):
    inputTokens: int
    promptMessageCount: int
    requestEnvelopeTokens: NotRequired[int]


class CompactionState(TypedDict, total=False):
    estimateRatio: float
    lastKnownInputTokens: int
    lastKnownPromptMessageCount: int
    recentRewrite: bool
    requestEnvelopeTokens: int
    measurementsByModel: dict[str, PromptMeasurement]


class HarnessSessionBase(TypedDict):
    compaction: CompactionState
    continuationToken: str
    sessionId: str
    outputSchema: NotRequired[dict[str, Any]]
    rootSessionId: NotRequired[str]
    sandboxState: NotRequired[Any]
    state: NotRequired[dict[str, Any] | None]


class HarnessSession(HarnessSessionBase):
    history: list[ModelMessage]


class ControlDelivery(TypedDict):
    deliveryId: str
    principal: NotRequired[dict[str, Any]]


class SubmittedAnswer(TypedDict):
    interactionId: str
    optionId: NotRequired[str]
    text: NotRequired[str]
    responseId: str
    deliveryId: str
    responder: NotRequired[dict[str, Any] | None]


class AuthorizationCallbackInput(TypedDict):
    attemptId: str
    callback: Any
    connectionName: str


class HarnessStepInput(TypedDict, total=False):
    answers: list[SubmittedAnswer]
    message: Any
    context: list[str]
    history: list[Any]
    outputSchema: dict[str, Any]
    auth: dict[str, Any] | None
    authorizationCallbacks: list[AuthorizationCallbackInput]
    initiator: dict[str, Any] | None
    steeredBy: list[dict[str, Any]]
    runtimeActionResults: list[dict[str, Any]]
    delegatedUsage: dict[str, dict[str, Any]]
    deliveries: list[dict[str, Any]]
    principalPolicy: Literal["match", "retain"]
    turnPolicy: Literal["steer", "queue"]
    uploadPolicy: Any


class HarnessToolDefinition(Protocol):
    """The parts of a tool definition the session machine reads (``harness/execute-tool.ts``)."""

    @property
    def approval(self) -> Any: ...


class HarnessToolLookup(Protocol):
    def get(self, name: str, /) -> Any: ...


class StepCoordinates(TypedDict):
    sequence: int
    stepIndex: int
    turnId: str


def with_state[T: Mapping[str, Any]](session: T, state: Mapping[str, Any] | None) -> T:
    """``{ ...session, state }``: a ``None`` state (TS ``undefined``) leaves the key out."""
    out: Any = {key: value for key, value in session.items() if key != "state"}
    if state is not None:
        out["state"] = state
    return out  # type: ignore[no-any-return]


# --- Appended by the execution/core port: the step and kernel-config types of
# ``harness/types.ts`` (``StepOutcome``, ``StepResult``, ``StepFn``, ``HarnessToolMap``,
# ``KernelConfig``). Outcomes and results are JSON-shaped dicts with eve's keys; the kernel
# config holds callbacks, so it is a dataclass with snake_case fields.

type StepOutcome = dict[str, Any]
"""``{"kind": "continue", "checkpoint"?: True}`` | ``{"kind": "waiting", "hold"?, "wakeAt"?}``
| ``{"kind": "settled", "turn"?: {"output", "isError"?}}`` | ``{"kind": "idle"}``
| ``{"kind": "ended", "output", "isError"?}``."""


class StepResult(TypedDict):
    session: HarnessSession
    outcome: StepOutcome


type StepFn = Callable[[HarnessSession, HarnessStepInput | None], Awaitable[StepResult]]

type HarnessToolMap = Mapping[str, Any]
"""Tool name to ``eve_python.harness.execute_tool.HarnessToolDefinition``."""


@dataclass(frozen=True, kw_only=True, eq=False)
class KernelConfig:
    """``KernelConfig``: what one kernel step runs with.

    ``control`` is ``async (runtime, store) -> StepResult``; ``checkpoint`` is
    ``async (session) -> None``; ``handle_event`` is ``async (publication, messages) -> None``;
    ``resolve_model`` is ``async (reference) -> RuntimeModel``; ``external_usage`` is
    ``async (session_id) -> TokenUsage | None``. ``continuations`` are
    ``execution.core.continuation_driver.ContinuationDriver`` objects.
    """

    ctx: Any
    resolve_model: Callable[[Any], Awaitable[Any]]
    tools: HarnessToolMap
    steering_signal: Any = None
    abort_signal: Any = None
    capabilities: Mapping[str, Any] | None = None
    checkpoint: Callable[[HarnessSession], Awaitable[None]] | None = None
    continuations: Sequence[Any] | None = None
    now: Callable[[], int] | None = None
    environment: str | None = None
    eve_version: str | None = None
    session_usage_limit: Any = None
    external_usage: Callable[[str], Awaitable[Any]] | None = None
    control: Callable[[Any, Any], Awaitable[StepResult]] | None = None
    control_delivery: ControlDelivery | None = None
    defer_caller_steered_clear: bool = False
    eager_tool_execution: bool = False
    handle_event: HandleEventFn | None = None
    host_ports: Any = None
    instrumentation: Any = None
    set_attributes: Callable[[Mapping[str, Any]], Awaitable[None]] | None = None
    sign_in_completions: Any = None
    typed_answers: bool | None = None
    runtime_identity: Mapping[str, Any] | None = None
