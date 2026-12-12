"""Port of ``shared/action-request-name.ts`` (upstream-eve/packages/eve/src)."""

from collections.abc import Mapping
from typing import Any

from eve_python.shared.guards import is_object


def action_request_name(action: Mapping[str, Any]) -> str:
    kind = action["kind"]
    if kind == "load-skill":
        return str(action["name"])
    if kind == "subagent-call":
        return str(action["subagentName"])
    if kind == "remote-agent-call":
        return str(action["remoteAgentName"])
    return str(action["toolName"])


def skill_target(input: Any) -> str | None:
    return input["name"] if is_object(input) and isinstance(input.get("name"), str) else None
