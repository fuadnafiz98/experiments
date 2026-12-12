"""One kernel step's runtime and session store, and the turn-level helpers built on them.

Port of ``execution/core/step-session.ts`` (upstream-eve/packages/eve/src).

``StepRuntime`` is what a step runs with (the kernel config, the context, the resolved host
ports). ``SessionStore`` holds the step's current ``HarnessSession`` and applies transitions to
it: ``store.session()``, ``store.view()``, ``store.position()``, ``store.set_session(next)``,
``await store.apply(transition_or_commit, messages=None)`` and
``await store.publish(publication, messages=None)``.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence, Set
from dataclasses import dataclass
from typing import Any, cast

from eve_python.context.core_host import resolved_core_host
from eve_python.context.key import resolve_key
from eve_python.context.keys import (
    ParentSessionKey,
    ScheduleIdKey,
    SessionCallbackKey,
    SessionPredecessorKey,
)
from eve_python.context.logging import create_error_id, create_logger
from eve_python.definitions.harness.stack import (
    DefinitionFailedError,
    evaluate_step_values,
    is_dynamic_model_selection_error,
)
from eve_python.execution.core.continuation_driver import inspect_continuations
from eve_python.harness.messages import validate_harness_model_messages
from eve_python.harness.session_machine.commit import (
    Publish,
    apply_transition,
    drop_closed_records,
    session_view,
    unchanged_by,
)
from eve_python.harness.session_machine.current import StepProjection, record_applied_session
from eve_python.harness.session_machine.transitions import fail, receive
from eve_python.harness.session_machine.view import (
    SessionView,
    TurnPosition,
    active_turn_id,
    own_open_request_ids,
    runtime_wait,
    turn_position,
)
from eve_python.harness.turn_cancellation import is_turn_cancellation, throw_if_turn_aborted
from eve_python.harness.types import (
    HarnessSession,
    HarnessStepInput,
    KernelConfig,
    ModelMessage,
    SessionPublication,
    StepResult,
)
from eve_python.kernel.wait import SessionWait, WaitFacts, session_wait
from eve_python.protocol.projection import active_turn_id_of
from eve_python.shared.client_context import has_waking_turn_input
from eve_python.shared.errors import to_error_message
from eve_python.shared.missing import MISSING

log = create_logger("harness.step")


def now_ms() -> int:
    """``Date.now()``."""
    import time

    return int(time.time() * 1000)


class SessionStore:
    """``SessionStore``: the step's current session and the transitions applied to it."""

    def __init__(
        self,
        *,
        session: HarnessSession,
        live: StepProjection,
        publish: Publish,
        ctx: Any,
    ) -> None:
        self._session = session
        self._live = live
        self._publish = publish
        self._ctx = ctx

    def session(self) -> HarnessSession:
        return self._session

    def view(self) -> SessionView:
        return session_view(self._live.read(), self._session.get("state"))

    def position(self) -> TurnPosition:
        return turn_position(self._live.read())

    def set_session(self, next: HarnessSession) -> None:
        self._session = next

    async def apply(
        self,
        change: Mapping[str, Any] | Sequence[Any],
        messages: Sequence[ModelMessage] | None = None,
    ) -> None:
        """Applies a ``Transition`` (a dict with ``events``) or a ``Commit`` (a list of facts)."""
        transition = (
            change
            if isinstance(change, Mapping) and "events" in change
            else unchanged_by(cast(list[Any], change), self.view()["turn"])
        )
        self._session = drop_closed_records(
            await apply_transition(self._session, transition, self._publish, messages),
            self._live.read(),
        )
        if self._ctx is not None:
            record_applied_session(self._ctx, self._session)

    async def publish(
        self, publication: SessionPublication, messages: Sequence[ModelMessage] | None = None
    ) -> None:
        await self._publish(publication, messages)


@dataclass(frozen=True, kw_only=True, eq=False)
class StepRuntime:
    """``StepRuntime``. ``host_ports`` is the resolved core host (``context.core_host``)."""

    config: KernelConfig
    consume_defer_caller_steered_clear: Callable[[], bool]
    ctx: Any
    emit: Callable[[SessionPublication, Sequence[ModelMessage] | None], Awaitable[None]] | None
    ends_turn: bool
    final_reply_only: bool
    has_delegated_caller: bool
    host_ports: Any
    instrumentation: Any
    set_framework_tools: Callable[[Set[str]], None]
    is_framework_tool: Callable[[str], bool]


class _StepSourceView:
    """``stepSourceOf``'s object: ``session`` reads the store each time."""

    def __init__(self, runtime: Any, store: Any) -> None:
        self.config = runtime.config
        self.ctx = runtime.ctx
        self.ends_turn = runtime.ends_turn
        self.final_reply_only = runtime.final_reply_only
        self._store = store

    @property
    def session(self) -> HarnessSession:
        return cast(HarnessSession, self._store.session())

    def view(self) -> SessionView:
        return cast(SessionView, self._store.view())


def step_source_of(runtime: Any, store: Any) -> _StepSourceView:
    return _StepSourceView(runtime, store)


