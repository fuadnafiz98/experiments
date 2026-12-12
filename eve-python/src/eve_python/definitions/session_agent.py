"""Building a ``SessionAgent`` from lazily read parts.

Port of ``definitions/session-agent.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Mapping
from typing import Any


class _SessionAgent:
    def __init__(
        self,
        *,
        id: Callable[[], str],
        reference: Callable[[], Mapping[str, Any]],
        harness: Callable[[], Awaitable[Any]],
        settings: Callable[[], Mapping[str, Any]],
        revision: Callable[[], Awaitable[str]],
        adapters: Any,
        delegates: Callable[[Any], Mapping[str, Any]],
        roster: Callable[[Any], Any],
        sandbox: Callable[[], Awaitable[Any]],
        connections: Callable[[], Any],
        name: Callable[[], str | None] | None,
        node_id: Callable[[], str | None] | None,
        compiled: Any,
    ) -> None:
        self._id = id
        self._name = name
        self._node_id = node_id
        self._reference_of = reference
        self._settings_of = settings
        self._harness_of = harness
        self._reference: Mapping[str, Any] | None = None
        self._settings: Mapping[str, Any] | None = None
        self._harness: asyncio.Future[Any] | None = None
        self.adapters = adapters
        self.compiled = compiled
        self.connections = connections
        self.delegates = delegates
        self.roster = roster
        self.revision = revision
        self.sandbox = sandbox

    @property
    def id(self) -> str:
        return self._id()

    @property
    def name(self) -> str | None:
        return None if self._name is None else self._name()

    @property
    def node_id(self) -> str | None:
        return None if self._node_id is None else self._node_id()

    @property
    def reference(self) -> Mapping[str, Any]:
        if self._reference is None:
            self._reference = self._reference_of()
        return self._reference

    @property
    def settings(self) -> Mapping[str, Any]:
        if self._settings is None:
            self._settings = self._settings_of()
        return self._settings

    async def harness(self) -> Any:
        building = self._harness
        if building is None:
            building = asyncio.ensure_future(self._harness_of())
            self._harness = building
        try:
            return await asyncio.shield(building)
        except BaseException:
            if self._harness is building:
                self._harness = None
            raise


def create_session_agent(
    *,
    id: Callable[[], str],
    reference: Callable[[], Mapping[str, Any]],
    harness: Callable[[], Awaitable[Any]],
    settings: Callable[[], Mapping[str, Any]],
    revision: Callable[[], Awaitable[str]],
    adapters: Any,
    delegates: Callable[[Any], Mapping[str, Any]],
    roster: Callable[[Any], Any],
    sandbox: Callable[[], Awaitable[Any]],
    connections: Callable[[], Any],
    name: Callable[[], str | None] | None = None,
    node_id: Callable[[], str | None] | None = None,
    compiled: Any = None,
) -> Any:
    return _SessionAgent(
        id=id,
        reference=reference,
        harness=harness,
        settings=settings,
        revision=revision,
        adapters=adapters,
        delegates=delegates,
        roster=roster,
        sandbox=sandbox,
        connections=connections,
        name=name,
        node_id=node_id,
        compiled=compiled,
    )
