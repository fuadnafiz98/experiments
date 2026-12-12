"""Running a model's tool calls: approval, the start record, the body, and the settled result.

Port of ``execution/tool-port/call-executor.ts`` (upstream-eve/packages/eve/src).

Intent before effect: ``run_cleared_tool_call`` publishes the call's start record
(``start_call``) and then awaits the step's start checkpoint (``before_tool_start``, which a host
binds with ``with_tool_start_checkpoint``) before the tool body runs. A checkpoint failure is a
``SessionStreamWriteError``: the body never runs when its start record was not committed.

Shapes: a tool call is a camelCase dict (``{"callId", "input", "toolName", "version"?}`` for an
executable call, ``{"toolCallId", "toolName", "input", ...}`` for a model tool call); outcomes and
batches are camelCase dicts like eve's object literals. Options are keyword arguments in
snake_case.

Telemetry: ``telemetry`` is eve's ``TelemetryOptions`` as a dict (``{"isEnabled",
"integrations", "recordInputs", "recordOutputs", "functionId"}``); an integration is any object
with optional ``on_tool_execution_start(event)``, ``execute_tool(options)`` and
``on_tool_execution_end(event)`` methods (sync or async). Events are camelCase dicts.
"""

from __future__ import annotations

import asyncio
import dataclasses
import inspect
import secrets
import string
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, NotRequired, TypedDict

from eve_python.context.container import context_scope_value, with_context_scope_value
from eve_python.context.logging import create_logger, log_error
from eve_python.context.model_call_scope import with_model_call
from eve_python.execution.tasks.tool_entry_point import is_workflow_tool
from eve_python.execution.tool_port.action_presentation import project_tool_label
from eve_python.execution.tool_port.coordination import resolve_tool_call_input_object
from eve_python.execution.tool_port.tool_call_input_errors import is_invalid_tool_call
from eve_python.execution.tool_port.tool_call_io import tool_call_model_output
from eve_python.harness.action_result_helpers import (
    create_runtime_tool_result_from_value,
    error_name,
)
from eve_python.harness.approval_outcome import (
    TOOL_EXECUTION_DENIED_MESSAGE,
    changed_since_offered,
    changed_tool_message,
    failed_call,
    unavailable_tool_message,
)
from eve_python.harness.authorization import (
    is_authorization_signal,
    model_facing_authorization_output,
)
from eve_python.harness.call_facts import call_progress
from eve_python.harness.clearance import Clearance, approved_clearance
from eve_python.harness.session_machine.calls import settle_call, start_call
from eve_python.harness.session_stream_write_error import (
    SessionStreamWriteError,
    throw_if_session_stream_dead,
)
from eve_python.harness.tools import decide_approval, invoke_tool, is_runnable_tool
from eve_python.harness.turn_cancellation import throw_if_turn_aborted
from eve_python.harness.usage_sink import with_usage_call
from eve_python.protocol.catalog_tools import SEARCH_TOOL_NAME
from eve_python.protocol.events.json import js_stringify
from eve_python.protocol.projection.display_name import display_title
from eve_python.shared.abort import AbortSignal
from eve_python.shared.async_iterable import is_async_iterable
from eve_python.shared.errors import to_error
from eve_python.shared.json import JsonObject
from eve_python.shared.missing import MISSING
from eve_python.shared.value_delta import snapshot_value
from eve_python.tools.definition import ToolExecuteOptions
from eve_python.tools.schema import to_model_schema
from eve_python.tools.task_handoff import (
    PromotedTaskCall,
    TaskPromotion,
    call_cancel,
    cancel_promoted_tasks,
    is_task_promotion,
    read_task_promotion_cancel,
)

if TYPE_CHECKING:
    from eve_python.execution.tool_port.eager_inline_calls import EagerInlineCalls
    from eve_python.harness.session_machine.state import ApprovalAsk

__all__ = [
    "APPROVED_CALL_INTERRUPTED_MESSAGE",
    "NO_INLINE_CALLS",
    "CallBatch",
    "CallOutcome",
    "CallResult",
    "InlineCallResults",
    "ToolSignIn",
    "WorkflowCall",
    "approval_ask",
    "approval_request",
    "execute_calls",
    "execute_inline_calls",
    "execute_tool_call",
    "publish_denial",
    "race_abort",
    "run_cleared_tool_call",
    "running_step_checkpoint",
    "settle_failed_call",
    "with_tool_start_checkpoint",
]

_log = create_logger("harness.tool-loop")

APPROVED_CALL_INTERRUPTED_MESSAGE = (
    "The turn was cancelled while this approved tool call was running. "
    "It may have partially run; it was not retried."
)

type CallApproval = Literal["recheck", "evaluate"]
type Publish = Callable[..., Awaitable[None]]
type BeforeResult = Callable[[dict[str, Any]], Awaitable[None]]


class _ToolStartCheckpointKey:
    """eve's ``Symbol.for("eve.tool-start-checkpoint")``."""


TOOL_START_CHECKPOINT = _ToolStartCheckpointKey()


def with_tool_start_checkpoint[T](checkpoint: Callable[[], Awaitable[None]], run: Callable[[], T]) -> T:
    return with_context_scope_value(TOOL_START_CHECKPOINT, checkpoint, run)


