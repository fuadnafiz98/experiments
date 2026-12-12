"""The agent a session runs: its identity, harness stack and settings.

Port of ``runtime/sessions/session-agent.ts`` (upstream-eve/packages/eve/src). ``settings`` is
eve's ``SessionAgentSettings`` as a dict with its keys (``eagerToolExecution``, ``limits``
with ``sessionTimeoutMs`` and ``sessionUsage``, ``compaction``, ``reasoning``,
``modelCallsPerStep``, ``retention``). Channel adapters, delegation rosters, sandboxes and
connections are later roadmap items; a session agent carries them through untouched.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Protocol, TypedDict

from eve_python.context.key_names import ROOT_RUNTIME_AGENT_NODE_ID


class SessionAgentSettings(TypedDict, total=False):
    compaction: dict[str, Any]
    eagerToolExecution: bool
    reasoning: Any
    limits: dict[str, Any]
    modelCallsPerStep: int
    retention: Any


class SessionAgent(Protocol):
    """``id``, ``name``, ``reference`` (``{"kind": "bundle"|"runtime", ...}``), ``node_id``,
    ``settings``; ``await harness()`` returns the session's ``HarnessStack``."""

    @property
    def id(self) -> str: ...
    @property
    def name(self) -> str | None: ...
    @property
    def node_id(self) -> str | None: ...
    @property
    def reference(self) -> Mapping[str, Any]: ...
    @property
    def settings(self) -> SessionAgentSettings: ...
    @property
    def compiled(self) -> Any: ...
    @property
    def adapters(self) -> Any: ...
    def harness(self) -> Awaitable[Any]: ...
    def revision(self) -> Awaitable[str]: ...
    def delegates(self, ctx: Any) -> Mapping[str, Any]: ...
    def roster(self, dynamic_selections: Any) -> Any: ...
    def sandbox(self) -> Awaitable[Any]: ...
    def connections(self) -> Any: ...


def runtime_node_id(agent: Any) -> str:
    node_id = getattr(agent, "node_id", None)
    return ROOT_RUNTIME_AGENT_NODE_ID if node_id is None else node_id


class _HeldAgent:
    __slots__ = ("agent", "count")

    def __init__(self, agent: Any) -> None:
        self.agent = agent
        self.count = 0


_held: dict[str, _HeldAgent] = {}


def hold_session_agent(agent: Any) -> Callable[[], None]:
    reference = agent.reference
    if reference.get("kind") != "runtime":
        raise ValueError(
            f'Agent "{agent.id}" is compiled from files; only a held agent can be held.'
        )
    id = reference["id"]
    hold = _held.get(id)
    if hold is None or hold.agent is not agent:
        hold = _HeldAgent(agent)
        _held[id] = hold
    this_hold = hold
    this_hold.count += 1
    released = False

    def release() -> None:
        nonlocal released
        if released:
            return
        released = True
        this_hold.count -= 1
        if this_hold.count == 0 and _held.get(id) is this_hold:
            del _held[id]

    return release


def resolve_held_session_agent(id: str) -> Any:
    hold = _held.get(id)
    if hold is None:
        raise LookupError(
            f'No agent "{id}" is held in this process. A session of a held agent runs only where '
            "it is held: hold it (holdSessionAgent) before the session's steps do."
        )
    return hold.agent
