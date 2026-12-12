"""Parked batches of tool work: building them from a step's messages, reading and updating their
work, and rendering them back into history.

Port of ``harness/session-machine/suspended-steps.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from eve_python.harness.session_machine.state import (
    ApprovalAsk,
    Batch,
    StepCoordinates,
    TurnState,
    Work,
    WorkPhase,
)
from eve_python.harness.types import ModelMessage
from eve_python.kernel.work_phase import (
    in_work_phase,
    is_work_batch_complete,
    is_work_settled,
    ready_phase_of,
    reduce_work_phase,
    settled_phase_of,
)
from eve_python.protocol.task_calls import TASK_WAIT_DEFAULT_TIMEOUT_MS, TaskToolCall, js_string
from eve_python.protocol.task_tools import TASK_CANCEL_TOOL_NAME, TASK_WAIT_TOOL_NAME
from eve_python.shared.guards import is_object
from eve_python.shared.missing import MISSING

type ToolResultPart = dict[str, Any]


def add_batch(turn: TurnState, batch: Batch) -> TurnState:
    return {**turn, "batches": [*turn["batches"], batch]}


def work_sign_ins(work: Work) -> list[dict[str, Any]]:
    sign_ins: list[dict[str, Any]] = (
        work["phase"]["signIns"] if in_work_phase(work, "awaiting_sign_in") else []
    )
    return sign_ins


def _with_phase(work: Work, phase: WorkPhase) -> Work:
    return {**work, "phase": phase}


def settled_phase(result: Any, skill_load: Any = MISSING) -> WorkPhase:
    return settled_phase_of(result, skill_load)


def ready_phase(clearing: Mapping[str, Any]) -> WorkPhase:
    return ready_phase_of(clearing)


def is_batch_complete(batch: Batch) -> bool:
    return is_work_batch_complete(batch["work"])


def batch_running_tasks(batch: Batch) -> list[dict[str, Any]]:
    return [
        work["phase"]["task"]
        for work in batch["work"].values()
        if in_work_phase(work, "running_task")
    ]


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def batch_pending_task_tool_calls(batch: Batch) -> list[TaskToolCall]:
    calls: list[TaskToolCall] = []
    for call_id, work in batch["work"].items():
        if is_work_settled(work):
            continue
        input = work["call"]["input"]
        tool_name = work["call"]["toolName"]
        if tool_name == TASK_CANCEL_TOOL_NAME:
            task_id = js_string(input["taskId"]) if "taskId" in input else "undefined"
            calls.append({"callId": call_id, "kind": TASK_CANCEL_TOOL_NAME, "taskId": task_id})
        elif tool_name == TASK_WAIT_TOOL_NAME:
            timeout_seconds: Any = input.get("timeoutSeconds")
            calls.append(
                {
                    "callId": call_id,
                    "kind": TASK_WAIT_TOOL_NAME,
                    "timeoutMs": timeout_seconds * 1_000
                    if _is_number(timeout_seconds)
                    else TASK_WAIT_DEFAULT_TIMEOUT_MS,
                }
            )
    return calls


def batch_continuations(batches: Sequence[Batch]) -> list[dict[str, Any]]:
    return [
        {"callId": call_id, **work["phase"]["driver"]}
        for batch in batches
        for call_id, work in batch["work"].items()
        if in_work_phase(work, "running_driver")
    ]


def work_approval_ask(call_id: str, work: Work) -> ApprovalAsk | None:
    if not in_work_phase(work, "awaiting_approval"):
        return None
    approval = work["phase"]["approval"]
    call: dict[str, Any] = {
        "callId": call_id,
        "input": work["call"]["input"],
        "toolName": work["call"]["toolName"],
    }
    if work["call"].get("version") is not None:
        call["version"] = work["call"]["version"]
    ask: dict[str, Any] = {"call": call}
    if approval.get("callerOnly") is True:
        ask["callerOnly"] = True
    ask["interactionId"] = approval["interactionId"]
    if approval.get("remember") is not None:
        ask["remember"] = approval["remember"]
    ask["request"] = approval["request"]
    out: ApprovalAsk = ask  # type: ignore[assignment]
    return out


def batch_approval_asks(batch: Batch) -> list[ApprovalAsk]:
    asks: list[ApprovalAsk] = []
    for call_id, work in batch["work"].items():
        ask = work_approval_ask(call_id, work)
        if ask is not None:
            asks.append(ask)
    return asks


def approval_hold(ask: Mapping[str, Any], response_auth: bool) -> WorkPhase:
    approval: dict[str, Any] = {}
    if ask.get("callerOnly") is True:
        approval["callerOnly"] = True
    approval["interactionId"] = ask["interactionId"]
    if ask.get("remember") is not None:
        approval["remember"] = ask["remember"]
    approval["request"] = ask["request"]
    if response_auth:
        approval["responseAuth"] = True
    return {"approval": approval, "kind": "awaiting_approval"}


def update_batch_work(batch: Batch, call_id: str, update: Callable[[Work], Work]) -> Batch:
    """Returns ``batch`` itself when the work does not change."""
    current = batch["work"].get(call_id)
    if current is None:
        return batch
    next = update(current)
    if next is current:
        return batch
    return {**batch, "work": {**batch["work"], call_id: next}}


def set_work_phase(batch: Batch, call_id: str, phase: Callable[[Work], WorkPhase]) -> Batch:
    return update_batch_work(batch, call_id, lambda work: _with_phase(work, phase(work)))


def create_batch(
    *,
    event: StepCoordinates,
    messages: Sequence[ModelMessage],
    requests: Sequence[ApprovalAsk] | None = None,
    tasks: Sequence[Mapping[str, Any]] | None = None,
    ends_turn: bool | None = None,
    excluded_tools: Sequence[str] | None = None,
    owner: str | None = None,
    requester: Any = MISSING,
    response_auth_required_request_ids: Sequence[str] | None = None,
) -> Batch:
    """``requester`` is ``MISSING`` when not given; ``None`` is an anonymous requester."""
    work: dict[str, Work] = {}
    for message in messages:
        if message["role"] != "assistant" or isinstance(message["content"], str):
            continue
        for part in message["content"]:
            if part["type"] == "tool-call" and part.get("providerExecuted") is not True:
                work[part["toolCallId"]] = {
                    "call": {
                        "input": _as_json_object(part.get("input")),
                        "toolName": part["toolName"],
                    },
                    "phase": {"kind": "pending"},
                }
    for message in messages:
        if message["role"] not in ("tool", "assistant") or isinstance(message["content"], str):
            continue
        for part in message["content"]:
            if part["type"] != "tool-result":
                continue
            existing = work.get(part["toolCallId"])
            if existing is None:
                continue
            skill_load = part.get("skillLoad", MISSING)
            work[part["toolCallId"]] = _with_phase(
                existing, settled_phase(part["output"], skill_load)
            )
    response_auth = set(response_auth_required_request_ids or [])
    for ask in requests or []:
        call: dict[str, Any] = {k: v for k, v in ask["call"].items() if k != "callId"}
        call_id = ask["call"]["callId"]
        prior = work.get(call_id)
        work[call_id] = {
            "call": call,  # type: ignore[typeddict-item]
            "phase": reduce_work_phase(
                prior["phase"] if prior is not None else {"kind": "pending"},
                {
                    "approval": approval_hold(ask, ask["interactionId"] in response_auth)[
                        "approval"
                    ],
                    "type": "request_approval",
                },
            ),
        }
    for task in tasks or []:
        prior = work.get(task["callId"])
        work[task["callId"]] = {
            "call": prior["call"]
            if prior is not None
            else {"input": task["input"], "toolName": task["toolName"]},
            "phase": reduce_work_phase(
                prior["phase"] if prior is not None else {"kind": "pending"},
                {"task": task, "type": "start_task"},
            ),
        }
    assistant: list[ModelMessage] = []
    for message in messages:
        if message["role"] != "tool":
            assistant.append(message)
            continue
        kept = [
            part
            for part in message["content"]
            if part["type"] != "tool-result" or part["toolCallId"] not in work
        ]
        if len(kept) > 0:
            assistant.append({**message, "content": kept})
    batch: dict[str, Any] = {"assistant": assistant}
    if ends_turn is True:
        batch["endsTurn"] = True
    if excluded_tools is not None:
        batch["excludedTools"] = excluded_tools
    batch["key"] = event
    if owner is not None:
        batch["owner"] = owner
    if requester is not MISSING:
        batch["requester"] = requester
    batch["work"] = work
    out: Batch = batch  # type: ignore[assignment]
    return out


def render_batch_transcript(
    batch: Batch, fallback: Callable[[str], str] | None = None
) -> list[ModelMessage]:
    rendered: set[str] = set()
    messages: list[ModelMessage] = []
    pending: list[tuple[str, str]] = []

    def to_part(call_id: str, tool_name: str, work: Work) -> ToolResultPart | None:
        settled = work["phase"] if is_work_settled(work) else None
        if settled is None and fallback is None:
            return None
        rendered.add(call_id)
        part: dict[str, Any] = {
            "output": settled["result"]
            if settled is not None
            else {"type": "text", "value": fallback(call_id)}  # type: ignore[misc]
        }
        if settled is not None and settled.get("skillLoad") is not None:
            part["skillLoad"] = settled["skillLoad"]
        part["toolCallId"] = call_id
        part["toolName"] = tool_name
        part["type"] = "tool-result"
        return part

    def flush(existing_tool: ModelMessage | None = None) -> None:
        nonlocal pending
        parts: list[ToolResultPart] = []
        for call_id, tool_name in pending:
            work = batch["work"].get(call_id)
            part = None if work is None else to_part(call_id, tool_name, work)
            if part is not None:
                parts.append(part)
        pending = []
        if existing_tool is not None:
            messages.append(
                existing_tool
                if len(parts) == 0
                else {**existing_tool, "content": [*existing_tool["content"], *parts]}
            )
        elif len(parts) > 0:
            messages.append({"content": parts, "role": "tool"})

    for message in batch["assistant"]:
        if message["role"] == "assistant":
            messages.append(message)
            if not isinstance(message["content"], str):
                for part in message["content"]:
                    if part["type"] == "tool-call" and part.get("providerExecuted") is not True:
                        pending.append((part["toolCallId"], part["toolName"]))
            continue
        if message["role"] == "tool" and len(pending) > 0:
            flush(message)
            continue
        if len(pending) > 0:
            flush()
        messages.append(message)
    if len(pending) > 0:
        flush()

    orphans: list[ToolResultPart] = []
    for call_id, work in batch["work"].items():
        if call_id in rendered:
            continue
        part = to_part(call_id, work["call"]["toolName"], work)
        if part is not None:
            orphans.append(part)
    if len(orphans) > 0:
        messages.append({"content": orphans, "role": "tool"})
    return messages


def with_result(messages: Sequence[ModelMessage], result: ToolResultPart) -> list[ModelMessage]:
    next = list(messages)
    asking = _find_call(next, result["toolCallId"])
    if asking is None:
        next.append({"content": [result], "role": "tool"})
        return next
    call, index = asking
    part = {**result, "toolName": call["toolName"]}
    end = index + 1
    while end < len(next) and next[end]["role"] == "assistant":
        end += 1
    following = next[end] if end < len(next) else None
    if following is not None and following["role"] == "tool":
        next[end] = {**following, "content": [*following["content"], part]}
    else:
        next.insert(end, {"content": [part], "role": "tool"})
    return next


def _find_call(messages: Sequence[ModelMessage], call_id: str) -> tuple[dict[str, Any], int] | None:
    for index, message in enumerate(messages):
        if message["role"] != "assistant" or isinstance(message["content"], str):
            continue
        for content in message["content"]:
            if content["type"] == "tool-call" and content["toolCallId"] == call_id:
                return content, index
    return None


def _as_json_object(value: object) -> dict[str, Any]:
    return value if is_object(value) else {}