def running_step_checkpoint() -> Callable[[], Awaitable[None]] | None:
    found: Callable[[], Awaitable[None]] | None = context_scope_value(TOOL_START_CHECKPOINT)
    return found


class CallResult(TypedDict):
    part: dict[str, Any]


class ToolSignIn(TypedDict):
    callId: str
    input: Any
    toolName: str
    signal: Any
    version: NotRequired[str]


class WorkflowCall(TypedDict):
    callId: str
    clearance: Clearance
    input: JsonObject
    toolName: str


class CallOutcome(TypedDict):
    settled: list[CallResult]
    toolResults: list[dict[str, Any]]
    callerOnly: NotRequired[Literal[True]]
    remember: NotRequired[Any]
    clearance: NotRequired[Clearance]
    continuation: NotRequired[Any]
    denied: NotRequired[Literal[True]]
    promoted: NotRequired[PromotedTaskCall]
    awaitsApproval: NotRequired[Literal[True]]
    signIn: NotRequired[ToolSignIn]
    workflow: NotRequired[WorkflowCall]


class CallBatch(TypedDict):
    settled: list[CallResult]
    toolResults: list[dict[str, Any]]
    asks: list[ApprovalAsk]
    denied: list[CallResult]
    continuations: list[Any]
    workflow: list[WorkflowCall]
    promoted: list[PromotedTaskCall]
    signIns: list[ToolSignIn]
    clearances: dict[str, Clearance]


class InlineCallResults(TypedDict):
    continuations: list[Any]
    workflow: list[WorkflowCall]
    parts: list[dict[str, Any]]
    toolResults: list[dict[str, Any]]
    approvals: list[ApprovalAsk]
    promotedTasks: list[PromotedTaskCall]
    signIns: list[ToolSignIn]
    policyApprovals: NotRequired[dict[str, Clearance]]


NO_INLINE_CALLS: InlineCallResults = {
    "approvals": [],
    "continuations": [],
    "parts": [],
    "promotedTasks": [],
    "signIns": [],
    "toolResults": [],
    "workflow": [],
}


@dataclass(frozen=True)
class CallInput:
    """The options one tool call runs with (eve's ``RunnableToolCallInput`` and the
    ``executeToolCall`` input)."""

    abort_signal: AbortSignal | None
    ctx: Any
    definition: Any
    messages: Sequence[dict[str, Any]]
    publish: Publish
    allow_task_promotion: bool | None = None
    approval_memory: Any = None
    before_tool_start: Callable[[], Awaitable[None]] | None = None
    continuations: Sequence[Any] | None = None
    event: Mapping[str, Any] | None = None
    excluded_tools: Sequence[str] | None = None
    searchable: bool | None = None
    telemetry: Mapping[str, Any] | None = None
    model_call_id: str | None = None
    before_execute: Callable[[], None] | None = None
    view: Callable[[], Mapping[str, Any]] | None = None
    responder: Mapping[str, Any] | None = None
    before_result: BeforeResult | None = None
    on_started: Callable[[], None] | None = None


def _start_continuation(drivers: Sequence[Any] | None, start: Mapping[str, Any]) -> Any:
    """``startContinuation`` from ``execution/core/continuation-driver.ts`` (ported with
    ``execution/core``): the first driver whose ``start`` returns a continuation."""
    if drivers is None:
        return None
    for driver in drivers:
        begin = getattr(driver, "start", None)
        started = None if begin is None else begin(start)
        if started is not None:
            return started
    return None


def _call_target(drivers: Sequence[Any] | None, start: Mapping[str, Any]) -> dict[str, Any] | None:
    definition = start.get("definition")
    event = start.get("event")
    if definition is None:
        return None
    continuation = None if event is None else _start_continuation(drivers, start)
    if continuation is not None:
        return {"continuation": continuation, "kind": "continuation"}
    if is_runnable_tool(definition):
        return {"kind": "inline"}
    if is_workflow_tool(definition):
        return {"kind": "workflow"}
    return None


async def execute_tool_call(
    call: Mapping[str, Any],
    approval: CallApproval,
    *,
    abort_signal: AbortSignal | None,
    ctx: Any,
    definition: Any,
    messages: Sequence[dict[str, Any]],
    publish: Publish,
    allow_task_promotion: bool | None = None,
    approval_memory: Any = None,
    before_tool_start: Callable[[], Awaitable[None]] | None = None,
    continuations: Sequence[Any] | None = None,
    event: Mapping[str, Any] | None = None,
    excluded_tools: Sequence[str] | None = None,
    searchable: bool | None = None,
    telemetry: Mapping[str, Any] | None = None,
    model_call_id: str | None = None,
    before_execute: Callable[[], None] | None = None,
    view: Callable[[], Mapping[str, Any]] | None = None,
    responder: Mapping[str, Any] | None = None,
    before_result: BeforeResult | None = None,
) -> CallOutcome:
    return await _execute_tool_call(
        call,
        CallInput(
            abort_signal=abort_signal,
            ctx=ctx,
            definition=definition,
            messages=messages,
            publish=publish,
            allow_task_promotion=allow_task_promotion,
            approval_memory=approval_memory,
            before_tool_start=before_tool_start,
            continuations=continuations,
            event=event,
            excluded_tools=excluded_tools,
            searchable=searchable,
            telemetry=telemetry,
            model_call_id=model_call_id,
            before_execute=before_execute,
            view=view,
            responder=responder,
            before_result=before_result,
        ),
        approval,
    )