def _resolve_host(host_ports: Any) -> Any:
    if host_ports is None:
        return resolved_core_host()
    from eve_python.context import core_host as core_host_module

    resolve = getattr(core_host_module, "resolve_core_host", None)
    return host_ports if resolve is None else resolve(host_ports)


def create_step_runtime_and_store(
    *,
    config: KernelConfig,
    ctx: Any,
    emit: Callable[[SessionPublication, Sequence[ModelMessage] | None], Awaitable[None]] | None,
    instrumentation: Any,
    is_framework_tool: Callable[[str], bool],
    live: StepProjection,
    publish: Publish,
    session: HarnessSession,
    set_framework_tools: Callable[[Set[str]], None],
    consume_defer_caller_steered_clear: Callable[[], bool] | None = None,
) -> tuple[StepRuntime, SessionStore]:
    has_delegated_caller = ctx is not None and (
        ctx.get(ParentSessionKey) is not None or ctx.get(SessionCallbackKey) is not None
    )
    store = SessionStore(session=session, live=live, publish=publish, ctx=ctx)
    runtime = StepRuntime(
        config=config,
        consume_defer_caller_steered_clear=consume_defer_caller_steered_clear or (lambda: False),
        ctx=ctx,
        emit=emit,
        ends_turn=not has_delegated_caller and session.get("outputSchema") is None,
        final_reply_only=has_delegated_caller
        or (ctx is not None and ctx.get(ScheduleIdKey) is not None),
        has_delegated_caller=has_delegated_caller,
        host_ports=_resolve_host(config.host_ports),
        instrumentation=instrumentation,
        is_framework_tool=is_framework_tool,
        set_framework_tools=set_framework_tools,
    )
    return runtime, store


def working_task_ids(runtime: Any, session: Mapping[str, Any]) -> list[str]:
    """``runtime.hostPorts.backgroundTasks.workingTaskIds(session)``. eve-python's default
    background-task port runs no tasks (roadmap 3.x), so a port without the method has none."""
    tasks = runtime.host_ports.background_tasks
    read = getattr(tasks, "working_task_ids", None)
    return [] if read is None else list(read(session))


def clear_task_results(runtime: Any, session: HarnessSession) -> HarnessSession:
    """``runtime.hostPorts.backgroundTasks.clearTaskResults(session)``; see
    ``working_task_ids``."""
    tasks = runtime.host_ports.background_tasks
    clear = getattr(tasks, "clear_task_results", None)
    return session if clear is None else cast(HarnessSession, clear(session))


def has_queued_turn_input(view: Mapping[str, Any]) -> bool:
    return has_waking_turn_input(view["turn"].get("queued"))


def wait_facts_of(view: SessionView, state: Mapping[str, Any] | None) -> WaitFacts:
    wait = runtime_wait(state)
    facts: dict[str, Any] = {
        "hasQueuedTurnInput": has_queued_turn_input(view),
        "hasOtherPersonWait": len(view["signIns"]) > 0,
        "ownOpenRequestIds": own_open_request_ids(view),
        "taskCallIds": [] if wait is None else wait["callIds"],
        "tables": view["projection"]["view"],
    }
    turn_id = active_turn_id_of(view["projection"])
    if turn_id is not None:
        facts["activeTurnId"] = turn_id
    return cast(WaitFacts, facts)


def _now(runtime: Any) -> int:
    now = runtime.config.now
    return now_ms() if now is None else now()


def wait_of(runtime: Any, store: Any, facts: Mapping[str, Any] | None = None) -> SessionWait:
    view = store.view()
    return session_wait(
        cast(WaitFacts, {**wait_facts_of(view, store.session().get("state")), **(facts or {})}),
        _now(runtime),
        inspect_continuations(runtime, store, active_turn_id_of(view["projection"])),
    )


def park_session(runtime: Any, store: Any, wake_at: int | float | None = None) -> StepResult:
    wait = wait_of(runtime, store)
    if wait["kind"] == "runnable" and (
        wait.get("continuation") is not None or has_queued_turn_input(store.view())
    ):
        return {"outcome": {"kind": "continue"}, "session": store.session()}
    due = [
        at
        for at in (wake_at, wait.get("wakeAt") if wait["kind"] == "waiting" else None)
        if at is not None
    ]
    earliest = None if len(due) == 0 else min(due)
    outcome: dict[str, Any] = {"kind": "waiting"}
    if wait["kind"] == "waiting" and "person" in wait["reasons"]:
        outcome["hold"] = {"kind": "request"}
    if earliest is not None:
        outcome["wakeAt"] = earliest
    return {"outcome": outcome, "session": store.session()}


