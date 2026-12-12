"""Prompt cache markers and options.

Port of ``execution/model-port/prompt-cache.ts`` (upstream-eve/packages/eve/src). Messages and
tools are AI SDK JSON shapes (``providerOptions`` on messages and tools); ``ai_python.py`` maps
what ai-python can carry.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import Any

from eve_python.execution.model_port.model_profile import AnthropicCache
from eve_python.shared.guards import is_object

ANTHROPIC_CACHE_MARKERS: Mapping[str, Mapping[str, Any]] = MappingProxyType(
    {
        "5m": {
            "anthropic": {"cacheControl": {"type": "ephemeral"}},
            "bedrock": {"cachePoint": {"type": "default"}},
        },
        "1h": {
            "anthropic": {"cacheControl": {"type": "ephemeral", "ttl": "1h"}},
            "bedrock": {"cachePoint": {"type": "default", "ttl": "1h"}},
        },
    }
)


def _markers(cache: AnthropicCache) -> dict[str, Any]:
    return {key: _copy(value) for key, value in ANTHROPIC_CACHE_MARKERS[cache.ttl].items()}


def _copy(value: Any) -> Any:
    return {k: _copy(v) for k, v in value.items()} if isinstance(value, Mapping) else value


def merge_gateway_auto_caching(base: Mapping[str, Any] | None, provider: str) -> dict[str, Any]:
    raw = (base or {}).get("gateway")
    base_gateway = raw if isinstance(raw, Mapping) else None
    caching = (base_gateway or {}).get("caching", "auto")
    if caching is None:
        caching = "auto"
    merged_gateway: dict[str, Any] = {**(base_gateway or {}), "caching": caching}
    if caching == "auto" and provider == "anthropic":
        anchor = (base_gateway or {}).get("cacheAnchorMessageIndex")
        merged_gateway["cacheAnchorMessageIndex"] = 0 if anchor is None else anchor
    return {**(base or {}), "gateway": merged_gateway}


def omit_gateway_auto_caching(provider_options: Mapping[str, Any]) -> dict[str, Any]:
    gateway = provider_options.get("gateway")
    if not is_object(gateway):
        return {**provider_options}
    rest = {k: v for k, v in gateway.items() if k != "caching"}
    return {**provider_options, "gateway": rest if gateway.get("caching") == "auto" else gateway}


_OPENAI_CACHE_OPTION_KEYS = frozenset(
    {"promptCacheKey", "promptCacheOptions", "promptCacheRetention"}
)
_VERTEX_CACHE_OPTION_KEYS = frozenset({"cacheControl", "cache_control", "cachedContent"})
_PROMPT_CACHE_OPTION_KEYS: Mapping[str, frozenset[str]] = MappingProxyType(
    {
        "anthropic": frozenset({"cacheControl", "cache_control"}),
        "azure": _OPENAI_CACHE_OPTION_KEYS,
        "bedrock": frozenset({"cachePoint"}),
        "gateway": frozenset({"cacheAnchorMessageIndex", "cacheTtl", "cache_ttl"}),
        "google": frozenset({"cachedContent"}),
        "googleVertex": _VERTEX_CACHE_OPTION_KEYS,
        "openai": _OPENAI_CACHE_OPTION_KEYS,
        "vertex": _VERTEX_CACHE_OPTION_KEYS,
    }
)


def omit_prompt_caching(provider_options: Mapping[str, Any] | None) -> Any:
    if provider_options is None:
        return None
    changed = False
    result: dict[str, Any] = {}
    for namespace, value in provider_options.items():
        keys = _PROMPT_CACHE_OPTION_KEYS.get(namespace)
        if keys is None or not is_object(value):
            result[namespace] = value
            continue
        kept = {
            key: entry
            for key, entry in value.items()
            if key not in keys
            and not (namespace == "gateway" and key == "caching" and entry == "auto")
        }
        if len(kept) == len(value):
            result[namespace] = value
            continue
        changed = True
        if len(kept) > 0:
            result[namespace] = kept
    if not changed:
        return provider_options
    return None if len(result) == 0 else result


def apply_last_tool_cache_breakpoint(
    tools: Mapping[str, Any], cache: AnthropicCache
) -> Mapping[str, Any]:
    entries = list(tools.items())
    if len(entries) == 0:
        return tools
    target_index = -1
    for i in range(len(entries) - 1, -1, -1):
        tool = entries[i][1]
        if (tool or {}).get("type") != "provider":
            target_index = i
            break
    if target_index == -1:
        return tools
    result: dict[str, Any] = {}
    for i, (name, tool) in enumerate(entries):
        if i == target_index:
            existing = tool.get("providerOptions")
            result[name] = {
                **tool,
                "providerOptions": {
                    **(existing if isinstance(existing, Mapping) else {}),
                    **_markers(cache),
                },
            }
        else:
            result[name] = tool
    return result


def apply_system_cache_breakpoint(
    instructions: Sequence[Mapping[str, Any]], cache: AnthropicCache
) -> list[Mapping[str, Any]]:
    if len(instructions) == 0:
        return list(instructions)
    result = list(instructions)
    last = result[-1]
    result[-1] = {
        **last,
        "providerOptions": {**(last.get("providerOptions") or {}), **_markers(cache)},
    }
    return result


def apply_conversation_cache_control(
    messages: Sequence[Mapping[str, Any]], cache: AnthropicCache
) -> list[Mapping[str, Any]]:
    if len(messages) == 0:
        return list(messages)
    out = list(messages)

    def mark(index: int) -> None:
        message = out[index]
        out[index] = {
            **message,
            "providerOptions": {**(message.get("providerOptions") or {}), **_markers(cache)},
        }

    last_cacheable = -1
    for i in range(len(out) - 1, -1, -1):
        if not _is_non_cacheable_assistant_message(out[i]):
            last_cacheable = i
            break
    if last_cacheable == -1:
        return out
    mark(last_cacheable)
    for i in range(last_cacheable - 1, -1, -1):
        candidate = out[i]
        if candidate.get("role") == "assistant" and not _is_non_cacheable_assistant_message(
            candidate
        ):
            mark(i)
            break
    return out


def _is_non_cacheable_assistant_message(message: Mapping[str, Any]) -> bool:
    if message.get("role") != "assistant":
        return False
    content = message.get("content")
    if not isinstance(content, list) or len(content) == 0:
        return False
    return all(
        part.get("type") == "reasoning"
        or (part.get("type") == "text" and len(part.get("text", "")) == 0)
        for part in content
    )
