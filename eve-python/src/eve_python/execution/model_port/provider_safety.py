"""Per-call provider options: safety identifiers, cache keys, gateway session and tags.

Port of ``execution/model-port/provider-safety.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.context.conversation_identity import resolve_conversation_id
from eve_python.execution.invocation.metadata import invocation_owner_key
from eve_python.execution.model_port.model_profile import ModelProfile
from eve_python.execution.model_port.prompt_cache import omit_prompt_caching
from eve_python.shared.guards import is_object
from eve_python.shared.missing import MISSING
from eve_python.shared.objects import merge_objects
from eve_python.shared.sha256 import sha256_base64_url

MAX_GATEWAY_TAGS = 10


def merge_provider_safety_identifier(
    provider: str,
    provider_options: Mapping[str, Any] | None,
    auth: Mapping[str, Any] | None,
) -> Any:
    if auth is None:
        return provider_options
    owner_key = invocation_owner_key(auth)
    defaults: dict[str, Any] | None = (
        {"openai": {"safetyIdentifier": owner_key}}
        if provider == "openai"
        else {"anthropic": {"metadata": {"userId": owner_key}}}
        if provider == "anthropic"
        else None
    )
    return provider_options if defaults is None else merge_objects(defaults, provider_options)


def resolve_call_provider_options(
    *,
    auth: Mapping[str, Any] | None,
    profile: ModelProfile,
    provider_options: Mapping[str, Any] | None,
    session: Mapping[str, Any],
    agent_tag: str | None = None,
    overrides: Mapping[str, Mapping[str, Any]] | None = None,
    prompt_cache: str | None = None,
) -> Any:
    no_cache = prompt_cache == "none"
    base_options = omit_prompt_caching(provider_options) if no_cache else provider_options
    options_ = merge_provider_safety_identifier(profile.provider, base_options, auth)
    if profile.gateway:
        root = session.get("rootSessionId")
        with_session = _merge_gateway_session_id(
            options_,
            resolve_conversation_id(root if root is not None else session["sessionId"]),
            no_cache,
        )
    elif not no_cache and profile.provider in _PROMPT_CACHE_KEY_PROVIDERS:
        with_session = _merge_openai_prompt_cache_key(options_, session["sessionId"])
    else:
        with_session = options_
    options = with_session
    if overrides is not None:
        base = {**(with_session or {})}
        options = {
            **base,
            **{
                provider: {**(base.get(provider) or {}), **override}
                for provider, override in overrides.items()
            },
        }
    if not profile.gateway or agent_tag is None:
        return options
    gateway = (options or {}).get("gateway")
    tags = gateway.get("tags") if isinstance(gateway, Mapping) else MISSING
    tag_list: list[Any] = list(tags) if isinstance(tags, list) else []
    if len(tag_list) >= MAX_GATEWAY_TAGS or agent_tag in tag_list:
        return options
    return {**(options or {}), "gateway": {**(gateway or {}), "tags": [*tag_list, agent_tag]}}


_PROMPT_CACHE_KEY_PROVIDERS = frozenset({"openai", "codex"})


def _merge_openai_prompt_cache_key(
    provider_options: Mapping[str, Any] | None, session_id: str
) -> dict[str, Any]:
    return merge_objects(
        {"openai": {"promptCacheKey": sha256_base64_url(session_id)}}, provider_options
    )


def _merge_gateway_session_id(
    provider_options: Mapping[str, Any] | None,
    conversation_id: str,
    disable_affinity: bool,
) -> Any:
    gateway = (provider_options or {}).get("gateway")
    gateway_options = gateway if is_object(gateway) else None
    session_id = (gateway_options or {}).get("sessionId")
    has_session_id = isinstance(session_id, str) and len(session_id.strip()) > 0
    if has_session_id and (
        not disable_affinity or (gateway_options or {}).get("sessionAffinity") is False
    ):
        return provider_options
    return {
        **(provider_options or {}),
        "gateway": {
            **(gateway_options or {}),
            **({} if has_session_id else {"sessionId": conversation_id}),
            **({"sessionAffinity": False} if disable_affinity else {}),
        },
    }