async def _execute_tool_call(
    call: Mapping[str, Any], input: CallInput, approval: CallApproval
) -> CallOutcome:
    call_id: str = call["callId"]
    tool_name: str = call["toolName"]
    raw_input = call.get("input", MISSING)
    args = snapshot_value(raw_input) if approval == "recheck" else raw_input
    definition = input.definition
    settled: list[CallResult] = []
    tool_results: list[dict[str, Any]] = []

    async def denied_outcome(
        message: str, *, denied: bool = False, failure: str | None = None
    ) -> CallOutcome:
        failed = failed_call(call_id=call_id, message=message, tool_name=tool_name)
        if input.before_result is not None:
            await input.before_result({"failure": failure, "invoked": False})
        await input.publish(settle_call(failed["result"]))
        outcome: CallOutcome = {"settled": [{"part": failed["part"]}], "toolResults": tool_results}
        if denied:
            outcome["denied"] = True
        return outcome

    if approval == "recheck" and changed_since_offered(call, definition):
        return await denied_outcome(changed_tool_message(tool_name), denied=True)
    start: dict[str, Any] = {
        "callId": call_id,
        "definition": definition,
        "event": input.event,
        "input": args,
        "toolName": tool_name,
    }
    if input.excluded_tools is not None:
        start["excludedTools"] = input.excluded_tools
    target = _call_target(input.continuations, start)
    if definition is None or (approval == "recheck" and target is None):
        return await denied_outcome(
            unavailable_tool_message(tool_name, input.searchable is True), denied=True
        )
    try:
        throw_if_turn_aborted(input.abort_signal)
        validation = None
        if approval == "recheck" and is_runnable_tool(definition):
            schema = to_model_schema(definition.input_schema, "input")
            if schema is not None and getattr(schema, "validate", None) is not None:
                validation = await schema.validate(args)
        if validation is not None and validation["success"] is False:
            message = (
                f'The approved input is no longer valid for tool "{tool_name}". '
                "Request a new tool call and approval."
            )
            return await denied_outcome(message, failure=message)
        decision = await decide_approval(
            definition,
            abort_signal=input.abort_signal,
            approval_memory=input.approval_memory,
            call_id=call_id,
            input=args,
            recheck=approval == "recheck",
        )
        approved = (
            approved_clearance(input.view()["projection"]["view"], call_id)
            if approval == "recheck" and input.view is not None
            else None
        )
        if decision.get("awaitsPerson") is True and approved is None:
            if approval == "recheck" and input.before_result is not None:
                await input.before_result({"failure": None, "invoked": False})
            return _awaiting_approval_outcome(decision, settled, tool_results)
        if decision["denied"]:
            if input.before_result is not None:
                await input.before_result(
                    {
                        "failure": decision.get("reason") or TOOL_EXECUTION_DENIED_MESSAGE,
                        "invoked": False,
                    }
                )
            denial = await publish_denial(
                {"callId": call_id, "input": args, "toolName": tool_name},
                publish=input.publish,
                reason=decision.get("reason"),
            )
            return {
                "denied": True,
                "settled": [*settled, *denial["settled"]],
                "toolResults": tool_results,
            }
        resolved = approved if approved is not None else decision.get("clearance")
        if resolved is None:
            raise Exception(f'Call "{call_id}" has no clearance to run.')
        if (target is None or target["kind"] != "inline") or not is_runnable_tool(definition):
            outcome: CallOutcome = {
                "clearance": resolved,
                "settled": settled,
                "toolResults": tool_results,
            }
            if target is not None and target["kind"] == "continuation":
                outcome["continuation"] = target["continuation"]
            if target is not None and target["kind"] == "workflow":
                outcome["workflow"] = {
                    "callId": call_id,
                    "clearance": resolved,
                    "input": resolve_tool_call_input_object(
                        args, call_id=call_id, tool_name=tool_name
                    ),
                    "toolName": tool_name,
                }
            return outcome
        clearance: Clearance = resolved
    except Exception as error:
        throw_if_session_stream_dead(error)
        if input.abort_signal is not None and input.abort_signal.aborted:
            throw_if_turn_aborted(input.abort_signal)
            return {"settled": [_interrupted_result(call_id, tool_name)], "toolResults": tool_results}
        return await _fail_tool_call(
            {"callId": call_id, "toolName": tool_name}, error, input, False, tool_results
        )
    return await _run_cleared_tool_call(
        {**call, "input": args},
        dataclasses.replace(input, definition=definition),
        approval,
        clearance,
    )


