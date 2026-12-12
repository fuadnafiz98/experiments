"""Port of ``execution/model-port/provider-tools.ts``: which web search a model gets.

The AI Gateway search backends (``exa``, ``parallel``, ``browserbase``, ``tako``) are resolved
as in eve but cannot be built: eve-python never uses AI Gateway, so building one raises
``NotImplementedError``. The native OpenAI and Anthropic searches are built as ai-python
provider tools.
"""

from collections.abc import Mapping
from typing import Final, Literal

from eve_python.execution.model_port.builtin_provider_tools import (
    ProviderTool,
    builtin_provider_tools,
)
from eve_python.execution.model_port.model_profile import ModelProfile
from eve_python.execution.model_port.provider_tool_schemas import (
    WEB_SEARCH_ANTHROPIC_OUTPUT_SCHEMA,
    WEB_SEARCH_EXA_OUTPUT_SCHEMA,
    WEB_SEARCH_GOOGLE_OUTPUT_SCHEMA,
    WEB_SEARCH_OPENAI_OUTPUT_SCHEMA,
    WEB_SEARCH_PARALLEL_OUTPUT_SCHEMA,
    WEB_SEARCH_TOOL_NAME,
)
from eve_python.shared.json import JsonObject
from eve_python.shared.web_search import WebSearchSelection

GatewaySchemaBackend = Literal["browserbase", "tako"]
SchemaBackend = Literal["anthropic", "exa", "google", "openai", "parallel"]
WebSearchBackend = Literal[
    "anthropic", "exa", "google", "openai", "parallel", "browserbase", "tako"
]
NativeWebSearchBackend = Literal["anthropic", "google", "openai"]

_UPSTREAM_TOOL_TYPE_TO_FRAMEWORK_NAME: Final[Mapping[str, str]] = {
    "web_search_20250305": WEB_SEARCH_TOOL_NAME,
    "web_search": WEB_SEARCH_TOOL_NAME,
    "web_search_call.action.sources": WEB_SEARCH_TOOL_NAME,
}

_NATIVE_WEB_SEARCH_BACKENDS: Final = frozenset({"anthropic", "google", "openai"})

_DEFAULT_SELECTION: Final[WebSearchSelection] = {"provider": "parallel"}


def resolve_framework_tool_from_upstream_type(type: str) -> str | None:
    return _UPSTREAM_TOOL_TYPE_TO_FRAMEWORK_NAME.get(type)


def resolve_web_search_output_schema(backend: SchemaBackend) -> JsonObject:
    match backend:
        case "anthropic":
            return WEB_SEARCH_ANTHROPIC_OUTPUT_SCHEMA
        case "exa":
            return WEB_SEARCH_EXA_OUTPUT_SCHEMA
        case "google":
            return WEB_SEARCH_GOOGLE_OUTPUT_SCHEMA
        case "openai":
            return WEB_SEARCH_OPENAI_OUTPUT_SCHEMA
        case "parallel":
            return WEB_SEARCH_PARALLEL_OUTPUT_SCHEMA


def resolve_web_search_backend(
    profile: ModelProfile, selection: WebSearchSelection = _DEFAULT_SELECTION
) -> WebSearchBackend | None:
    if not profile.gateway:
        return _resolve_native_web_search_backend(profile)
    if selection["provider"] != "native":
        return selection["provider"]
    return _resolve_native_web_search_backend(profile) or selection.get("fallback")


def _resolve_native_web_search_backend(profile: ModelProfile) -> NativeWebSearchBackend | None:
    if profile.provider not in _NATIVE_WEB_SEARCH_BACKENDS:
        return None
    if profile.provider == "google" and profile.google_search_drops_tools:
        return None
    return profile.provider  # type: ignore[return-value]


async def resolve_web_search_provider_tool(backend: WebSearchBackend) -> ProviderTool:
    match backend:
        case "browserbase" | "tako" | "exa" | "parallel":
            raise NotImplementedError(
                f"AI Gateway {backend} search is roadmap 3.1 in docs/plan.md "
                "(eve-python does not use AI Gateway)"
            )
        case "openai" | "anthropic" | "google":
            return await builtin_provider_tools[backend]()


def _attach_web_search_output_schema(tool: ProviderTool, backend: SchemaBackend) -> ProviderTool:
    """Kept for the AI Gateway backends, which are not built here."""
    return {**tool, "outputSchema": resolve_web_search_output_schema(backend)}
