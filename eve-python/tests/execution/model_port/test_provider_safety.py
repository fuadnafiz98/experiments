"""Port of ``execution/model-port/provider-safety.test.ts``."""

import json
import re
from dataclasses import replace
from typing import Any

from eve_python.execution.invocation.metadata import invocation_owner_key
from eve_python.execution.model_port.call.model import (
    build_gateway_attribution_headers,
    gateway_agent_tag,
)
from eve_python.execution.model_port.model_profile import ModelProfile
from eve_python.execution.model_port.provider_safety import (
    merge_provider_safety_identifier,
    resolve_call_provider_options,
)

auth: dict[str, Any] = {
    "attributes": {"email": "user@example.com"},
    "authenticator": "oidc",
    "issuer": "https://issuer.example.com",
    "principalId": "user_123",
    "principalType": "user",
    "subject": "subject_123",
}


def test_preserves_an_authored_openai_safety_identifier() -> None:
    provider_options = {
        "gateway": {"caching": "auto"},
        "openai": {"safetyIdentifier": "authored", "store": False},
    }
    assert merge_provider_safety_identifier("openai", provider_options, auth) == provider_options


def test_treats_an_authored_openai_null_as_explicit() -> None:
    provider_options = {"openai": {"safetyIdentifier": None}}
    assert merge_provider_safety_identifier("openai", provider_options, auth) == provider_options


def test_sets_the_openai_safety_identifier_while_preserving_other_options() -> None:
    result = merge_provider_safety_identifier(
        "openai", {"gateway": {"caching": "auto"}, "openai": {"store": False}}, auth
    )
    assert result == {
        "gateway": {"caching": "auto"},
        "openai": {"safetyIdentifier": invocation_owner_key(auth), "store": False},
    }
    assert auth["principalId"] not in json.dumps(result)


def test_preserves_an_authored_anthropic_user_id() -> None:
    provider_options = {
        "anthropic": {"metadata": {"userId": "authored"}, "thinking": {"type": "adaptive"}}
    }
    assert merge_provider_safety_identifier("anthropic", provider_options, auth) == provider_options


def test_sets_the_anthropic_user_id_while_preserving_other_options() -> None:
    result = merge_provider_safety_identifier(
        "anthropic",
        {"gateway": {"caching": "auto"}, "anthropic": {"thinking": {"type": "adaptive"}}},
        auth,
    )
    assert result == {
        "gateway": {"caching": "auto"},
        "anthropic": {
            "metadata": {"userId": invocation_owner_key(auth)},
            "thinking": {"type": "adaptive"},
        },
    }
    assert auth["principalId"] not in json.dumps(result)


def test_does_not_add_a_safety_identifier_for_another_provider() -> None:
    provider_options = {"google": {"structuredOutputs": True}}
    assert merge_provider_safety_identifier("google", provider_options, auth) is provider_options


def test_does_not_add_a_safety_identifier_without_an_active_caller() -> None:
    provider_options = {"anthropic": {"thinking": {"type": "adaptive"}}}
    assert merge_provider_safety_identifier("anthropic", provider_options, None) is provider_options


openai = ModelProfile(
    anthropic_cache=None,
    files_outside_tool_results=False,
    gateway=False,
    google_search_drops_tools=False,
    native_compaction=None,
    provider="openai",
    rejects_assistant_final_prompt=False,
)


def resolve(
    profile: ModelProfile,
    provider_options: Any = None,
    session_id: str = "session-1",
    *,
    auth: Any = None,
    prompt_cache: str | None = None,
) -> Any:
    return resolve_call_provider_options(
        auth=auth,
        profile=profile,
        prompt_cache=prompt_cache,
        provider_options=provider_options,
        session={"rootSessionId": "conversation-1", "sessionId": session_id},
    )


def test_keys_a_direct_openai_calls_prompt_cache_to_its_session() -> None:
    key = resolve(openai)["openai"]["promptCacheKey"]
    assert re.fullmatch(r"[\w-]{43}", key)
    assert resolve(openai) == {"openai": {"promptCacheKey": key}}
    assert resolve(replace(openai, provider="codex")) == {"openai": {"promptCacheKey": key}}
    assert resolve(openai, None, "session-2") != {"openai": {"promptCacheKey": key}}


def test_preserves_an_authored_openai_prompt_cache_key() -> None:
    provider_options = {"openai": {"promptCacheKey": "authored", "store": False}}
    assert resolve(openai, provider_options) == provider_options


