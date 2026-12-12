"""The context key that holds the session's agent, and how its reference is stored.

Port of ``runtime/sessions/session-agent-key.ts`` (upstream-eve/packages/eve/src).
``SessionAgentKey`` is the key ``context/keys.py`` already registers under
``"eve.sessionAgent"``.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.context.key_names import BUNDLE_CONTEXT_KEY_NAME, SESSION_AGENT_CONTEXT_KEY_NAME
from eve_python.context.keys import SessionAgentKey

__all__ = [
    "SessionAgentKey",
    "compiled_bundle_of",
    "read_agent_reference",
    "require_compiled_bundle",
    "write_agent_reference",
]

assert SessionAgentKey.name == SESSION_AGENT_CONTEXT_KEY_NAME


def compiled_bundle_of(ctx: Any) -> Any:
    agent = ctx.get(SessionAgentKey)
    return None if agent is None else getattr(agent, "compiled", None)


def require_compiled_bundle(ctx: Any) -> Any:
    bundle = compiled_bundle_of(ctx)
    if bundle is None:
        raise LookupError(
            "This needs an agent compiled from files: the session's context has no compiled agent."
        )
    return bundle


def write_agent_reference(reference: Mapping[str, Any]) -> tuple[str, Any]:
    if reference["kind"] == "bundle":
        return BUNDLE_CONTEXT_KEY_NAME, {
            "nodeId": reference.get("nodeId"),
            "source": reference["source"],
        }
    return SESSION_AGENT_CONTEXT_KEY_NAME, dict(reference)


def read_agent_reference(data: Mapping[str, Any]) -> dict[str, Any] | None:
    bundle = data.get(BUNDLE_CONTEXT_KEY_NAME)
    if bundle is not None:
        return {"kind": "bundle", "nodeId": bundle.get("nodeId"), "source": bundle["source"]}
    stored = data.get(SESSION_AGENT_CONTEXT_KEY_NAME)
    return None if stored is None else dict(stored)