async def open_turn(
    runtime: Any,
    store: Any,
    *,
    input: Sequence[ModelMessage],
    message: Any = None,
    deliveries: Sequence[Mapping[str, Any]] | None = None,
) -> StepResult | None:
    config = runtime.config
    ctx = runtime.ctx
    failure: list[BaseException] = []
    try:
        position = store.position()
        instrumentation = runtime.instrumentation
        trace = (
            None
            if instrumentation is None
            else await instrumentation.prepare_preamble(
                {
                    "sequence": position["sequence"],
                    "sessionStarted": position["sessionStarted"],
                    "traceContext": instrumentation.trace_context,
                    "turnId": active_turn_id(position),
                }
            )
        )
        history = store.session()["history"]
        predecessor = None if ctx is None else ctx.get(SessionPredecessorKey)
        await store.apply(
            receive(
                store.view(),
                deliveries=cast(Any, deliveries),
                predecessor=MISSING if predecessor is None else predecessor,
                runtime=MISSING if config.runtime_identity is None else config.runtime_identity,
                trace=MISSING if trace is None else trace,
            ),
            [*history, *input],
        )
    except Exception as error:
        failure.append(error)
    if len(failure) > 0:
        return await fail_boundary_event(runtime, store, failure[0])
    if runtime.instrumentation is not None:
        runtime.instrumentation.set_turn_id(store.position()["turnId"])
    return None


async def prepare_model_call(runtime: Any, store: Any, preview: Any) -> StepResult | None:
    """``preview`` is a ``Prompt`` (``execution/step/prompt.py``)."""
    from eve_python.execution.step.prompt import with_client_context

    throw_if_turn_aborted(runtime.config.abort_signal)
    conversation = validate_harness_model_messages(cast(Any, with_client_context(preview)))
    try:
        await evaluate_step_values(
            step_source_of(runtime, store),
            {"abortSignal": runtime.config.abort_signal, "conversation": conversation},
        )
    except DefinitionFailedError as error:
        return await fail_turn(runtime, store, error, "REACTION_FAILED")
    return None


async def fail_turn_for_effect(runtime: Any, store: Any) -> StepResult | None:
    reactions_key = resolve_key("eve.reactions")
    turn_id = active_turn_id_of(store.view()["projection"])
    if reactions_key is None or turn_id is None:
        return None
    state = runtime.ctx.get(reactions_key)
    intents = (state or {}).get("intents") or []
    failure = next(
        (
            intent
            for intent in intents
            if intent.get("type") == "fail" and intent.get("turnId") == turn_id
        ),
        None,
    )
    if failure is None or failure.get("reason") is None:
        return None
    runtime.ctx.set(
        reactions_key,
        {
            **(state or {}),
            "intents": [
                intent
                for intent in intents
                if not (intent.get("type") == "fail" and intent.get("turnId") == turn_id)
            ],
        },
    )
    return await fail_turn(runtime, store, Exception(failure["reason"]), "HOOK_FAILED")


async def fail_turn(
    runtime: Any,
    store: Any,
    error: BaseException | Any,
    code: str,
    message: str | None = None,
) -> StepResult:
    text = to_error_message(error) if message is None else message
    throw_if_turn_aborted(runtime.config.abort_signal)
    if runtime.instrumentation is not None:
        runtime.instrumentation.record_error(error)
    error_id = create_error_id()
    log.error(
        "turn failed",
        {
            "code": code,
            "error": error,
            "errorId": error_id,
            "sessionId": store.session()["sessionId"],
            "turnId": active_turn_id(store.position()),
        },
    )
    await store.apply(fail(store.view(), code=code, details={"errorId": error_id}, message=text))
    return {
        "outcome": {"kind": "settled", "turn": {"isError": True, "output": text}},
        "session": store.session(),
    }


async def fail_boundary_event(runtime: Any, store: Any, error: BaseException) -> StepResult:
    throw_if_turn_aborted(runtime.config.abort_signal)
    if is_dynamic_model_selection_error(error):
        return await fail_model_selection(runtime, store, error)
    raise error


async def fail_model_selection(runtime: Any, store: Any, error: BaseException) -> StepResult:
    throw_if_turn_aborted(runtime.config.abort_signal)
    if is_turn_cancellation(error):
        raise error
    if runtime.instrumentation is not None:
        runtime.instrumentation.record_error(error)
    if runtime.emit is None:
        raise error
    error_id = create_error_id()
    message = to_error_message(error)
    log.error(
        "model selection failed terminally",
        {
            "error": error,
            "errorId": error_id,
            "sessionId": store.session()["sessionId"],
            "turnId": active_turn_id(store.position()),
        },
    )
    await store.apply(
        fail(
            store.view(),
            code="MODEL_SELECTION_FAILED",
            details={"errorId": error_id},
            message=message,
            terminal=True,
        )
    )
    outcome: dict[str, Any] = (
        {"kind": "ended", "isError": True, "output": message}
        if runtime.has_delegated_caller
        else {"kind": "ended", "output": ""}
    )
    return {"outcome": outcome, "session": store.session()}


__all__ = [
    "HarnessStepInput",
    "SessionStore",
    "StepRuntime",
    "clear_task_results",
    "create_step_runtime_and_store",
    "fail_boundary_event",
    "fail_model_selection",
    "fail_turn",
    "fail_turn_for_effect",
    "has_queued_turn_input",
    "now_ms",
    "open_turn",
    "park_session",
    "prepare_model_call",
    "step_source_of",
    "wait_facts_of",
    "wait_of",
    "working_task_ids",
]