def test_leaves_gateway_and_other_providers_to_their_own_cache_routing() -> None:
    assert resolve(replace(openai, gateway=True)) == {"gateway": {"sessionId": "conversation-1"}}
    assert resolve(replace(openai, provider="anthropic")) is None


def test_omits_openai_cache_keys_and_inherited_retention_options_when_prompt_cache_is_none() -> (
    None
):
    assert resolve(openai, None, "session-1", prompt_cache="none") is None
    assert (
        resolve(replace(openai, provider="codex"), None, "session-1", prompt_cache="none") is None
    )
    assert resolve(
        openai,
        {
            "openai": {
                "promptCacheKey": "authored",
                "promptCacheOptions": {"mode": "explicit", "ttl": "30m"},
                "promptCacheRetention": "24h",
                "store": False,
            }
        },
        "session-1",
        auth=auth,
        prompt_cache="none",
    ) == {"openai": {"safetyIdentifier": invocation_owner_key(auth), "store": False}}


def test_keeps_gateway_session_id_while_disabling_session_affinity_when_prompt_cache_is_none() -> (
    None
):
    gateway_anthropic = replace(openai, gateway=True, provider="anthropic")
    assert resolve(gateway_anthropic, None, "session-1", prompt_cache="none") == {
        "gateway": {"sessionAffinity": False, "sessionId": "conversation-1"}
    }
    assert resolve(
        gateway_anthropic,
        {
            "anthropic": {
                "cacheControl": {"type": "ephemeral", "ttl": "1h"},
                "thinking": {"type": "adaptive"},
            },
            "gateway": {
                "cacheAnchorMessageIndex": 0,
                "caching": "auto",
                "order": ["anthropic"],
                "sessionAffinity": True,
                "sessionId": "authored-session",
            },
        },
        "session-1",
        auth=auth,
        prompt_cache="none",
    ) == {
        "anthropic": {
            "metadata": {"userId": invocation_owner_key(auth)},
            "thinking": {"type": "adaptive"},
        },
        "gateway": {
            "order": ["anthropic"],
            "sessionAffinity": False,
            "sessionId": "authored-session",
        },
    }
    already_disabled = {
        "gateway": {"caching": False, "sessionAffinity": False, "sessionId": "authored-session"}
    }
    assert (
        resolve(gateway_anthropic, already_disabled, "session-1", prompt_cache="none")
        is already_disabled
    )


def test_adds_the_agent_tag_to_gateway_calls_after_authored_tags_once_within_the_limit() -> None:
    gateway = replace(openai, gateway=True)

    def tagged(provider_options: Any = None) -> Any:
        return resolve_call_provider_options(
            agent_tag="agent:support",
            auth=None,
            profile=gateway,
            provider_options=provider_options,
            session={"sessionId": "session-1"},
        )

    full = [f"team:{index}" for index in range(10)]
    assert tagged() == {"gateway": {"tags": ["agent:support"], "sessionId": "session-1"}}
    assert tagged({"gateway": {"tags": ["team:billing"]}}) == {
        "gateway": {"tags": ["team:billing", "agent:support"], "sessionId": "session-1"}
    }
    assert tagged({"gateway": {"tags": ["agent:support"]}}) == {
        "gateway": {"tags": ["agent:support"], "sessionId": "session-1"}
    }
    assert tagged({"gateway": {"tags": full}}) == {
        "gateway": {"tags": full, "sessionId": "session-1"}
    }
    assert "gateway" not in (
        resolve_call_provider_options(
            agent_tag="agent:support",
            auth=None,
            profile=openai,
            provider_options=None,
            session={"sessionId": "session-1"},
        )
        or {}
    )


def test_names_the_agent_tag_after_the_runtime_agent_only_when_opted_in_and_within_64_chars() -> (
    None
):
    identity = {"agentId": "support-id", "agentName": "support", "eveVersion": "0.0.0"}

    def headers(agent_name: str | None) -> Any:
        return build_gateway_attribution_headers(
            replace(openai, gateway=True), {**identity, "agentName": agent_name}
        )

    assert gateway_agent_tag(True, headers(identity["agentName"])) == "agent:support"
    assert gateway_agent_tag(True, headers(None)) == "agent:support-id"
    assert gateway_agent_tag(None, headers(identity["agentName"])) is None
    assert gateway_agent_tag(True, headers("a" * 59)) is None
