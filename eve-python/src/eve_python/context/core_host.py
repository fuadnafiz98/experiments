"""The host services the core reads: authorization and background tasks.

The parts of ``context/core-host.ts`` (upstream-eve/packages/eve/src) the tool-execution and
human-in-the-loop layers read. eve-python configures no OAuth authorization host (OAuth
sign-ins are roadmap 3.x), so ``core_host().authorization`` is ``None`` and every path guarded by
it takes eve's "none configured" branch. Background task dispatch (workflow tools, task
promotion) is roadmap 3.x: dispatching nothing returns no requests; anything else raises.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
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


# --- Appended by the execution/core port: the host ports a core step runs with
# (``HostPorts``), their resolution and scoping (``resolveCoreHost``, ``withCoreHost``).
# ``core_host()`` and ``resolved_core_host()`` above still read the process-wide host; a step's
# own ports reach the kernel through ``StepRuntime.host_ports`` and ``HostPorts.step_lifecycle``.


@dataclass
class HostPorts:
    """``CoreHost`` as an embedder passes it to ``run_core_step``: every port is optional.
    ``step_lifecycle`` has optional ``open_step(**input)`` and ``on_publish(**input)``."""

    telemetry: Any = None
    attachments: Any = None
    web_search_provider: Any = None
    model_credentials: Any = None
    session_agent_resolver: Any = None
    background_tasks: Any = None
    authorization: Any = None
    step_lifecycle: Any = None


@dataclass
class ResolvedHostPorts:
    authorization: Any
    background_tasks: Any
    attachments: Any = None
    telemetry: Any = None
    web_search_provider: Any = None


_CORE_HOST_SCOPE = "eve.core-host"


def resolve_core_host(host: Any) -> ResolvedHostPorts:
    tasks = getattr(host, "background_tasks", None)
    return ResolvedHostPorts(
        authorization=getattr(host, "authorization", None),
        background_tasks=_HOST.background_tasks if tasks is None else tasks,
        attachments=getattr(host, "attachments", None),
        telemetry=getattr(host, "telemetry", None),
        web_search_provider=getattr(host, "web_search_provider", None),
    )


def scoped_host_ports() -> Any:
    """The ``HostPorts`` of the innermost ``with_core_host``, or ``None``."""
    from eve_python.context.container import context_scope_value

    return context_scope_value(_CORE_HOST_SCOPE)


def with_core_host[T](host: Any, run: Callable[[], T]) -> T:
    from eve_python.context.container import context_scope_value, with_context_scope_value

    if context_scope_value(_CORE_HOST_SCOPE) is host:
        return run()  # type: ignore[no-any-return]
    return with_context_scope_value(_CORE_HOST_SCOPE, host, run)  # type: ignore[no-any-return]
