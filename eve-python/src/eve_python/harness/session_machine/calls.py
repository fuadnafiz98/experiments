"""Commits for calls: requesting, starting and settling them.

Port of ``harness/session-machine/calls.ts`` (upstream-eve/packages/eve/src). A requested call
is the keyword arguments of ``call_requested`` as a dict (``action``, ``owner``, ``label``,
``hidden``, ``input_error``).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from eve_python.harness.call_facts import call_requested, call_settled_from, call_started
from eve_python.harness.clearance import Clearance
from eve_python.harness.session_machine.commit import commit_of
from eve_python.harness.types import Commit


def request_calls(calls: Sequence[Mapping[str, Any]]) -> Commit:
    return commit_of([call_requested(**call) for call in calls])


def request_call(call: Mapping[str, Any]) -> Commit:
    return request_calls([call])


def request_provider_calls(calls: Sequence[Mapping[str, Any]]) -> Commit:
    return commit_of(
        [
            fact
            for call in calls
            for fact in (
                call_requested(**call),
                call_started(call["action"]["callId"], cleared_by={"policy": "provider"}),
            )
        ]
    )


def start_call(clearance: Clearance) -> Commit:
    cleared_by = clearance.get("clearedBy")
    if cleared_by is None:
        return commit_of([call_started(clearance["callId"])])
    return commit_of([call_started(clearance["callId"], cleared_by=cleared_by)])


def settle_call(result: Mapping[str, Any], **options: Any) -> Commit:
    return commit_of([call_settled_from(result, **options)])
