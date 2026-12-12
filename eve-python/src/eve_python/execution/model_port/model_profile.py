"""Per-model request quirks.

Port of ``execution/model-port/model-profile.ts`` (upstream-eve/packages/eve/src).

A model is an ai-python ``ModelLike`` (an ``id`` and a ``provider`` with a ``name``) or a string.
eve treats a string as an AI Gateway id (``vendor/model``); here a string with a colon is an
ai-python ``provider:model`` id and is profiled as that provider, and any other string keeps
eve's gateway profile (eve-python does not call the gateway; see ``ai_python.py``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from eve_python.execution.compaction.openai import (
    OPENAI_NATIVE_COMPACTION,
    openai_unreadable_warning,
    supports_openai_compaction,
    without_openai_compaction,
)


@dataclass(frozen=True)
class AnthropicCache:
    ttl: str


@dataclass(frozen=True)
class ModelProfile:
    gateway: bool
    provider: str
    anthropic_cache: AnthropicCache | None
    files_outside_tool_results: bool
    google_search_drops_tools: bool
    native_compaction: Any
    rejects_assistant_final_prompt: bool


def _provider_name(model: Any) -> Any:
    provider = getattr(model, "provider", None)
    if isinstance(provider, str):
        return provider
    return getattr(provider, "name", None)


def _model_id(model: Any) -> Any:
    model_id = getattr(model, "id", None)
    return model_id if isinstance(model_id, str) else getattr(model, "modelId", None)


def model_identity(model: Any) -> dict[str, str]:
    if isinstance(model, str):
        if ":" in model:
            provider, _, model_id = model.partition(":")
            return {"provider": provider, "modelId": model_id}
        return {"provider": "gateway", "modelId": model}
    return {"provider": _provider_name(model), "modelId": _model_id(model)}


def resolve_model_profile(
    model: Any, prompt_cache: Mapping[str, Any] | None = None
) -> ModelProfile:
    identity = model_identity(model)
    provider = (
        "gateway"
        if identity["provider"] == "gateway"
        else _lower_case_or_empty(identity["provider"])
    )
    model_id = (
        identity["modelId"] if provider == "gateway" else _lower_case_or_empty(identity["modelId"])
    )
    top_level_provider = provider.split(".")[0]
    anthropic_options = (prompt_cache or {}).get("anthropic")
    if top_level_provider == "gateway":
        vendor = model_id.split("/")[0]
        one_hour = vendor == "anthropic" and (anthropic_options or {}).get("ttl") == "1h"
        return ModelProfile(
            anthropic_cache=AnthropicCache("1h") if one_hour else None,
            files_outside_tool_results=False,
            gateway=True,
            google_search_drops_tools=bool(_PRE_GEMINI_3_MODEL.search(model_id)),
            native_compaction=native_compaction_for({"modelId": model_id, "provider": provider}),
            provider=vendor,
            rejects_assistant_final_prompt=vendor == "anthropic",
        )
    anthropic = (
        anthropic_options is not None
        or "anthropic" in provider
        or ("bedrock" in provider and "anthropic" in model_id)
    )
    return ModelProfile(
        anthropic_cache=AnthropicCache((anthropic_options or {}).get("ttl") or "5m")
        if anthropic
        else None,
        files_outside_tool_results=provider.endswith(".chat") or "openai-compatible" in provider,
        gateway=False,
        google_search_drops_tools=bool(_PRE_GEMINI_3_MODEL.search(model_id)),
        native_compaction=native_compaction_for({"modelId": model_id, "provider": provider}),
        provider=top_level_provider,
        rejects_assistant_final_prompt=anthropic,
    )


def prepare_native_compaction_request(
    profile: ModelProfile,
    *,
    messages: Sequence[Mapping[str, Any]],
    provider_options: Mapping[str, Any] | None,
) -> dict[str, Any]:
    if profile.native_compaction is None:
        return {
            "messages": without_openai_compaction(messages),
            "providerOptions": provider_options,
        }
    return profile.native_compaction.prepare(  # type: ignore[no-any-return]
        gateway=profile.gateway, messages=messages, provider_options=provider_options
    )


def unreadable_compaction_warning(
    profile: ModelProfile, messages: Sequence[Mapping[str, Any]], model: Mapping[str, str]
) -> str | None:
    return openai_unreadable_warning(messages, model) if profile.native_compaction is None else None


def native_compaction_for(model: Mapping[str, str]) -> Any:
    return OPENAI_NATIVE_COMPACTION if supports_openai_compaction(model) else None


# Provider family patterns are behavior eve keys on, kept verbatim from upstream.
_PRE_GEMINI_3_MODEL = re.compile(
    r"(^|/)gemini-(?:[12](?:[.-]|$)|pro(?:-vision)?$|robotics-er-1\.5(?:[.-]|$))", re.IGNORECASE
)


def _lower_case_or_empty(value: object) -> str:
    return value.lower() if isinstance(value, str) else ""
