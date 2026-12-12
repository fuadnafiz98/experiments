"""Port of ``execution/model-port/model-profile.test.ts``.

Model ids are placeholders (the project keeps model identifiers out of its code); the cases
whose outcome depends on a model family's id (Gemini before 3) are skipped for that reason. A
model object is anything with an ``id`` and a ``provider`` (``provider.name`` in ai-python).
eve-python adds the ai-python ``provider:model`` strings.
"""

from dataclasses import dataclass, replace
from typing import Any

import pytest

from eve_python.execution.compaction.openai import OPENAI_NATIVE_COMPACTION
from eve_python.execution.model_port.model_profile import (
    AnthropicCache,
    ModelProfile,
    resolve_model_profile,
)


@dataclass(frozen=True)
class _Provider:
    name: str


@dataclass(frozen=True)
class _Model:
    id: str
    provider: _Provider


def model(provider: str, model_id: str = "test-model") -> _Model:
    return _Model(id=model_id, provider=_Provider(provider))


direct = ModelProfile(
    anthropic_cache=None,
    files_outside_tool_results=False,
    gateway=False,
    google_search_drops_tools=False,
    native_compaction=None,
    rejects_assistant_final_prompt=False,
    provider="",
)
openai = OPENAI_NATIVE_COMPACTION
five_minutes = AnthropicCache("5m")
one_hour = AnthropicCache("1h")

CASES: list[tuple[str, Any, ModelProfile, Any]] = [
    (
        "a bare Gateway id",
        "openai/test-model",
        replace(direct, gateway=True, native_compaction=openai, provider="openai"),
        None,
    ),
    (
        "a namespaced Gateway provider",
        model("gateway.language-model", "google/test-model"),
        replace(direct, gateway=True, provider="google"),
        None,
    ),
    (
        "direct Anthropic",
        model("anthropic.messages"),
        replace(
            direct,
            anthropic_cache=five_minutes,
            provider="anthropic",
            rejects_assistant_final_prompt=True,
        ),
        None,
    ),
    (
        "Vertex Anthropic",
        model("vertex.anthropic"),
        replace(
            direct,
            anthropic_cache=five_minutes,
            provider="vertex",
            rejects_assistant_final_prompt=True,
        ),
        None,
    ),
    (
        "Bedrock Converse with an Anthropic model id",
        model("amazon-bedrock", "ANTHROPIC.test-model:0"),
        replace(
            direct,
            anthropic_cache=five_minutes,
            provider="amazon-bedrock",
            rejects_assistant_final_prompt=True,
        ),
        None,
    ),
    (
        "Bedrock Converse with another model id",
        model("amazon-bedrock", "amazon.test-model:0"),
        replace(direct, provider="amazon-bedrock"),
        None,
    ),
    (
        "OpenAI Responses",
        model("openai.responses"),
        replace(direct, native_compaction=openai, provider="openai"),
        None,
    ),
    (
        "OpenAI Chat Completions",
        model("openai.chat"),
        replace(direct, files_outside_tool_results=True, provider="openai"),
        None,
    ),
    (
        "OpenAI-compatible Chat Completions",
        model("openai-compatible"),
        replace(direct, files_outside_tool_results=True, provider="openai-compatible"),
        None,
    ),
    (
        "a Gateway OpenAI model reached through a namespaced provider",
        model("gateway.language-model", "openai/test-model"),
        replace(direct, gateway=True, native_compaction=openai, provider="openai"),
        None,
    ),
    ("the ChatGPT subscription", model("codex.responses"), replace(direct, provider="codex"), None),
    ("a provider-less test double", object(), replace(direct, provider=""), None),
    (
        "an opaque Bedrock inference profile declared as Anthropic",
        model("amazon-bedrock", "arn:aws:bedrock:us-east-1:123:application-inference-profile/abc"),
        replace(
            direct,
            anthropic_cache=five_minutes,
            provider="amazon-bedrock",
            rejects_assistant_final_prompt=True,
        ),
        {"anthropic": {}},
    ),
    (
        "direct Anthropic with a 1-hour cache",
        model("anthropic.messages"),
        replace(
            direct,
            anthropic_cache=one_hour,
            provider="anthropic",
            rejects_assistant_final_prompt=True,
        ),
        {"anthropic": {"ttl": "1h"}},
    ),
    (
        "a Gateway Anthropic model with a 1-hour cache, which takes eve's own breakpoints",
        "anthropic/test-model",
        replace(
            direct,
            anthropic_cache=one_hour,
            gateway=True,
            provider="anthropic",
            rejects_assistant_final_prompt=True,
        ),
        {"anthropic": {"ttl": "1h"}},
    ),
    (
        "a Gateway Anthropic model with the default 5-minute cache, "
        "which stays on automatic caching",
        "anthropic/test-model",
        replace(direct, gateway=True, provider="anthropic", rejects_assistant_final_prompt=True),
        {"anthropic": {}},
    ),
    (
        "an ai-python OpenAI model id",
        "openai:test-model",
        replace(direct, native_compaction=openai, provider="openai"),
        None,
    ),
    (
        "an ai-python Anthropic model id",
        "anthropic:test-model",
        replace(
            direct,
            anthropic_cache=five_minutes,
            provider="anthropic",
            rejects_assistant_final_prompt=True,
        ),
        None,
    ),
]


@pytest.mark.parametrize(
    ("name", "input", "expected", "prompt_cache"), CASES, ids=[c[0] for c in CASES]
)
def test_describes(name: str, input: Any, expected: ModelProfile, prompt_cache: Any) -> None:
    assert resolve_model_profile(input, prompt_cache) == expected


def test_describes_a_gateway_instance_used_by_local_auth() -> None:
    pytest.skip("eve-python does not create Vercel AI Gateway models (createGateway).")


def test_describes_gemini_models_older_than_gemini_3() -> None:
    pytest.skip(
        "The three pre-Gemini-3 cases are keyed on model identifiers, which the project keeps "
        "out of its code."
    )
