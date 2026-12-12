"""Commits for model runs and usage.

Port of ``harness/session-machine/runs.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal

from eve_python.harness.facts import (
    delegated_usage_fact,
    fact,
    run_requested,
    run_settled_facts,
    run_started,
    run_usage_recorded,
)
from eve_python.harness.session_machine.commit import Transition, commit_of
from eve_python.harness.session_machine.view import SessionView
from eve_python.harness.types import Commit, SessionEvent


def request_run(owner: Mapping[str, Any], run_id: str) -> Commit:
    return commit_of([run_requested(owner, run_id)])


def start_run(*, run_id: str, model_id: str, attempt: int) -> Commit:
    return commit_of([run_started(run_id=run_id, model_id=model_id, attempt=attempt)])


def retry_run(
    *,
    attempt: int,
    error: Mapping[str, Any],
    run_id: str,
    usage: Mapping[str, Any] | None = None,
) -> Commit:
    return commit_of(
        [
            fact("model.retried", {"attempt": attempt, "error": error, "runId": run_id}),
            *([] if usage is None else [run_usage_recorded(run_id, usage)]),
        ]
    )


def record_run_usage(run_id: str, usage: Mapping[str, Any]) -> Commit:
    return commit_of([run_usage_recorded(run_id, usage)])


def settle_run(settlement: Mapping[str, Any], result: Mapping[str, Any] | None = None) -> Commit:
    return commit_of(
        [
            *([] if result is None else [fact("content.completed", result)]),
            *run_settled_facts(settlement),
        ]
    )


def record_usage(
    *,
    kind: Literal["auxiliary", "decision"],
    usage: Mapping[str, Any],
    call_id: str | None = None,
) -> Commit:
    data: dict[str, Any] = {"kind": kind}
    if call_id is not None:
        data["owner"] = {"callId": call_id}
    data["usage"] = usage
    return commit_of([fact("usage.recorded", data)])


def record_late_spend(spends: Sequence[Mapping[str, Any]]) -> Commit:
    return commit_of([delegated_usage_fact(None, spend) for spend in spends])


def task_spend(
    view: SessionView,
    *,
    settling: Sequence[SessionEvent],
    source_call_id: str | None,
    spend: Mapping[str, Any],
    task_id: str,
) -> Transition:
    settled = [event for event in settling if event["type"] == "call.settled"]
    call = next(
        (event for event in settled if event["data"]["callId"] == source_call_id),
        settled[0] if settled else None,
    )
    event = (
        {**delegated_usage_fact(None, spend), "scope": {"taskId": task_id}}
        if call is None
        else delegated_usage_fact(call["data"]["callId"], spend)
    )
    return {"events": [event], "turn": view["turn"]}


def late_task_spend(view: SessionView, spend: Mapping[str, Any] | None) -> Transition:
    return {
        "events": [] if spend is None else [delegated_usage_fact(None, spend)],
        "turn": view["turn"],
    }