async def run_cleared_tool_call(
    call: Mapping[str, Any],
    approval: CallApproval,
    clearance: Clearance,
    *,
    abort_signal: AbortSignal | None,
    ctx: Any,
    definition: Any,
    messages: Sequence[dict[str, Any]],
    publish: Publish,
    allow_task_promotion: bool | None = None,
    approval_memory: Any = None,
    before_tool_start: Callable[[], Awaitable[None]] | None = None,
    telemetry: Mapping[str, Any] | None = None,
    model_call_id: str | None = None,
    before_execute: Callable[[], None] | None = None,
    view: Callable[[], Mapping[str, Any]] | None = None,
    responder: Mapping[str, Any] | None = None,
    before_result: BeforeResult | None = None,
    on_started: Callable[[], None] | None = None,
) -> CallOutcome:
    return await _run_cleared_tool_call(
        call,
        CallInput(
            abort_signal=abort_signal,
            ctx=ctx,
            definition=definition,
            messages=messages,
            publish=publish,
            allow_task_promotion=allow_task_promotion,
            approval_memory=approval_memory,
            before_tool_start=before_tool_start,
            telemetry=telemetry,
            model_call_id=model_call_id,
            before_execute=before_execute,
            view=view,
            responder=responder,
            before_result=before_result,
            on_started=on_started,
        ),
        approval,
        clearance,
    )


async def _run_cleared_tool_call(
    call: Mapping[str, Any], input: CallInput, approval: CallApproval, clearance: Clearance
) -> CallOutcome:
    call_id: str = call["callId"]
    tool_name: str = call["toolName"]
    args = call.get("input", MISSING)
    definition = input.definition
    settled: list[CallResult] = []
    tool_results: list[dict[str, Any]] = []
    started = False
    invoked = False
    completed: CallResult | None = None
    abandon = input.abort_signal if approval == "evaluate" else None
    try:
        output: Any = MISSING
        failed = False
        failure = ""
        thrown: BaseException | None = None
        telemetry = _tool_telemetry(
            input.telemetry,
            {
                "callId": input.model_call_id
                if input.model_call_id is not None
                else f"approved:{call_id}",
                "messages": list(input.messages),
                "toolCall": {
                    "input": args,
                    "toolCallId": call_id,
                    "toolName": tool_name,
                    "type": "tool-call",
                },
            },
        )
        if input.before_execute is not None:
            input.before_execute()
        if input.on_started is not None:
            input.on_started()
        started = True
        await input.publish(start_call(clearance))
        try:
            if input.before_tool_start is not None:
                await input.before_tool_start()
        except Exception as error:
            raise SessionStreamWriteError(error) from error
        throw_if_turn_aborted(input.abort_signal)
        await telemetry.started()
        execution_ms = 0.0
        execute_options = ToolExecuteOptions(
            tool_call_id=call_id,
            abort_signal=input.abort_signal,
            messages=list(input.messages),
            ctx=input.ctx,
            allow_task_promotion=input.allow_task_promotion is True,
            approval=None if input.responder is None else {"responder": input.responder},
        )
        try:

            async def execute() -> None:
                nonlocal execution_ms
                started_at = time.perf_counter()
                try:

                    async def run() -> None:
                        nonlocal invoked, output
                        invoked = True
                        executed = invoke_tool(definition, args, execute_options, clearance)
                        if is_async_iterable(executed):
                            assert isinstance(executed, AsyncIterator)
                            async for partial in _until_aborted(executed, abandon):
                                output = partial
                                visible = _without_sign_in_secrets(partial)
                                await input.publish(
                                    call_progress(
                                        call_id,
                                        visible,
                                        project_tool_label(definition, "delta", args, visible),
                                    )
                                )
                        else:
                            assert inspect.isawaitable(executed)
                            output = await race_abort(executed, abandon)

                    await with_usage_call(call_id, lambda: with_model_call(run), input.publish)
                finally:
                    execution_ms = (time.perf_counter() - started_at) * 1000

            await telemetry.execute(execute)
        except Exception as error:
            await telemetry.ended(
                {
                    "error": error,
                    "input": args,
                    "toolCallId": call_id,
                    "toolName": tool_name,
                    "type": "tool-error",
                },
                execution_ms,
            )
            throw_if_session_stream_dead(error)
            throw_if_turn_aborted(input.abort_signal)
            log_error(_log, "tool execution failed", error, {"toolName": tool_name, "toolCallId": call_id})
            failed = True
            thrown = to_error(error)
            output = str(thrown)
            failure = _model_facing_error(error)
        if not failed:
            await telemetry.ended(
                {
                    "input": args,
                    "output": _without_sign_in_secrets(output),
                    "toolCallId": call_id,
                    "toolName": tool_name,
                    "type": "tool-result",
                },
                execution_ms,
            )
        if not failed and is_authorization_signal(output):
            sign_in: ToolSignIn = {
                "callId": call_id,
                "input": args,
                "signal": output,
                "toolName": tool_name,
            }
            if definition.version is not None:
                sign_in["version"] = definition.version
            return {"settled": settled, "signIn": sign_in, "toolResults": tool_results}
        if not failed and is_task_promotion(output):
            assert isinstance(output, TaskPromotion)
            on_cancel = read_task_promotion_cancel(output)
            if input.allow_task_promotion is not True:
                await _ignore_errors(call_cancel(on_cancel))
                raise Exception(
                    f'Tool "{tool_name}" attempted to promote call "{call_id}" to a task outside '
                    "a promotable turn step."
                )
            try:
                if input.before_result is not None:
                    await input.before_result({"failure": None, "invoked": invoked})
            except BaseException:
                await _ignore_errors(call_cancel(on_cancel))
                raise
            promoted: PromotedTaskCall = {
                "callId": call_id,
                "clearance": clearance,
                "handoff": output.handoff,
                "input": args,
                "toolName": tool_name,
                "workflowId": output.workflow_id,
            }
            if on_cancel is not None:
                promoted["onCancel"] = on_cancel
            if output.preview is not None:
                promoted["preview"] = output.preview
            return {"promoted": promoted, "settled": settled, "toolResults": tool_results}
        tool_results.append(
            {
                "input": args,
                "output": output,
                "toolCallId": call_id,
                "toolName": tool_name,
                "type": "tool-result",
            }
        )
        model_output = (
            {"type": "error-text", "value": failure}
            if failed
            else await tool_call_model_output(input.ctx, definition, output, call_id)
        )
        skill_load = (
            execute_options.skill_load_provenance if model_output["type"] == "text" else None
        )
        part: dict[str, Any] = {"output": model_output}
        if skill_load is not None:
            part["skillLoad"] = skill_load
        part.update({"toolCallId": call_id, "toolName": tool_name, "type": "tool-result"})
        completed = {"part": part}
        settled.append(completed)
        if input.before_result is not None:
            await input.before_result(
                {"failure": thrown if failed else None, "invoked": invoked}
            )
        await input.publish(
            settle_call(
                create_runtime_tool_result_from_value(
                    call_id=call_id,
                    is_error=failed,
                    output=thrown if thrown is not None else output,
                    tool_name=tool_name,
                ),
                label=None
                if failed
                else project_tool_label(definition, "complete", args, output),
            )
        )
        return {"settled": settled, "toolResults": tool_results}
    except Exception as error:
        throw_if_session_stream_dead(error)
        if input.abort_signal is not None and input.abort_signal.aborted:
            if not started:
                throw_if_turn_aborted(input.abort_signal)
            if completed is not None:
                return {"settled": [completed], "toolResults": tool_results}
            return {"settled": [_interrupted_result(call_id, tool_name)], "toolResults": tool_results}
        return await _fail_tool_call(
            {"callId": call_id, "toolName": tool_name}, error, input, invoked, tool_results
        )


