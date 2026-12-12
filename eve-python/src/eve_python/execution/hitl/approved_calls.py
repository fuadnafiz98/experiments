"""Running approved calls again (``recheck``) and reporting their sign-ins.

Port of ``execution/hitl/approved-calls.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, TypedDict

from eve_python.execution.tool_port.call_executor import (
    APPROVED_CALL_INTERRUPTED_MESSAGE,
    CallResult,
    Publish,
    ToolSignIn,
    WorkflowCall,
    execute_calls,
)
from eve_python.harness.clearance import Clearance
from eve_python.harness.hitl.sign_ins import sign_in_attempt_key
from eve_python.harness.session_machine.transitions import call_sign_ins_settled_commit
from eve_python.shared.abort import AbortSignal
from eve_python.shared.authorization_errors import is_connection_authorization_failed_error
from eve_python.shared.errors import to_error_message
from eve_python.tools.task_handoff import PromotedTaskCall

__all__ = [
    "APPROVED_CALL_INTERRUPTED_MESSAGE",
    "ApprovedCallsResult",
    "SignInReports",
    "run_approved_calls",
    "sign_in_reports",
]


@dataclass(frozen=True)
class SignInReports:
    #: ``async report(call, failure=None)``.
    report: Callable[..., Awaitable[None]]
    #: ``completed(calls)`` returns the ``SignInCompleted`` callback.
    completed: Callable[[Sequence[Mapping[str, Any]]], Callable[..., Awaitable[None]]]


def sign_in_reports(*, publish: Publish, view: Callable[[], Mapping[str, Any]]) -> SignInReports:
    reported: dict[str, asyncio.Future[None]] = {}

    async def settle(call: Mapping[str, Any], challenge: Mapping[str, Any], failure: Any) -> None:
        refused = failure if is_connection_authorization_failed_error(failure) else None
        if failure is None:
            outcome = None
        else:
            outcome = {
                "reason": to_error_message(failure)
                if refused is None
                else (getattr(refused, "reason", None) or str(refused)),
            }
            if refused is not None:
                outcome["retryable"] = getattr(refused, "retryable", None)
        commit = call_sign_ins_settled_commit(view(), {**call, "signIns": [challenge]}, outcome)
        if commit is not None:
            await publish(commit)

    def report_one(
        call: Mapping[str, Any], challenge: Mapping[str, Any], failure: Any
    ) -> asyncio.Future[None]:
        key = sign_in_attempt_key(challenge)
        pending = reported.get(key)
        if pending is None:
            pending = asyncio.ensure_future(settle(call, challenge, failure))
            reported[key] = pending
        return pending

    async def report(call: Mapping[str, Any], failure: Any = None) -> None:
        await asyncio.gather(
            *(report_one(call, challenge, failure) for challenge in call.get("signIns") or [])
        )

    def completed(calls: Sequence[Mapping[str, Any]]) -> Callable[..., Awaitable[None]]:
        async def on_completed(result: Mapping[str, Any], failure: Any = None) -> None:
            attempt_id = result.get("attemptId")
            if attempt_id is None:
                return
            for call in calls:
                challenge = next(
                    (
                        entry
                        for entry in call.get("signIns") or []
                        if entry.get("attemptId") == attempt_id
                    ),
                    None,
                )
                if challenge is not None:
                    await report_one(call, challenge, failure)

        return on_completed

    return SignInReports(report=report, completed=completed)


class ApprovedCallsResult(TypedDict):
    approvals: list[Any]
    clearances: dict[str, Clearance]
    continuations: list[Any]
    promotedTasks: list[PromotedTaskCall]
    settled: list[CallResult]
    signIns: list[ToolSignIn]
    workflow: list[WorkflowCall]


async def run_approved_calls(
    *,
    approvals: Sequence[Mapping[str, Any]],
    ctx: Any,
    tools: Any,
    messages: Sequence[dict[str, Any]],
    publish: Publish,
    abort_signal: AbortSignal | None,
    view: Callable[[], Mapping[str, Any]],
    allow_task_promotion: bool | None = None,
    before_tool_start: Callable[[], Awaitable[None]] | None = None,
    continuations: Sequence[Any] | None = None,
    event: Mapping[str, Any] | None = None,
    excluded_tools: Sequence[str] | None = None,
    approval_memory: Any = None,
    telemetry: Mapping[str, Any] | None = None,
    responder_of: Callable[[Mapping[str, Any]], Mapping[str, Any] | None] | None = None,
    sign_ins: SignInReports | None = None,
) -> ApprovedCallsResult:
    report_sign_ins = (
        sign_ins if sign_ins is not None else sign_in_reports(publish=publish, view=view)
    ).report

    def executable(approval: Mapping[str, Any]) -> dict[str, Any]:
        responder = None if responder_of is None else responder_of(approval)

        async def before_result(result: Mapping[str, Any]) -> None:
            await report_sign_ins(approval, result["failure"] if result["invoked"] else None)

        call = dict(approval["call"])
        if responder is not None:
            call["responder"] = responder
        call["beforeResult"] = before_result
        return call

    batch = await execute_calls(
        [executable(approval) for approval in approvals],
        mode="recheck",
        abort_signal=abort_signal,
        allow_task_promotion=allow_task_promotion is True,
        approval_memory=approval_memory,
        before_tool_start=before_tool_start,
        continuations=continuations,
        ctx=ctx,
        event=event,
        excluded_tools=excluded_tools,
        messages=messages,
        publish=publish,
        telemetry=telemetry,
        tools=tools,
        view=view,
    )
    return {
        "approvals": batch["asks"],
        "clearances": batch["clearances"],
        "continuations": batch["continuations"],
        "promotedTasks": batch["promoted"],
        "settled": [*batch["settled"], *batch["denied"]],
        "signIns": batch["signIns"],
        "workflow": batch["workflow"],
    }
