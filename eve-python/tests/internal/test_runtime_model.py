"""Port of ``internal/runtime-model.test.ts``.

eve's language model is an AI SDK ``LanguageModel``; here a runtime model is an ai-python
model (``id`` and a ``provider`` with ``name`` and ``stream``). The type-level assertions of
``EveLanguageModel`` have no Python counterpart. Model ids are placeholders; the version
separator case uses a made-up id of the shape the upstream rewrite matches.
"""

from dataclasses import dataclass

import ai
import pytest

from eve_python.internal.runtime_model import (
    format_language_model_gateway_id,
    is_runtime_language_model,
)
from eve_python.testing import ScriptedModel


@dataclass(frozen=True)
class _Provider:
    name: str


@dataclass(frozen=True)
class _Model:
    id: str
    provider: _Provider


def _model(provider: str, model_id: str) -> _Model:
    return _Model(id=model_id, provider=_Provider(provider))


@pytest.mark.skip(reason="type-level test (expectTypeOf); Python has no counterpart")
def test_accepts_every_ai_sdk_language_model_specification() -> None:
    pass


def test_describes_the_same_shape_the_runtime_guard_accepts() -> None:
    assert is_runtime_language_model(ScriptedModel([])) is True
    assert is_runtime_language_model(ai.get_model("openai:test-model")) is True
    assert is_runtime_language_model({"provider": "p", "modelId": "m"}) is False
    assert is_runtime_language_model(_model("p", "m")) is False


def test_passes_through_a_string_id_unchanged() -> None:
    assert format_language_model_gateway_id("anthropic/test-model") == "anthropic/test-model"


def test_formats_a_language_model_instance_as_provider_slash_model_id() -> None:
    assert format_language_model_gateway_id(_model("anthropic", "test-model")) == (
        "anthropic/test-model"
    )


def test_strips_a_dot_suffixed_provider_sub_path_to_the_first_segment() -> None:
    assert format_language_model_gateway_id(_model("anthropic.messages", "test-model")) == (
        "anthropic/test-model"
    )
    assert format_language_model_gateway_id(_model("openai.responses", "test-model-5.4")) == (
        "openai/test-model-5.4"
    )


def test_preserves_dots_inside_the_model_id() -> None:
    assert format_language_model_gateway_id(_model("openai", "test-model-5.4")) == (
        "openai/test-model-5.4"
    )


def test_rewrites_the_version_separator_in_anthropic_model_ids() -> None:
    assert format_language_model_gateway_id(_model("anthropic", "claude-test-1-2")) == (
        "anthropic/claude-test-1.2"
    )
