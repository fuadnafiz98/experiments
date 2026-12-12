"""The agent settings a step runs with: a dynamic subagent's config, or the session agent's.

Port of ``execution/core/effective-agent-config.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from typing import Any, NotRequired, TypedDict

from eve_python.context.keys import DynamicSubagentAgentConfigKey
from eve_python.definitions.agent import session_agent


class AgentSettings(TypedDict):
    """Keys whose TS value is ``undefined`` are present with ``None``."""

    compactionModel: NotRequired[Any]
    reasoning: NotRequired[Any]
    thresholdPercent: NotRequired[int | float | None]


def agent_settings(step: Any) -> AgentSettings:
    """``step`` has a ``ctx`` context reader."""
    config = step.ctx.get(DynamicSubagentAgentConfigKey)
    if config is not None:
        compaction = config.get("compaction") or {}
        return {
            "compactionModel": compaction.get("model"),
            "reasoning": config.get("reasoning"),
            "thresholdPercent": compaction.get("thresholdPercent"),
        }
    settings = session_agent(step.ctx).settings
    compaction = settings.get("compaction") or {}
    return {
        "compactionModel": compaction.get("model"),
        "reasoning": settings.get("reasoning"),
        "thresholdPercent": compaction.get("thresholdPercent"),
    }


def agent_limits(agent: Any, ctx: Any) -> dict[str, Any] | None:
    config = ctx.get(DynamicSubagentAgentConfigKey)
    if config is None:
        limits: dict[str, Any] | None = agent.settings.get("limits")
        return limits
    return config.get("limits")  # type: ignore[no-any-return]