async def _ignore_errors(awaitable: Awaitable[Any]) -> None:
    try:
        await awaitable
    except Exception:
        pass


def _consume(task: asyncio.Future[Any]) -> None:
    if not task.cancelled():
        task.exception()


async def race_abort[T](awaitable: Awaitable[T], signal: AbortSignal | None) -> T:
    """Awaits ``awaitable`` unless ``signal`` aborts first, then raises the abort reason.

    Like eve, the awaited work is not cancelled on abort (a promise cannot be): it keeps running
    and a task promotion it resolves to late is cancelled. Cancelling the caller cancels it.
    """
    if signal is None:
        return await awaitable
    task: asyncio.Future[T] = asyncio.ensure_future(awaitable)
    task.add_done_callback(_consume)

    def cancel_late_promotion() -> None:
        def on_done(done: asyncio.Future[T]) -> None:
            if done.cancelled() or done.exception() is not None:
                return
            value = done.result()
            if is_task_promotion(value):
                assert isinstance(value, TaskPromotion)
                follow_up = asyncio.ensure_future(
                    _ignore_errors(call_cancel(read_task_promotion_cancel(value)))
                )
                _pending.add(follow_up)
                follow_up.add_done_callback(_pending.discard)

        task.add_done_callback(on_done)

    if signal.aborted:
        cancel_late_promotion()
        signal.throw_if_aborted()
    waiter = asyncio.ensure_future(signal.wait())
    try:
        await asyncio.wait({task, waiter}, return_when=asyncio.FIRST_COMPLETED)
    except asyncio.CancelledError:
        task.cancel()
        raise
    finally:
        waiter.cancel()
    if task.done():
        try:
            return task.result()
        except Exception:
            if signal.aborted:
                cancel_late_promotion()
            raise
    cancel_late_promotion()
    signal.throw_if_aborted()
    raise AssertionError("unreachable")


_pending: set[asyncio.Future[Any]] = set()


async def _until_aborted[T](
    iterable: AsyncIterator[T], signal: AbortSignal | None
) -> AsyncIterator[T]:
    iterator = iterable.__aiter__()
    done = False
    try:
        while True:
            try:
                value = await race_abort(iterator.__anext__(), signal)
            except StopAsyncIteration:
                done = True
                return
            yield value
    finally:
        close = getattr(iterator, "aclose", None)
        if not done and close is not None:
            await race_abort(_close_quietly(close), signal)


async def _close_quietly(close: Callable[[], Awaitable[Any]]) -> None:
    try:
        await close()
    except RuntimeError:
        # The generator is still running its abandoned step (eve's ``return()`` queues behind
        # it); it is left to finish on its own.
        pass


def _model_facing_error(error: Any) -> str:
    if error is None or error is MISSING:
        return "unknown error"
    if isinstance(error, str):
        return error
    if isinstance(error, BaseException):
        message = str(error)
        name = error_name(error)
        return name if message == "" else f"{name}: {message}"
    return js_stringify(error)


def _without_sign_in_secrets(output: Any) -> Any:
    if is_authorization_signal(output):
        return model_facing_authorization_output(output)
    if is_task_promotion(output):
        assert isinstance(output, TaskPromotion)
        visible: dict[str, Any] = {"handoff": output.handoff}
        if output.preview is not None:
            visible["preview"] = output.preview
        visible["workflowId"] = output.workflow_id
        return visible
    return output


