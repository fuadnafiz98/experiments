"""Commits for context changes (compaction): starting, its summary run, completing, failing.

Port of ``harness/session-machine/context-changes.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.harness.facts import (
    context_started,
    run_requested,
    run_settled_facts,
    run_started,
)
from eve_python.harness.session_machine.commit import commit_of
from eve_python.harness.types import Commit
from eve_python.protocol.projection.selectors import open_work
from eve_python.protocol.projection.tables import SessionView
from eve_python.shared.errors import to_error_message
from eve_python.shared.missing import MISSING


def start_change(data: Mapping[str, Any]) -> Commit:
    return commit_of([context_started(data)])


def start_summary_run(*, change_id: str, run_id: str, model_id: str) -> Commit:
    return commit_of(
        [
            run_requested({"changeId": change_id}, run_id),
            run_started(attempt=0, model_id=model_id, run_id=run_id),
        ]
    )


def complete_compaction(
    *,
    change_id: str,
    run_id: str,
    run_open: bool,
    summarized: bool,
    usage: Mapping[str, Any] | None,
) -> Commit:
    if summarized:
        settled = run_settled_facts(
            {
                "finishReason": "stop",
                "outcome": "completed",
                "runId": run_id,
                "usage": MISSING if usage is None else usage,
            }
        )
    elif run_open:
        settled = run_settled_facts({"outcome": "abandoned", "runId": run_id})
    else:
        settled = []
    return commit_of(
        [
            *settled,
            {
                "data": {"changeId": change_id, "kind": "compaction", "outcome": "completed"},
                "type": "context.settled",
            },
        ]
    )


def fail_change(
    view: SessionView,
    *,
    change_id: str,
    error: object,
    spent: Mapping[str, Any] | None = None,
) -> Commit:
    change = view["changes"].get(change_id)
    if change is None or change.get("status") != "running":
        return commit_of([])
    info = {"code": "COMPACTION_FAILED", "message": to_error_message(error)}
    runs = open_work(view, {"changeId": change_id})["runs"]
    facts = []
    for run in runs:
        settlement: dict[str, Any] = {"error": info, "outcome": "failed", "runId": run["runId"]}
        if spent is not None and spent["runId"] == run["runId"]:
            settlement["usage"] = spent["usage"]
        facts.extend(run_settled_facts(settlement))
    return commit_of(
        [
            *facts,
            {
                "data": {
                    "changeId": change_id,
                    "error": info,
                    "kind": change.get("kind") or "compaction",
                    "outcome": "failed",
                },
                "type": "context.settled",
            },
        ]
    )
