"""Commits for child sessions.

Port of ``harness/session-machine/children.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.harness.facts import fact
from eve_python.harness.session_machine.commit import commit_of
from eve_python.harness.types import Commit


def open_child(data: Mapping[str, Any], scope: Mapping[str, Any]) -> Commit:
    return commit_of([{**fact("child.opened", data), "scope": _scoped(scope)}])


def record_child_sent(data: Mapping[str, Any], scope: Mapping[str, Any]) -> Commit:
    return commit_of([{**fact("child.sent", data), "scope": _scoped(scope)}])


def _scoped(scope: Mapping[str, Any]) -> dict[str, Any]:
    if scope.get("taskId") is None:
        return {"turnId": scope["turnId"]}
    return {"turnId": scope["turnId"], "taskId": scope["taskId"]}