def _interrupted_result(call_id: str, tool_name: str) -> CallResult:
    return {
        "part": {
            "output": {"type": "error-text", "value": APPROVED_CALL_INTERRUPTED_MESSAGE},
            "toolCallId": call_id,
            "toolName": tool_name,
            "type": "tool-result",
        }
    }


class _ToolTelemetry:
    def __init__(self, telemetry: Mapping[str, Any] | None, execution: Mapping[str, Any]) -> None:
        if telemetry is None or telemetry.get("isEnabled") is False:
            integrations: list[Any] = []
        else:
            configured = telemetry.get("integrations") or []
            integrations = (
                list(configured) if isinstance(configured, (list, tuple)) else [configured]
            )
        self._integrations = integrations
        self._hide_inputs = telemetry is not None and telemetry.get("recordInputs") is False
        self._hide_outputs = telemetry is not None and telemetry.get("recordOutputs") is False
        tool_call = dict(execution["toolCall"])
        if self._hide_inputs:
            tool_call["input"] = None
        self._tool_call_id = execution["toolCall"]["toolCallId"]
        self._event = {
            **execution,
            "messages": [] if self._hide_inputs else execution["messages"],
            "toolCall": tool_call,
            "functionId": None if telemetry is None else telemetry.get("functionId"),
            "recordInputs": None if telemetry is None else telemetry.get("recordInputs"),
            "recordOutputs": None if telemetry is None else telemetry.get("recordOutputs"),
            "toolContext": None,
        }

    def _recorded(self, tool_output: Mapping[str, Any]) -> dict[str, Any]:
        kept = dict(tool_output)
        if not self._hide_inputs and not self._hide_outputs:
            return kept
        if self._hide_inputs:
            kept["input"] = None
        if self._hide_outputs:
            kept["output"] = None
            kept["error"] = None
        elif kept.get("error") is not None:
            kept["error"] = Exception("AI SDK operation failed")
        return kept

    async def _notify(self, method: str, event: dict[str, Any]) -> None:
        async def one(integration: Any) -> None:
            callback = getattr(integration, method, None)
            if callback is None:
                return
            result = callback(event)
            if inspect.isawaitable(result):
                await result

        await asyncio.gather(
            *(one(integration) for integration in self._integrations), return_exceptions=True
        )

    async def started(self) -> None:
        await self._notify("on_tool_execution_start", self._event)

    async def execute(self, execute: Callable[[], Awaitable[None]]) -> None:
        wrapped = execute
        for integration in self._integrations:
            execute_tool = getattr(integration, "execute_tool", None)
            if execute_tool is None:
                continue
            inner = wrapped

            def wrap(
                execute_tool: Callable[[dict[str, Any]], Any] = execute_tool,
                inner: Callable[[], Awaitable[None]] = inner,
            ) -> Callable[[], Awaitable[None]]:
                async def call() -> None:
                    result = execute_tool(
                        {**self._event, "execute": inner, "toolCallId": self._tool_call_id}
                    )
                    if inspect.isawaitable(result):
                        await result

                return call

            wrapped = wrap()
        await wrapped()

    async def ended(self, tool_output: Mapping[str, Any], tool_execution_ms: float) -> None:
        await self._notify(
            "on_tool_execution_end",
            {
                **self._event,
                "toolExecutionMs": tool_execution_ms,
                "toolOutput": self._recorded(tool_output),
            },
        )


def _tool_telemetry(
    telemetry: Mapping[str, Any] | None, execution: Mapping[str, Any]
) -> _ToolTelemetry:
    return _ToolTelemetry(telemetry, execution)


def _awaiting_approval_outcome(
    decision: Mapping[str, Any],
    settled: list[CallResult] | None = None,
    tool_results: list[dict[str, Any]] | None = None,
) -> CallOutcome:
    outcome: CallOutcome = {
        "awaitsApproval": True,
        "settled": [] if settled is None else settled,
        "toolResults": [] if tool_results is None else tool_results,
    }
    if decision.get("callerOnly") is True:
        outcome["callerOnly"] = True
    if decision.get("remember") is not None:
        outcome["remember"] = decision["remember"]
    return outcome


async def settle_failed_call(
    action: Mapping[str, Any],
    error: Any,
    publish: Publish,
    tool_results: list[dict[str, Any]] | None = None,
) -> CallOutcome:
    failed = failed_call(
        call_id=action["callId"], message=to_error(error), tool_name=action["toolName"]
    )
    await publish(settle_call(failed["result"]))
    return {
        "settled": [{"part": failed["part"]}],
        "toolResults": [] if tool_results is None else tool_results,
    }


async def _fail_tool_call(
    action: Mapping[str, Any],
    error: Any,
    input: CallInput,
    invoked: bool,
    tool_results: list[dict[str, Any]],
) -> CallOutcome:
    failure = to_error(error)
    log_error(
        _log,
        "tool call failed",
        error,
        {"toolCallId": action["callId"], "toolName": action["toolName"]},
    )
    if input.before_result is not None:
        await input.before_result({"failure": failure, "invoked": invoked})
    return await settle_failed_call(action, failure, input.publish, tool_results)


