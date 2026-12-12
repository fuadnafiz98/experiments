"""The `/eve/v1/info` body: eve's agent-info version 5.

eve's client parses this strictly (`client/agent-info-schema.ts`), and its
TUI reads the header from it. Phase 1 reports what eve-python has: the
agent, its model, its instructions and its tools. The other sections
(skills, connections, channels, schedules, subagents) are empty lists until
their roadmap items land.
"""

from __future__ import annotations

from typing import Any

from eve_python.agent.spec import Agent

_APP: dict[str, Any] = {"kind": "application"}


def _source(logical_path: str, kind: str = "markdown") -> dict[str, Any]:
    # A "module" source needs a compiled binding, which TS emits; Python
    # files are reported as markdown-free "module" sources with a filesystem
    # binding.
    src: dict[str, Any] = {
        "logicalPath": logical_path,
        "owner": _APP,
        "sourceId": f"app:{logical_path}",
        "sourceKind": kind,
    }
    if kind == "module":
        src["binding"] = {
            "backing": {
                "externalDependencies": [],
                "kind": "filesystem",
                "sourcePath": logical_path,
            },
            "logicalPath": logical_path,
            "owner": _APP,
        }
    return src


def _model(agent: Agent) -> dict[str, Any]:
    model_id = agent.model_id or "unknown"
    provider = model_id.split(":", 1)[0] if ":" in model_id else "custom"
    return {
        "id": model_id,
        "routing": {"kind": "external", "provider": provider},
        "endpoint": {"kind": "external", "provider": provider},
    }


def _tool(t: Any, agent: Agent) -> dict[str, Any]:
    spec = t.tool.spec
    return {
        **_source(f"agent/tools/{t.name}.py", "module"),
        "name": t.name,
        "description": (spec.description if spec else None) or "",
        "hasAuth": False,
        "hasExecute": True,
        "hasModelOutputProjection": False,
        "hasOutputSchema": False,
        "inputSchema": spec.params if spec else {},
        "requiresApproval": bool(t.require_approval),
    }


def agent_info(agent: Agent, *, development: bool) -> dict[str, Any]:
    root = agent.root or "."
    app_root = root.rsplit("/", 1)[0] if root.endswith("/agent") else root
    return {
        "agent": {
            "agentRoot": root,
            "appRoot": app_root,
            "config": _source("agent/agent.py", "module"),
            "model": _model(agent),
            "name": agent.name,
            "nodeId": "root",
        },
        "capabilities": {"devRoutes": False},
        "channels": {"routes": [], "shadowed": []},
        "composition": {"disabled": [], "shadowed": []},
        "connections": [],
        "diagnostics": {"discoveryErrors": 0, "discoveryWarnings": 0},
        "hooks": [],
        "instructions": {
            "dynamic": [],
            "static": [
                {
                    **_source("agent/instructions.md"),
                    "name": "instructions",
                    "content": agent.instructions,
                    "role": "system",
                }
            ],
        },
        "kernelEffects": [],
        "kind": "eve-agent-info",
        "memories": [],
        "mode": "development" if development else "production",
        "remoteAgents": {"entries": [], "total": 0},
        "sandbox": {
            **_source("agent/sandbox", "markdown"),
            "provider": "none",
            "revisionHash": "none",
        },
        "schedules": [],
        "skills": {"dynamic": [], "static": []},
        "subagents": {"local": [], "total": 0},
        "tools": {"dynamic": [], "static": [_tool(t, agent) for t in agent.tools]},
        "version": 5,
        "workspace": {"resourceRoot": None, "rootEntries": []},
    }
