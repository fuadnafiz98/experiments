"""The session's agent, read from the context.

Port of ``definitions/agent.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from typing import Any

from eve_python.runtime.sessions.session_agent_key import SessionAgentKey


def session_agent(ctx: Any) -> Any:
    agent = ctx.get(SessionAgentKey)
    if agent is None:
        raise LookupError("The session has no agent in its context.")
    return agent
