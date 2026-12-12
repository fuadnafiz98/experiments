"""Port of ``execution/model-port/builtin-provider-tools.ts``: each vendor's own web search.

eve builds these with the AI SDK provider packages. Here a provider tool is the AI SDK tool
shape (``{"type": "provider", "id", "args"}``) that ``ai_python.to_ai_tools`` turns into an
ai-python provider tool (``kind="provider"``). ``outputSchema`` is the JSON Schema itself, not
the AI SDK ``jsonSchema()`` wrapper.
"""

from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Final

from eve_python.execution.model_port.provider_tool_schemas import (
    WEB_SEARCH_ANTHROPIC_OUTPUT_SCHEMA,
    WEB_SEARCH_OPENAI_OUTPUT_SCHEMA,
)
from eve_python.shared.json import JsonObject

ProviderTool = dict[str, Any]


def _with_output_schema(tool: Mapping[str, Any], schema: JsonObject) -> ProviderTool:
    return {**tool, "outputSchema": schema}


async def _openai() -> ProviderTool:
    return _with_output_schema(
        {"type": "provider", "id": "openai.web_search", "args": {}},
        WEB_SEARCH_OPENAI_OUTPUT_SCHEMA,
    )


async def _anthropic() -> ProviderTool:
    # The 2025-03-05 version avoids the beta header the newer version needs.
    return _with_output_schema(
        {"type": "provider", "id": "anthropic.web_search_20250305", "args": {}},
        WEB_SEARCH_ANTHROPIC_OUTPUT_SCHEMA,
    )


async def _google() -> ProviderTool:
    raise NotImplementedError(
        "Google Search grounding is roadmap 3.1 in docs/plan.md (ai-python has no Google provider)"
    )


builtin_provider_tools: Final[Mapping[str, Callable[[], Awaitable[ProviderTool]]]] = {
    "openai": _openai,
    "anthropic": _anthropic,
    "google": _google,
}
