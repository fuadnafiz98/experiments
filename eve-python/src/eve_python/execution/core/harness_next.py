"""The harness ``next`` stage: what a step does after the model, input, a call or tasks.

Port of ``execution/core/harness-next.ts`` (upstream-eve/packages/eve/src).

A ``next`` layer is ``async next(ctx, below) -> action`` where ``ctx`` is eve's
``HarnessNextContext`` dict (the harness context plus ``calls``, ``continuations``,
``lastStep``, ``reason`` and ``workingTasks``) and an action is one of ``{"model": True}``,
``{"model": {"message"?}}``, ``{"call": [{"tool", "input"?, "tag"?}]}``,
``{"settle": str | {"text"?}}``, ``{"fail": str | {"message"}}`` or ``{"wait": "tasks"}``.
eve-python's ``next`` layers are eve's own default retry layers (authored ``next`` hooks are
roadmap 3.x).
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import Any, Literal, NotRequired, TypedDict, cast

from eve_python.definitions.harness.context import harness_context
from eve_python.definitions.harness.stack import (
    once,
    run_onion,
    session_harness,
    step_catalog,
    step_draft,
)
from eve_python.execution.core.default_model_retry_layer import DefaultModelRetryLayer
from eve_python.execution.core.step_session import (
    SessionStore,
    StepRuntime,
    fail_turn,
    prepare_model_call,
    step_source_of,
    working_task_ids,
)
from eve_python.harness.action_result_helpers import is_tool_result_error
from eve_python.harness.messages import anchor_to_turn, create_framework_user_message
from eve_python.harness.session_machine.calls import request_calls
from eve_python.harness.session_machine.content import complete_parts
from eve_python.harness.session_machine.history import change_history
from eve_python.harness.session_machine.transitions import set_next_state
from eve_python.harness.turn_client_context import (
    get_turn_client_context_state,
    set_turn_client_context_state,
)
from eve_python.harness.types import StepResult
from eve_python.kernel.session_state import next_task_hold
from eve_python.protocol.projection import active_turn_id_of
from eve_python.shared.errors import to_error_message

MAX_HARNESS_NEXT_STEPS = 25

type NextReason = Literal["input", "model", "call", "tasks"]


class InvalidHarnessActionError(Exception):
    pass


class RunNextInput(TypedDict):
    """``reason``, ``defaultAction() -> action``, ``settle({"result"?, "stepOutput"})``, and
    optionally ``lastStep()``, ``modelRetry``, ``clientContext``, ``turnInput``,
    ``modelResult``, ``modelTextEmitted``, ``runModel(appended=None)`` and ``abortSignal``."""

    reason: NextReason
    defaultAction: Callable[[], Any]
    settle: Callable[[Mapping[str, Any]], Awaitable[StepResult]]
    lastStep: NotRequired[Callable[[], Any]]
    modelRetry: NotRequired[str]
    clientContext: NotRequired[Sequence[str] | None]
    turnInput: NotRequired[Sequence[Mapping[str, Any]] | None]
    modelResult: NotRequired[Any]
    modelTextEmitted: NotRequired[bool]
    runModel: NotRequired[Callable[..., Awaitable[StepResult]]]
    abortSignal: NotRequired[Any]


async def run_next_stage(
    runtime: StepRuntime, store: SessionStore, input: RunNextInput
) -> StepResult:
    reason = input["reason"]
    default_action = input["defaultAction"]
    settle = input["settle"]
    last_step = input.get("lastStep")
    model_retry = input.get("modelRetry")
    client_context = input.get("clientContext")
    turn_input = input.get("turnInput")
    model_result = input.get("modelResult")
    model_text_emitted = input.get("modelTextEmitted") is True
    run_model = input.get("runModel")
    abort_signal = input.get("abortSignal")
    stack = await session_harness(runtime.ctx)
    next_layers: list[dict[str, Any]] = []
    for index, layer in enumerate(stack.layers):
        definition = layer.definition
        if definition is None or not callable(definition.get("next")):
            continue
        retry = definition.get(DefaultModelRetryLayer)
        if retry is not None and retry["reason"] != model_retry:
            continue
        name = None if retry is None else definition.get("name")
        next_layers.append(
            {
                "fn": definition["next"],
                "key": name if name is not None else f"{layer.label}:{index}",
                "retry": retry,
            }
        )
    working_tasks = working_task_ids(runtime, store.session())
    current_state = store.view()["turn"].get("next") or {
        "continuations": {},
        "steps": 0,
        "tags": {},
    }
    view = store.view()["projection"]["view"]
    turn_id = active_turn_id_of(store.view()["projection"])
    turn_row = None if turn_id is None else view["turns"].get(turn_id)
    turn_start = None if turn_row is None else turn_row.get("introducedAt")
    calls = settled_turn_calls(view["calls"], turn_start, current_state["tags"])
    last = None if last_step is None else last_step()

    load_draft: Callable[[], Awaitable[Any]] = once(
        cast(Any, lambda: step_draft(step_source_of(runtime, store)))
    )
    history = store.session()["history"]
    base_ctx: list[dict[str, Any]] = []

    async def draft_system() -> Any:
        return await (await load_draft()).system()

    async def draft_tools() -> Any:
        return await (await load_draft()).tools()

    def context_of() -> dict[str, Any]:
        if not base_ctx:
            base_ctx.append(
                harness_context(
                    runtime.ctx,
                    history=history if turn_input is None else [*history, *turn_input],
                    system=draft_system,
                    tools=draft_tools,
                    view=view,
                )
            )
        return base_ctx[0]

    incremented: dict[str, None] = {}
    default = once(default_action)

    async def invoke(layer: Mapping[str, Any], _state: Any, below: Any, _index: int) -> Any:
        below_action: list[Any] = []
        context = {
            **context_of(),
            "calls": calls,
            "continuations": current_state["continuations"].get(layer["key"], 0),
            "lastStep": last,
            "reason": reason,
            "workingTasks": working_tasks,
        }

        async def call_below() -> Any:
            result = await below()
            below_action.append(result)
            return result

        returned = layer["fn"](context, call_below)
        chosen = validate_action(await returned if inspect.isawaitable(returned) else returned)
        if layer["retry"] is None and ("model" in chosen or "call" in chosen):
            lower = below_action[0] if below_action else await default()
            if "model" not in lower:
                incremented[layer["key"]] = None
        return chosen

    try:
        action = await run_onion(next_layers, None, invoke, lambda _state: default())
    except InvalidHarnessActionError as error:
        return await fail_turn(runtime, store, error, "HARNESS_FAILED")
    next_continuations: dict[str, int] = {**current_state["continuations"]}
    for key in incremented:
        next_continuations[key] = next_continuations.get(key, 0) + 1

    async def save_next_state(
        *,
        last_reason: Literal["call"] | None = None,
        steps: int | None = None,
        tags: Mapping[str, str] | None = None,
    ) -> None:
        state: dict[str, Any] = {"continuations": dict(next_continuations)}
        if last_reason is not None:
            state["lastReason"] = last_reason
        state["steps"] = current_state["steps"] if steps is None else steps
        state["tags"] = dict(current_state["tags"] if tags is None else tags)
        await store.apply(set_next_state(store.view(), state))

    def commit_next_input() -> None:
        _commit_next_input(store, client_context=client_context, turn_input=turn_input)

    if "fail" in action:
        message = action["fail"] if isinstance(action["fail"], str) else action["fail"]["message"]
        return await fail_turn(runtime, store, Exception(message), "HARNESS_FAILED")

    if "wait" in action:
        if len(working_tasks) == 0:
            return await fail_turn(
                runtime,
                store,
                Exception(
                    'Harness "next" returned `{ wait: "tasks" }` with no running background tasks.'
                ),
                "HARNESS_FAILED",
            )
        commit_next_input()
        await save_next_state()
        if turn_id is not None:
            session = store.session()
            store.set_session(
                {
                    **session,
                    "state": next_task_hold.write(
                        session.get("state"), {"turnId": turn_id, "taskIds": list(working_tasks)}
                    ),
                }
            )
        return {
            "outcome": {"kind": "waiting", "hold": {"kind": "tasks", "taskIds": working_tasks}},
            "session": store.session(),
        }

    if "settle" in action:
        commit_next_input()
        settled = action["settle"]
        text = settled if isinstance(settled, str) else settled.get("text")
        if text is not None and len(text) > 0 and not model_text_emitted and turn_id is not None:
            part_id = f"harness_reply_{turn_id}_{store.position()['sequence']}"
            await store.publish(
                complete_parts(
                    [{"kind": "text", "partId": part_id, "phase": "reply", "value": text}],
                    {"turnId": turn_id},
                )
            )
            store.set_session(
                change_history(
                    store.session(), {"append": [{"content": text, "role": "assistant"}]}
                )
            )
        settle_input: dict[str, Any] = {"stepOutput": text}
        if model_result is not None:
            settle_input["result"] = model_result
        return await settle(settle_input)

    counts_as_harness_step = "call" in action or (
        "model" in action and (action["model"] is not True or len(incremented) > 0)
    )
    next_steps = current_state["steps"] + 1 if counts_as_harness_step else current_state["steps"]
    if counts_as_harness_step and next_steps > MAX_HARNESS_NEXT_STEPS:
        return await fail_turn(
            runtime,
            store,
            Exception(
                f'Harness "next" exceeded the maximum of {MAX_HARNESS_NEXT_STEPS} loop steps in '
                "one turn."
            ),
            "HARNESS_LOOP_LIMIT",
        )

    if "model" in action:
        message = None if action["model"] is True else action["model"].get("message")
        retry_layer = next(
            (
                layer
                for layer in next_layers
                if layer["retry"] is not None and layer["retry"]["notice"] == message
            ),
            None,
        )
        if retry_layer is not None:
            key = retry_layer["key"]
            next_continuations[key] = next_continuations.get(key, 0) + 1
        appended = (
            anchor_to_turn(create_framework_user_message("execution.retry", message), turn_id)
            if retry_layer is not None
            and retry_layer["retry"].get("anchorNotice") is True
            and isinstance(message, str)
            and turn_id is not None
            else _harness_message(message)
        )
        if (
            len(next_layers) > 0
            or len(incremented) > 0
            or counts_as_harness_step
            or current_state.get("lastReason") is not None
        ):
            await save_next_state(steps=next_steps)
        if run_model is not None and len(turn_input or []) > 0:
            return await run_model(appended)
        commit_next_input()
        if appended is not None:
            store.set_session(change_history(store.session(), {"append": [appended]}))
        if run_model is not None:
            return await run_model()
        return {"outcome": {"kind": "continue"}, "session": store.session()}

    commit_next_input()
    return await _execute_harness_calls(
        runtime,
        store,
        action["call"],
        abort_signal=abort_signal if abort_signal is not None else runtime.config.abort_signal,
        next_steps=next_steps,
        save_next_state=save_next_state,
        settle=settle,
        tags=current_state["tags"],
    )


def _commit_next_input(
    store: SessionStore,
    *,
    client_context: Sequence[str] | None,
    turn_input: Sequence[Mapping[str, Any]] | None,
) -> None:
    turn_id = active_turn_id_of(store.view()["projection"])
    if client_context is not None and len(client_context) > 0 and turn_id is not None:
        current = store.session()
        existing = get_turn_client_context_state(current.get("state"), turn_id)
        store.set_session(
            set_turn_client_context_state(
                current,
                {
                    "insertionIndex": len(current["history"])
                    if existing is None
                    else existing["insertionIndex"],
                    "messages": list(client_context),
                    "turnId": turn_id,
                },
            )
        )
    if turn_input is not None:
        store.set_session(change_history(store.session(), {"append": cast(Any, list(turn_input))}))


def _harness_message(message: Any) -> dict[str, Any] | None:
    if message is None:
        return None
    if isinstance(message, str):
        return create_framework_user_message("execution.retry", message)
    return dict(message)


async def _execute_harness_calls(
    runtime: StepRuntime,
    store: SessionStore,
    requested: Sequence[Mapping[str, Any]],
    *,
    abort_signal: Any,
    next_steps: int,
    save_next_state: Callable[..., Awaitable[None]],
    settle: Callable[[Mapping[str, Any]], Awaitable[StepResult]],
    tags: Mapping[str, str],
) -> StepResult:
    from eve_python.execution.hitl.intake import enforce_budget, human_input_context, park_batch
    from eve_python.execution.model_port.call.tools import ends_turn_tools
    from eve_python.execution.step.after_model import EndingCall, calls_end_turn
    from eve_python.execution.tool_port.call_executor import execute_calls
    from eve_python.execution.tool_port.tool_call_io import check_tool_call_input

    if len(requested) == 0:
        return await fail_turn(
            runtime,
            store,
            Exception('Harness "next" returned `{ call: [] }` with no tool calls.'),
            "HARNESS_FAILED",
        )
    over_budget = await enforce_budget(runtime, store, store.session()["history"])
    if over_budget is not None:
        return over_budget  # type: ignore[no-any-return]
    from eve_python.execution.step.prompt import Prompt

    failed = await prepare_model_call(
        runtime, store, Prompt(client_context=None, messages=list(store.session()["history"]))
    )
    if failed is not None:
        return failed
    position = store.position()
    sequence, step_index, turn_id = position["sequence"], position["stepIndex"], position["turnId"]
    catalog = await step_catalog(step_source_of(runtime, store))
    next_tags: dict[str, str] = {**tags}
    tool_calls: list[dict[str, Any]] = []
    for index, entry in enumerate(requested):
        resolved = catalog.resolve({"input": entry.get("input") or {}, "toolName": entry["tool"]})
        if resolved is None:
            return await fail_turn(
                runtime,
                store,
                Exception(
                    f'Harness "next" requested tool "{entry["tool"]}", which is not in this '
                    "step's catalog."
                ),
                "HARNESS_FAILED",
            )
        call_id = f"harness_{turn_id}_{next_steps}_{index}"
        checked = await check_tool_call_input(
            resolved["definition"], resolved["call"]["input"], call_id
        )
        if checked["kind"] != "valid":
            detail = (
                checked["message"]  # type: ignore[typeddict-item]
                if checked["kind"] == "invalid"
                else to_error_message(checked["error"])  # type: ignore[typeddict-item]
            )
            return await fail_turn(
                runtime,
                store,
                Exception(
                    f'Harness "next" called tool "{entry["tool"]}" with invalid input: {detail}'
                ),
                "HARNESS_FAILED",
            )
        if entry.get("tag") is not None:
            next_tags[call_id] = entry["tag"]
        tool_calls.append(
            {
                "input": checked["value"],  # type: ignore[typeddict-item]
                "toolCallId": call_id,
                "toolName": resolved["call"]["toolName"],
                "type": "tool-call",
            }
        )

    await store.publish(
        request_calls(
            [
                {
                    "action": {
                        "callId": call["toolCallId"],
                        "input": call["input"],
                        "kind": "tool-call",
                        "toolName": call["toolName"],
                    },
                    "owner": {"turnId": turn_id},
                }
                for call in tool_calls
            ]
        )
    )
    event = {"sequence": sequence, "stepIndex": step_index, "turnId": turn_id}

    async def before_tool_start() -> None:
        if runtime.config.checkpoint is not None:
            await runtime.config.checkpoint(store.session())

    batch = await execute_calls(
        [
            {"callId": call["toolCallId"], "input": call["input"], "toolName": call["toolName"]}
            for call in tool_calls
        ],
        abort_signal=abort_signal,
        approval_memory=human_input_context(store)["approvalMemory"],
        before_tool_start=before_tool_start,
        continuations=runtime.config.continuations,
        ctx=runtime.ctx,
        event=event,
        messages=store.session()["history"],
        mode="evaluate",
        publish=store.publish,
        tools=catalog,
    )
    parts = [result["part"] for result in [*batch["settled"], *batch["denied"]]]
    assistant_message = {"content": list(tool_calls), "role": "assistant"}
    response_messages = (
        [assistant_message, {"content": parts, "role": "tool"}]
        if len(parts) > 0
        else [assistant_message]
    )
    await save_next_state(last_reason="call", steps=next_steps, tags=next_tags)
    ends_turn = await calls_end_turn(
        [
            EndingCall(
                failed=is_tool_result_error(result["part"]["output"]),
                output=result["part"]["output"]["value"]
                if result["part"]["output"]["type"] == "json"
                else result["part"]["output"],
                tool_call_id=result["part"]["toolCallId"],
                tool_name=result["part"]["toolName"],
            )
            for result in batch["settled"]
        ],
        ends_turn_tools(catalog, True),
    )
    if (
        len(batch["asks"]) > 0
        or len(batch["workflow"]) > 0
        or len(batch["continuations"]) > 0
        or len(batch["promoted"]) > 0
        or len(batch["signIns"]) > 0
    ):
        return await park_batch(  # type: ignore[no-any-return]
            runtime,
            store,
            ends_turn=True if ends_turn else None,
            event=event,
            messages=response_messages,
            tools=catalog,
            asks=batch["asks"],
            clearances=batch["clearances"],
            continuations=batch["continuations"],
            promoted=batch["promoted"],
            sign_ins=batch["signIns"],
            workflow_calls=[
                {"input": call["input"], "toolCallId": call["callId"], "toolName": call["toolName"]}
                for call in batch["workflow"]
            ],
        )
    store.set_session(change_history(store.session(), {"append": response_messages}))
    if ends_turn:
        return await settle({"stepOutput": None})
    return {"outcome": {"kind": "continue"}, "session": store.session()}


def settled_turn_calls(
    calls: Mapping[str, Mapping[str, Any]],
    turn_start: int | float | None,
    tags: Mapping[str, str],
) -> list[dict[str, Any]]:
    if turn_start is None:
        return []
    result: list[dict[str, Any]] = []
    for row in calls.values():
        if row["introducedAt"] < turn_start or row["status"] != "settled":
            continue
        outcome = row.get("outcome")
        status = (
            "completed"
            if outcome == "completed"
            else "denied"
            if outcome == "rejected"
            else "cancelled"
            if outcome in ("interrupted", "abandoned")
            else "failed"
        )
        entry: dict[str, Any] = {"callId": row["callId"]}
        if row.get("error") is not None:
            entry["error"] = row["error"]["message"]
        entry["input"] = row.get("input")
        if "output" in row:
            entry["output"] = row["output"]
        entry["status"] = status
        if row["callId"] in tags:
            entry["tag"] = tags[row["callId"]]
        entry["tool"] = row["capability"]["name"]
        result.append(entry)
    return result


_ACTION_KEYS = ("model", "call", "settle", "fail", "wait")


def validate_action(action: Any) -> dict[str, Any]:
    if not isinstance(action, Mapping):
        raise InvalidHarnessActionError(
            'Harness "next" must return an action object (`model`, `call`, `settle`, `fail`, or '
            "`wait`)."
        )
    keys = [key for key in _ACTION_KEYS if key in action]
    if len(keys) != 1:
        raise InvalidHarnessActionError(
            'Harness "next" must return an action with exactly one key (model, call, settle, '
            f"fail, or wait); got {', '.join(keys) or 'none'}."
        )
    key = keys[0]
    if not _valid_action_value(key, action[key]):
        raise InvalidHarnessActionError(f'Harness "next" returned an invalid `{key}` action.')
    return dict(action)


def _optional_string(field: Any) -> bool:
    return field is None or isinstance(field, str)


def _valid_action_value(key: str, value: Any) -> bool:
    if key == "model":
        return value is True or (
            isinstance(value, Mapping)
            and (
                _optional_string(value.get("message"))
                or (isinstance(value.get("message"), Mapping) and "role" in value["message"])
            )
        )
    if key == "call":
        return isinstance(value, list) and all(
            isinstance(entry, Mapping)
            and isinstance(entry.get("tool"), str)
            and _optional_string(entry.get("tag"))
            for entry in value
        )
    if key == "settle":
        return isinstance(value, str) or (
            isinstance(value, Mapping) and _optional_string(value.get("text"))
        )
    if key == "fail":
        return isinstance(value, str) or (
            isinstance(value, Mapping) and isinstance(value.get("message"), str)
        )
    return value == "tasks"