async def execute_calls(
    calls: Sequence[Mapping[str, Any]],
    *,
    mode: CallApproval,
    abort_signal: AbortSignal | None,
    ctx: Any,
    messages: Sequence[dict[str, Any]],
    publish: Publish,
    tools: Any,
    allow_task_promotion: bool | None = None,
    approval_memory: Any = None,
    before_execute: Callable[[], None] | None = None,
    before_tool_start: Callable[[], Awaitable[None]] | None = None,
    continuations: Sequence[Any] | None = None,
    eager: EagerInlineCalls | None = None,
    event: Mapping[str, Any] | None = None,
    excluded_tools: Sequence[str] | None = None,
    model_call_id: str | None = None,
    telemetry: Mapping[str, Any] | None = None,
    view: Callable[[], Mapping[str, Any]] | None = None,
) -> CallBatch:
    """Runs a batch of calls concurrently (Python's context variables follow each task, so
    eve's sequential fallback for hosts without native async context never applies)."""
    searchable = tools.get(SEARCH_TOOL_NAME) is not None
    promotable = allow_task_promotion if allow_task_promotion is not None else mode == "evaluate"
    base = CallInput(
        abort_signal=abort_signal,
        ctx=ctx,
        definition=None,
        messages=messages,
        publish=publish,
        allow_task_promotion=promotable,
        approval_memory=approval_memory,
        before_tool_start=before_tool_start,
        continuations=continuations,
        event=event,
        excluded_tools=excluded_tools,
        searchable=searchable,
        telemetry=telemetry,
        model_call_id=model_call_id,
        before_execute=before_execute,
        view=view,
    )

    async def run_call(call: Mapping[str, Any]) -> dict[str, Any]:
        call_id: str = call["callId"]
        tool_name: str = call["toolName"]
        definition = tools.get(tool_name)
        eager_entry = eager.take(call_id) if mode == "evaluate" and eager is not None else None
        try:
            outcome: CallOutcome
            if eager_entry is not None and is_runnable_tool(definition):
                resolution = await eager_entry.promise
                if resolution["kind"] == "executed":
                    outcome = resolution["outcome"]
                elif resolution["kind"] == "decided":
                    if resolution["decision"].get("awaitsPerson") is True:
                        outcome = _awaiting_approval_outcome(resolution["decision"])
                    else:
                        denial = await publish_denial(
                            call, publish=publish, reason=resolution["decision"].get("reason")
                        )
                        outcome = {"denied": True, "settled": denial["settled"], "toolResults": []}
                elif resolution["kind"] == "error":
                    raise resolution["error"]
                else:
                    throw_if_turn_aborted(abort_signal)
                    outcome = {
                        "settled": [_interrupted_result(call_id, tool_name)],
                        "toolResults": [],
                    }
            else:
                options = dataclasses.replace(base, definition=definition)
                if call.get("responder") is not None:
                    options = dataclasses.replace(options, responder=call["responder"])
                if call.get("beforeResult") is not None:
                    options = dataclasses.replace(options, before_result=call["beforeResult"])
                outcome = await _execute_tool_call(call, options, mode)
            return {
                "ask": approval_ask(
                    {"input": call.get("input"), "toolCallId": call_id, "toolName": tool_name},
                    definition,
                    outcome,
                )
                if outcome.get("awaitsApproval") is True
                else None,
                "callId": call_id,
                "outcome": outcome,
            }
        except Exception as error:
            throw_if_session_stream_dead(error)
            throw_if_turn_aborted(abort_signal)
            if mode == "recheck":
                raise
            return {
                "callId": call_id,
                "outcome": await settle_failed_call(
                    {"callId": call_id, "toolName": tool_name}, error, publish
                ),
            }

    finished = await asyncio.gather(*(run_call(call) for call in calls), return_exceptions=True)
    completed = [entry for entry in finished if not isinstance(entry, BaseException)]
    promoted = [
        entry["outcome"]["promoted"] for entry in completed if "promoted" in entry["outcome"]
    ]
    rejected = next((entry for entry in finished if isinstance(entry, BaseException)), None)
    aborted = abort_signal is not None and abort_signal.aborted
    if rejected is not None and (mode == "evaluate" or not aborted):
        await cancel_promoted_tasks(promoted)
        raise rejected
    if aborted:
        await cancel_promoted_tasks(promoted)
        if mode == "evaluate":
            throw_if_turn_aborted(abort_signal)
    return {
        "asks": [entry["ask"] for entry in completed if entry.get("ask") is not None],
        "clearances": {
            entry["callId"]: entry["outcome"]["clearance"]
            for entry in completed
            if entry["outcome"].get("clearance") is not None
        },
        "continuations": [
            entry["outcome"]["continuation"]
            for entry in completed
            if entry["outcome"].get("continuation") is not None
        ],
        "denied": [
            result
            for entry in completed
            if entry["outcome"].get("denied") is True
            for result in entry["outcome"]["settled"]
        ],
        "promoted": [] if aborted else promoted,
        "settled": [
            result
            for entry in completed
            if entry["outcome"].get("denied") is not True
            for result in entry["outcome"]["settled"]
        ],
        "signIns": [
            entry["outcome"]["signIn"] for entry in completed if "signIn" in entry["outcome"]
        ],
        "toolResults": [result for entry in completed for result in entry["outcome"]["toolResults"]],
        "workflow": [
            entry["outcome"]["workflow"] for entry in completed if "workflow" in entry["outcome"]
        ],
    }


