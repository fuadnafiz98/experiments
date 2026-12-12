"""An embeddable core agent for tests: eve's ``createCoreAgent`` without the fenced host.

Port of the parts of ``embed/core-agent.ts`` (upstream-eve/packages/eve/src) a core step needs:
the session agent with eve's default harness stack (``default_eve_harness``) under the agent's
base layers (``eve.tools``, ``core#instructions``, ``core#model``), the agent's tool map and a
model resolver. Tools are ``HarnessToolDefinition`` objects or ``ai.AgentTool`` values (turned
into definitions with ``tools/ai_python.py``).

Not ported (roadmap 3.x in docs/plan.md): eve's default ``ask_question`` and ``sleep`` durable
tools (they need the fenced host's durable tool runner), subagents, sandboxes and connections,
and authored harnesses beyond what ``define_harness`` accepts.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from eve_python.definitions.harness.stack import (
    SECTION_ORDER,
    HarnessLayer,
    HarnessStack,
    InternalLayerRun,
    ToolTable,
    section,
    stack_of,
)
from eve_python.definitions.session_agent import create_session_agent
from eve_python.execution.core.default_harness import default_eve_harness
from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.shared.harness_definition import Harness


@dataclass(frozen=True)
class CoreAgent:
    agent: Any
    model_reference: dict[str, Any]
    resolve_model: Callable[[Mapping[str, Any]], Awaitable[Any]]
    tools: dict[str, HarnessToolDefinition]


_EMPTY_ROSTER = {"all": lambda: [], "get": lambda _name: None, "resolve": lambda _name: None}


def _tool_definition(name: str, tool: Any) -> HarnessToolDefinition:
    if isinstance(tool, HarnessToolDefinition):
        return tool
    from eve_python.tools.ai_python import harness_tool_definition

    definition = harness_tool_definition(tool)
    if definition.name != name:
        import dataclasses

        definition = dataclasses.replace(definition, name=name)
    return definition


def _core_settings(
    *,
    compaction: Mapping[str, Any] | None,
    limits: Mapping[str, Any] | None,
    reasoning: Any,
) -> dict[str, Any]:
    settings: dict[str, Any] = {}
    if compaction is not None and compaction.get("threshold") is not None:
        settings["compaction"] = {"thresholdPercent": compaction["threshold"]}
    limit = (limits or {}).get("sessionUsage")
    settings["limits"] = {
        "sessionTimeoutMs": (limits or {}).get("sessionTimeoutMs"),
        "sessionUsage": (lambda *_: False) if limit is False else limit,
    }
    if reasoning is not None:
        settings["reasoning"] = reasoning
    return settings


async def _model_id_resolver(reference: Mapping[str, Any]) -> Any:
    return reference["id"]


def create_core_agent(
    *,
    model: Any = None,
    id: str | None = None,
    name: str | None = None,
    node_id: str | None = None,
    model_context_window_tokens: int | None = None,
    instructions: str | Sequence[str] | None = None,
    tools: Mapping[str, Any] | None = None,
    harness: Harness | None = None,
    pre_layers: Sequence[HarnessLayer] = (),
    post_layers: Sequence[HarnessLayer] = (),
    resolve_model: Callable[[Mapping[str, Any]], Awaitable[Any]] | None = None,
    reasoning: Any = None,
    compaction: Mapping[str, Any] | None = None,
    limits: Mapping[str, Any] | None = None,
    eager_tool_execution: bool | None = None,
) -> CoreAgent:
    agent_id = id if id is not None else name if name is not None else "agent"
    model_id = (
        model
        if isinstance(model, str)
        else str(getattr(model, "id", None) or getattr(model, "model_id", None) or "custom-model")
        if model is not None
        else "custom-model"
    )
    model_reference: dict[str, Any] = {"id": model_id}
    if model_context_window_tokens is not None:
        model_reference["contextWindowTokens"] = model_context_window_tokens
    if reasoning is not None:
        model_reference["reasoning"] = reasoning

    tool_map = {name: _tool_definition(name, tool) for name, tool in (tools or {}).items()}
    instruction_list = (
        []
        if instructions is None
        else [instructions]
        if isinstance(instructions, str)
        else list(instructions)
    )
    user_harness = stack_of(
        [
            *([] if harness is None else [{"harness": harness, "label": agent_id}]),
            {"harness": default_eve_harness, "label": "eve"},
        ]
    )

    async def resolve_tools(run: InternalLayerRun, below: Any) -> ToolTable:
        lower: ToolTable = await below()
        entries = dict(lower["entries"])
        step: Mapping[str, Any] = run.where.get("step") or {}
        for tool_name, definition in step.get("agentTools", {}).items():
            entries.setdefault(tool_name, {"definition": definition, "source": "eve.tools"})
        return {**lower, "entries": entries}

    async def resolve_system(_run: InternalLayerRun, below: Any) -> Any:
        return [
            *(await below()),
            *(
                section(
                    f"core.instructions.{index}",
                    text,
                    order=SECTION_ORDER["instructions"] + index,
                )
                for index, text in enumerate(instruction_list)
            ),
        ]

    def resolve_core_model(_run: InternalLayerRun, _below: Any) -> Any:
        if isinstance(model, str):
            return {"reference": model_reference}
        return {"model": model, "reference": model_reference}

    base_layers = [
        HarnessLayer(id="eve.tools", label="agent tools", resolve_tools=resolve_tools),
        *(
            [
                HarnessLayer(
                    id="core.instructions", label="core#instructions", resolve_system=resolve_system
                )
            ]
            if len(instruction_list) > 0
            else []
        ),
        *(
            [HarnessLayer(id="core.model", label="core#model", resolve_model=resolve_core_model)]
            if model is not None
            else []
        ),
    ]
    stack = HarnessStack(
        layers=(*pre_layers, *user_harness.layers, *base_layers, *post_layers),
        naked=user_harness.naked,
    )
    settings = _core_settings(compaction=compaction, limits=limits, reasoning=reasoning)
    if eager_tool_execution is not None:
        settings["eagerToolExecution"] = eager_tool_execution

    async def harness_of() -> HarnessStack:
        return stack

    async def revision() -> str:
        return "core"

    async def no_sandbox() -> Any:
        return None

    agent = create_session_agent(
        adapters={"adaptersByKind": {}},
        connections=lambda: None,
        delegates=lambda _ctx: {},
        harness=harness_of,
        id=lambda: agent_id,
        name=lambda: name,
        node_id=None if node_id is None else (lambda: node_id),
        reference=lambda: {"id": f"core:{agent_id}", "kind": "runtime"},
        revision=revision,
        roster=lambda _selections: _EMPTY_ROSTER,
        sandbox=no_sandbox,
        settings=lambda: settings,
    )
    return CoreAgent(
        agent=agent,
        model_reference=model_reference,
        resolve_model=resolve_model if resolve_model is not None else _model_id_resolver,
        tools=tool_map,
    )


def next_harness(next: Callable[..., Any], *, extends: bool | None = None) -> Harness:
    """A harness with one ``next`` layer, for tests of the ``next`` stage.

    eve's tests write ``defineHarness({ next })``; authored harness hooks are not ported
    (``define_harness`` rejects ``next``), so this builds the layer directly, as eve-python's
    default retry layers are built (``execution/core/default_harness.py``).
    """
    from eve_python.shared.harness_definition import HarnessDefinition

    definition: dict[str, Any] = {"next": next}
    if extends is not None:
        definition["extends"] = extends
    return Harness((HarnessDefinition(definition),))
