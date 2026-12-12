"""Port of ``execution/model-port/provider-tools.test.ts``.

eve mocks the AI SDK provider packages and AI Gateway's tools; here the native searches are
ai-python provider tools, checked by their tool shape, and the AI Gateway backends raise
``NotImplementedError`` (eve-python never uses AI Gateway). Model ids are placeholders; the
"Gemini before 3" cases build that profile directly instead of naming a model.
"""

from dataclasses import dataclass, replace
from typing import Any

import ai
import pytest

from eve_python.execution.model_port.ai_python import to_ai_tools
from eve_python.execution.model_port.model_profile import resolve_model_profile
from eve_python.execution.model_port.provider_tool_schemas import (
    WEB_SEARCH_ANTHROPIC_OUTPUT_SCHEMA,
    WEB_SEARCH_EXA_OUTPUT_SCHEMA,
    WEB_SEARCH_GOOGLE_OUTPUT_SCHEMA,
    WEB_SEARCH_OPENAI_OUTPUT_SCHEMA,
    WEB_SEARCH_PARALLEL_OUTPUT_SCHEMA,
)
from eve_python.execution.model_port.provider_tools import (
    resolve_framework_tool_from_upstream_type,
    resolve_web_search_backend,
    resolve_web_search_output_schema,
    resolve_web_search_provider_tool,
)


@dataclass(frozen=True)
class _Provider:
    name: str


@dataclass(frozen=True)
class _Model:
    id: str
    provider: _Provider


GATEWAY_CASES: list[tuple[str, Any, str | None]] = [
    ("openai/test-model", None, "parallel"),
    ("openai/test-model", {"provider": "exa"}, "exa"),
    ("anthropic/test-model", None, "parallel"),
    ("openai/test-model", {"provider": "native"}, "openai"),
    ("anthropic/test-model", {"provider": "native"}, "anthropic"),
    ("google/test-model", {"provider": "native"}, "google"),
    ("xai/test-model", {"provider": "native"}, None),
    ("xai/test-model", {"fallback": "parallel", "provider": "native"}, "parallel"),
]


@pytest.mark.parametrize(("model", "selection", "expected"), GATEWAY_CASES)
def test_uses_gateway_search_for_gateway_model(
    model: str, selection: Any, expected: str | None
) -> None:
    profile = resolve_model_profile(model)
    result = (
        resolve_web_search_backend(profile)
        if selection is None
        else resolve_web_search_backend(profile, selection)
    )
    assert result == expected


def test_uses_no_native_search_for_a_gateway_google_model_whose_search_drops_tools() -> None:
    # eve: "google/gemini-2.5-flash" with { provider: "native" } -> null.
    profile = replace(resolve_model_profile("google/test-model"), google_search_drops_tools=True)
    assert resolve_web_search_backend(profile, {"provider": "native"}) is None


@pytest.mark.parametrize(
    ("provider", "expected"),
    [
        ("openai.responses", "openai"),
        ("anthropic.messages", "anthropic"),
        ("google.generative-ai", "google"),
        ("openrouter.chat", None),
        ("some-provider", None),
    ],
)
def test_uses_native_search_for_direct_provider_when_it_has_one(
    provider: str, expected: str | None
) -> None:
    profile = resolve_model_profile(_Model(id="test-model", provider=_Provider(provider)))
    assert resolve_web_search_backend(profile) == expected


def test_uses_no_native_search_for_a_direct_google_model_whose_search_drops_tools() -> None:
    # eve: direct "google.generative-ai" with "gemini-2.5-pro" -> null.
    profile = replace(
        resolve_model_profile(_Model(id="test-model", provider=_Provider("google.generative-ai"))),
        google_search_drops_tools=True,
    )
    assert resolve_web_search_backend(profile) is None


def test_uses_native_search_for_ai_python_provider_strings() -> None:
    assert resolve_web_search_backend(resolve_model_profile("openai:test-model")) == "openai"
    assert resolve_web_search_backend(resolve_model_profile("anthropic:test-model")) == "anthropic"


async def test_uses_anthropic_web_search_20250305_to_avoid_the_unsupported_beta_header() -> None:
    tool = await resolve_web_search_provider_tool("anthropic")
    assert tool["type"] == "provider"
    assert tool["id"] == "anthropic.web_search_20250305"
    assert tool["outputSchema"] == WEB_SEARCH_ANTHROPIC_OUTPUT_SCHEMA
    [converted] = to_ai_tools({"web_search": tool})
    assert converted.kind == "provider"
    assert converted.tool_config is not None
    assert converted.tool_config.id == "anthropic.web_search_20250305"


async def test_uses_openai_web_search_for_the_openai_backend() -> None:
    tool = await resolve_web_search_provider_tool("openai")
    assert tool["id"] == "openai.web_search"
    assert tool["outputSchema"] == WEB_SEARCH_OPENAI_OUTPUT_SCHEMA
    [converted] = to_ai_tools({"web_search": tool})
    assert isinstance(converted, ai.Tool)
    assert converted.tool_config is not None
    assert converted.tool_config.id == "openai.web_search"


async def test_google_search_grounding_is_not_ported() -> None:
    # eve: uses Google googleSearch for the Google backend. ai-python has no Google provider.
    with pytest.raises(NotImplementedError, match=r"roadmap 3\.1"):
        await resolve_web_search_provider_tool("google")


@pytest.mark.parametrize("backend", ["exa", "parallel", "browserbase", "tako"])
async def test_ai_gateway_search_backends_are_not_built(backend: Any) -> None:
    # eve: uses gateway exaSearch / parallelSearch. eve-python never uses AI Gateway.
    with pytest.raises(NotImplementedError, match="AI Gateway"):
        await resolve_web_search_provider_tool(backend)


def test_resolves_output_schemas_per_selected_backend() -> None:
    assert resolve_web_search_output_schema("anthropic") is WEB_SEARCH_ANTHROPIC_OUTPUT_SCHEMA
    assert resolve_web_search_output_schema("exa") is WEB_SEARCH_EXA_OUTPUT_SCHEMA
    assert resolve_web_search_output_schema("google") is WEB_SEARCH_GOOGLE_OUTPUT_SCHEMA
    assert resolve_web_search_output_schema("openai") is WEB_SEARCH_OPENAI_OUTPUT_SCHEMA
    assert resolve_web_search_output_schema("parallel") is WEB_SEARCH_PARALLEL_OUTPUT_SCHEMA


def test_maps_the_anthropic_web_search_20250305_type_back_to_web_search() -> None:
    assert resolve_framework_tool_from_upstream_type("web_search_20250305") == "web_search"


def test_maps_openai_web_searchs_tool_type_and_include_value_back_to_web_search() -> None:
    assert resolve_framework_tool_from_upstream_type("web_search") == "web_search"
    assert (
        resolve_framework_tool_from_upstream_type("web_search_call.action.sources") == "web_search"
    )


def test_returns_none_for_unknown_upstream_tool_types() -> None:
    assert resolve_framework_tool_from_upstream_type("computer_20251022") is None
    assert resolve_framework_tool_from_upstream_type("some.future.tool") is None
