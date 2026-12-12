"""Serializing a context container to JSON-shaped data and back.

Port of ``context/serialize.ts`` (upstream-eve/packages/eve/src). The session agent is stored
by reference: a held agent (``{"kind": "runtime", "id"}``) is found again with
``resolve_held_session_agent``, or with a host's ``session_agent_resolver`` when the core host
has one. Compiled bundle agents need such a resolver.
"""

from __future__ import annotations

import inspect
from collections.abc import Mapping
from typing import Any

from eve_python.context.container import ContextContainer
from eve_python.context.key import resolve_key
from eve_python.context.key_names import BUNDLE_CONTEXT_KEY_NAME, SESSION_AGENT_CONTEXT_KEY_NAME
from eve_python.context.logging import create_logger, log_error
from eve_python.runtime.sessions.session_agent import resolve_held_session_agent
from eve_python.runtime.sessions.session_agent_key import (
    SessionAgentKey,
    read_agent_reference,
    write_agent_reference,
)

log = create_logger("context.serialize")
STATE_LAYOUT_KEY = "eve.stateLayout"
STATE_LAYOUT_VERSION = 1
_AGENT_FIELDS = frozenset({BUNDLE_CONTEXT_KEY_NAME, SESSION_AGENT_CONTEXT_KEY_NAME})


class IncompatibleStateLayoutError(Exception):
    def __init__(self, key: str | None = None) -> None:
        super().__init__(
            "Incompatible context state layout"
            + ("" if key is None else f' for key "{key}"')
            + ". This deployment cannot read the saved state. Continue this session on its "
            "original deployment or start a new session."
        )
        self.name = "IncompatibleStateLayoutError"


def serialize_context(ctx: ContextContainer) -> dict[str, Any]:
    data: dict[str, Any] = {}
    holds_agent = False
    for key, value in ctx.entries():
        try:
            if key.name == SessionAgentKey.name:
                name, reference = write_agent_reference(value.reference)
                data[name] = reference
                holds_agent = True
                continue
            data[key.name] = value if key.codec is None else key.codec.serialize(value)
        except Exception as error:
            log_error(log, "failed to serialize context key", error, {"key": key.name})
            raise
    if holds_agent or any(name.startswith("eve:mount.") for name in data):
        data[STATE_LAYOUT_KEY] = STATE_LAYOUT_VERSION
    return data


def _session_agent_resolver() -> Any:
    from eve_python.context import core_host as core_host_module

    host = core_host_module.core_host()
    return getattr(host, "session_agent_resolver", None)


async def _maybe_await(value: Any) -> Any:
    return await value if inspect.isawaitable(value) else value


async def deserialize_context(serialized: Mapping[str, Any]) -> ContextContainer:
    data: Mapping[str, Any] = serialized
    ctx = ContextContainer()
    layout = data.get(STATE_LAYOUT_KEY)
    if layout is not None and layout != STATE_LAYOUT_VERSION:
        raise IncompatibleStateLayoutError()
    if layout is None and any(
        value is not None and name.startswith("eve:mount.") for name, value in data.items()
    ):
        raise IncompatibleStateLayoutError()
    reference = read_agent_reference(data)
    if reference is not None:
        resolver = _session_agent_resolver()
        if resolver is not None:
            agent = await _maybe_await(resolver.resolve_session_agent(reference))
        elif reference["kind"] == "runtime":
            agent = resolve_held_session_agent(reference["id"])
        else:
            raise RuntimeError(
                "Deserializing a compiled bundle agent requires CoreHost.sessionAgentResolver "
                "(import #runtime/register-eve-host.js)."
            )
        if getattr(agent, "compiled", None) is not None and layout is None and resolver is not None:
            data = await _maybe_await(
                resolver.adopt_legacy_state_layout(dict(data), agent.compiled)
            )
        ctx.set(SessionAgentKey, agent)
    for name, raw in data.items():
        if name in _AGENT_FIELDS or name == STATE_LAYOUT_KEY:
            continue
        key = resolve_key(name)
        if key is None:
            log.warn("dropping unknown context key during deserialization", {"key": name})
            continue
        try:
            ctx.set(
                key,
                raw if key.codec is None else await _maybe_await(key.codec.deserialize(raw, ctx)),
            )
        except Exception as error:
            log_error(log, "failed to deserialize context key", error, {"key": name})
            raise
    return ctx