async def execute_inline_calls(
    *,
    tool_calls: Sequence[Mapping[str, Any]],
    excluded_call_ids: set[str] | frozenset[str],
    ctx: Any,
    tools: Any,
    approval_memory: Any,
    messages: Sequence[dict[str, Any]],
    publish: Publish,
    abort_signal: AbortSignal | None,
    before_execute: Callable[[], None],
    before_tool_start: Callable[[], Awaitable[None]] | None = None,
    continuations: Sequence[Any] | None = None,
    event: Mapping[str, Any] | None = None,
    excluded_tools: Sequence[str] | None = None,
    telemetry: Mapping[str, Any] | None = None,
    model_call_id: str | None = None,
    eager: EagerInlineCalls | None = None,
) -> InlineCallResults:
    calls = [
        {"callId": call["toolCallId"], "input": call.get("input"), "toolName": call["toolName"]}
        for call in tool_calls
        if call.get("providerExecuted") is not True
        and not is_invalid_tool_call(call)
        and call["toolCallId"] not in excluded_call_ids
        and tools.get(call["toolName"]) is not None
    ]
    batch = await execute_calls(
        calls,
        mode="evaluate",
        abort_signal=abort_signal,
        ctx=ctx,
        messages=messages,
        publish=publish,
        tools=tools,
        approval_memory=approval_memory,
        before_execute=before_execute,
        before_tool_start=before_tool_start,
        continuations=continuations,
        eager=eager,
        event=event,
        excluded_tools=excluded_tools,
        model_call_id=model_call_id,
        telemetry=telemetry,
    )
    return {
        "approvals": batch["asks"],
        "continuations": batch["continuations"],
        "parts": [result["part"] for result in [*batch["settled"], *batch["denied"]]],
        "policyApprovals": batch["clearances"],
        "promotedTasks": batch["promoted"],
        "signIns": batch["signIns"],
        "toolResults": batch["toolResults"],
        "workflow": batch["workflow"],
    }


async def publish_denial(
    call: Mapping[str, Any], *, publish: Publish, reason: str | None
) -> CallOutcome:
    output: dict[str, Any] = {"type": "execution-denied"}
    if reason is not None:
        output = {"reason": reason, "type": "execution-denied"}
    part = {
        "output": output,
        "toolCallId": call["callId"],
        "toolName": call["toolName"],
        "type": "tool-result",
    }
    await publish(
        settle_call(
            {
                "callId": call["callId"],
                "isError": True,
                "kind": "tool-result",
                "output": {
                    "code": "TOOL_EXECUTION_DENIED",
                    "message": reason if reason is not None else TOOL_EXECUTION_DENIED_MESSAGE,
                    "tool": {"result": "not_run"},
                },
                "toolName": call["toolName"],
            },
            rejected=True,
        )
    )
    return {"settled": [{"part": part}], "toolResults": []}


_ID_ALPHABET = string.digits + string.ascii_uppercase + string.ascii_lowercase


def generate_id(size: int = 16) -> str:
    """The AI SDK's ``generateId``: 16 random alphanumeric characters."""
    return "".join(secrets.choice(_ID_ALPHABET) for _ in range(size))


def approval_request(call: Mapping[str, Any], definition: Any) -> ApprovalAsk:
    call_id: str = call["toolCallId"]
    tool_name: str = call["toolName"]
    input = resolve_tool_call_input_object(call.get("input"), call_id=call_id, tool_name=tool_name)
    label = project_tool_label(definition, "start", input) or display_title(tool_name)
    prompt = _authored_approval_prompt(call, definition)
    ask_call: dict[str, Any] = {"callId": call_id, "input": input, "toolName": tool_name}
    version = None if definition is None else getattr(definition, "version", None)
    if version is not None:
        ask_call["version"] = version
    return {
        "call": ask_call,  # type: ignore[typeddict-item]
        "interactionId": generate_id(),
        "request": {
            "allowFreeform": False,
            "display": "confirmation",
            "kind": "approval",
            "options": [
                {"id": "approve", "label": "Approve", "style": "primary"},
                {"id": "deny", "label": "Deny", "style": "danger"},
            ],
            "prompt": prompt if prompt is not None else f"Approve {label}?",
        },
    }


def approval_ask(
    call: Mapping[str, Any], definition: Any, decision: Mapping[str, Any]
) -> ApprovalAsk:
    ask = approval_request(call, definition)
    if decision.get("callerOnly") is True:
        ask["callerOnly"] = True
    if decision.get("remember") is not None:
        ask["remember"] = decision["remember"]
    return ask


def _authored_approval_prompt(call: Mapping[str, Any], definition: Any) -> str | None:
    approval = None if definition is None else getattr(definition, "approval", None)
    if approval is None or callable(approval):
        return None
    prompt_fn = getattr(approval, "prompt", None)
    if prompt_fn is None:
        return None
    raw = call.get("input")
    input = raw if isinstance(raw, dict) else {}
    prompt = prompt_fn(
        {"callId": call["toolCallId"], "input": snapshot_value(input), "toolName": call["toolName"]}
    )
    if prompt is not None and not isinstance(prompt, str):
        raise Exception(f'Tool "{call["toolName"]}" approval prompt must return a string.')
    return prompt
