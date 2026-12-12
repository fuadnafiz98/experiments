"""Port of ``execution/core/effective-agent-config.test.ts``.

eve builds the session agent from a compiled bundle (``fromCompiledBundle``); eve-python has no
compiler, so the agent is a session agent with the same settings.
"""

from typing import Any

from eve_python.context.container import ContextContainer
from eve_python.context.keys import DynamicSubagentAgentConfigKey, SessionAgentKey
from eve_python.definitions.session_agent import create_session_agent
from eve_python.execution.core.effective_agent_config import agent_limits, agent_settings
from eve_python.testing.core_agent import create_core_agent


class _Step:
    def __init__(self, ctx: ContextContainer) -> None:
        self.ctx = ctx


def _agent() -> Any:
    base = create_core_agent(model="main-model", name="researcher").agent
    settings = {
        "compaction": {"model": {"id": "compaction-model"}, "thresholdPercent": 0.9},
        "limits": {"sessionTimeoutMs": 60_000},
        "reasoning": "low",
    }
    return create_session_agent(
        adapters=base.adapters,
        connections=lambda: None,
        delegates=lambda _ctx: {},
        harness=base.harness,
        id=lambda: "researcher",
        name=lambda: "researcher",
        reference=lambda: {"id": "core:researcher", "kind": "runtime"},
        revision=base.revision,
        roster=lambda _selections: None,
        sandbox=base.sandbox,
        settings=lambda: settings,
    )


def test_are_the_agents_own() -> None:
    ctx = ContextContainer()
    agent = _agent()
    ctx.set(SessionAgentKey, agent)

    assert agent_settings(_Step(ctx)) == {
        "compactionModel": {"id": "compaction-model"},
        "reasoning": "low",
        "thresholdPercent": 0.9,
    }
    limits = agent_limits(agent, ctx)
    assert limits is not None
    assert limits["sessionTimeoutMs"] == 60_000


def test_are_a_dynamic_subagent_configs_in_its_session() -> None:
    ctx = ContextContainer()
    agent = _agent()
    ctx.set(SessionAgentKey, agent)
    ctx.set(
        DynamicSubagentAgentConfigKey,
        {
            "compaction": {"model": {"id": "subagent-compaction-model"}, "thresholdPercent": 0.75},
            "description": "Perform deep research.",
            "limits": {"sessionTimeoutMs": 120_000},
            "model": {"id": "subagent-model"},
            "reasoning": "high",
        },
    )

    assert agent_settings(_Step(ctx)) == {
        "compactionModel": {"id": "subagent-compaction-model"},
        "reasoning": "high",
        "thresholdPercent": 0.75,
    }
    assert agent_limits(agent, ctx) == {"sessionTimeoutMs": 120_000}
