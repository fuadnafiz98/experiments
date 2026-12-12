"""The host services the core reads: authorization and background tasks.

The parts of ``context/core-host.ts`` (upstream-eve/packages/eve/src) the tool-execution and
human-in-the-loop layers read. eve-python configures no OAuth authorization host (OAuth
sign-ins are roadmap 3.x), so ``core_host().authorization`` is ``None`` and every path guarded by
it takes eve's "none configured" branch. Background task dispatch (workflow tools, task
promotion) is roadmap 3.x: dispatching nothing returns no requests; anything else raises.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any


class BackgroundTasks:
    def dispatch_calls(
        self, session: Mapping[str, Any], input: Mapping[str, Any]
    ) -> dict[str, Any]:
        calls: Sequence[Any] = input.get("calls") or []
        promoted: Sequence[Any] = input.get("promoted") or []
        if len(calls) == 0 and len(promoted) == 0:
            return {"requests": [], "session": session}
        raise NotImplementedError(
            "Workflow tools and background tasks are roadmap 3.x in docs/plan.md"
        )


@dataclass
class CoreHost:
    authorization: Any = None
    background_tasks: BackgroundTasks = field(default_factory=BackgroundTasks)


_HOST = CoreHost()


def core_host() -> CoreHost:
    return _HOST


def resolved_core_host() -> CoreHost:
    return _HOST
