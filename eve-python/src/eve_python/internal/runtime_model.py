"""Runtime model values: ai-python models, model ids and defined models.

Port of ``internal/runtime-model.ts`` (upstream-eve/packages/eve/src). eve's language model is an
AI SDK ``LanguageModel``; here it is an ai-python ``ModelLike`` (``id`` and ``provider.name``) or
a ``"provider:model"`` string that ``ai.get_model`` resolves.
"""

from __future__ import annotations

import re
from typing import Any

from eve_python.models.definition import is_defined_model

EXPLICIT_REASONING_LEVELS = ("none", "minimal", "low", "medium", "high", "xhigh")


def format_language_model_gateway_id(model: Any) -> str:
    if isinstance(model, str):
        return model
    if is_defined_model(model):
        return model["id"]  # type: ignore[no-any-return]
    provider_value = model.provider
    provider_name = provider_value if isinstance(provider_value, str) else provider_value.name
    provider = provider_name.split(".")[0]
    model_id = getattr(model, "id", None)
    if not isinstance(model_id, str):
        model_id = model.modelId
    # eve normalizes one provider's dated ids to its gateway form; kept from upstream.
    model_id = re.sub(r"^(claude-[a-z]+-\d+)-(\d+)$", r"\1.\2", model_id)
    return f"{provider}/{model_id}"


def is_runtime_language_model(value: object) -> bool:
    if value is None or isinstance(value, (str, dict)):
        return False
    provider = getattr(value, "provider", None)
    model_id = getattr(value, "id", None)
    return (
        isinstance(model_id, str)
        and provider is not None
        and isinstance(getattr(provider, "name", None), str)
        and callable(getattr(provider, "stream", None))
    )


def to_ai_sdk_language_model(model: Any) -> Any:
    return model


def is_agent_reasoning_definition(value: object) -> bool:
    return isinstance(value, str) and (
        value == "provider-default" or value in EXPLICIT_REASONING_LEVELS
    )
