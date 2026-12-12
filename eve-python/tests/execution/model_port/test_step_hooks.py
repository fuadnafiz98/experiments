"""Port of ``execution/model-port/step-hooks.test.ts`` (it tests ``prepareStepRequest``)."""

from dataclasses import dataclass
from typing import Any

from eve_python.context.container import ContextContainer, context_storage
from eve_python.context.keys import ConversationIdKey
from eve_python.execution.model_port.call.request import prepare_step_request
from eve_python.execution.model_port.model_profile import resolve_model_profile
from eve_python.testing.matchers import any_of


@dataclass(frozen=True)
class _Provider:
    name: str


@dataclass(frozen=True)
class _Model:
    id: str
    provider: _Provider


def mock(provider: str, model_id: str) -> _Model:
    return _Model(id=model_id, provider=_Provider(provider))


def create_session() -> dict[str, Any]:
    return {
        "compaction": {},
        "continuationToken": "http:test",
        "history": [],
        "sessionId": "session-test",
    }


async def test_sends_the_trace_conversation_id_to_gateway_without_changing_direct_provider_options() -> (
    None
):
    session = {**create_session(), "rootSessionId": "root-session"}
    provider_options = {"gateway": {"order": ["bedrock"]}, "openai": {"store": False}}
    context = ContextContainer()
    context.set(ConversationIdKey, "forwarded-conversation")

    def prepare(model: Any) -> dict[str, Any]:
        return prepare_step_request(
            messages=[],
            profile=resolve_model_profile(model),
            provider_options=provider_options,
            session=session,
        )

    async def run() -> None:
        expected_gateway = {
            "gateway": {
                "cacheAnchorMessageIndex": 0,
                "caching": "auto",
                "order": ["bedrock"],
                "sessionId": "forwarded-conversation",
            },
            "openai": {"store": False},
        }
        assert prepare("anthropic/test-model")["providerOptions"] == expected_gateway
        assert (
            prepare(mock("gateway.language-model", "anthropic/test-model"))["providerOptions"]
            == expected_gateway
        )
        assert prepare(mock("anthropic.messages", "test-model"))["providerOptions"] == {
            "gateway": {"order": ["bedrock"]},
            "openai": {"store": False},
        }

    await context_storage.run(context, run)


def test_preserves_an_authored_gateway_session_id() -> None:
    prepared = prepare_step_request(
        messages=[],
        profile=resolve_model_profile("anthropic/test-model"),
        provider_options={"gateway": {"sessionId": "authored-session"}},
        session=create_session(),
    )
    assert prepared["providerOptions"] == {
        "gateway": {
            "cacheAnchorMessageIndex": 0,
            "caching": "auto",
            "sessionId": "authored-session",
        }
    }


def test_gives_a_gateway_anthropic_model_a_1_hour_cache_on_every_breakpoint() -> None:
    prepared = prepare_step_request(
        messages=[
            {"content": "a", "role": "user"},
            {"content": "b", "role": "assistant"},
            {"content": "c", "role": "user"},
        ],
        profile=resolve_model_profile("anthropic/test-model", {"anthropic": {"ttl": "1h"}}),
        provider_options={"gateway": {"order": ["anthropic"]}},
        session=create_session(),
    )
    assert prepared["providerOptions"] == {
        "gateway": {"order": ["anthropic"], "sessionId": "session-test"}
    }
    one_hour = {
        "anthropic": {"cacheControl": {"ttl": "1h", "type": "ephemeral"}},
        "bedrock": {"cachePoint": {"ttl": "1h", "type": "default"}},
    }
    assert [message.get("providerOptions") for message in prepared["messages"]] == [
        None,
        one_hour,
        one_hour,
    ]


def test_removes_an_authored_automatic_caching_option_from_a_gateway_model_with_a_1_hour_cache() -> (
    None
):
    prepared = prepare_step_request(
        messages=[{"content": "a", "role": "user"}],
        profile=resolve_model_profile("anthropic/test-model", {"anthropic": {"ttl": "1h"}}),
        provider_options={"gateway": {"caching": "auto", "order": ["anthropic"]}},
        session=create_session(),
    )
    assert prepared["providerOptions"] == {
        "gateway": {"order": ["anthropic"], "sessionId": "session-test"}
    }


def test_marks_an_opaque_bedrock_profile_with_the_authored_anthropic_cache_ttl() -> None:
    model = mock(
        "amazon-bedrock", "arn:aws:bedrock:us-east-1:123456789012:application-inference-profile/abc"
    )
    prepared = prepare_step_request(
        messages=[{"content": "c", "role": "user"}],
        profile=resolve_model_profile(model, {"anthropic": {"ttl": "1h"}}),
        session=create_session(),
    )
    assert prepared["messages"][0]["providerOptions"] == {
        "anthropic": {"cacheControl": {"type": "ephemeral", "ttl": "1h"}},
        "bedrock": {"cachePoint": {"type": "default", "ttl": "1h"}},
    }


def test_gives_a_direct_openai_model_only_a_prompt_cache_key() -> None:
    prepared = prepare_step_request(
        messages=[{"content": "hi", "role": "user"}],
        profile=resolve_model_profile(mock("openai.chat", "test-model")),
        session=create_session(),
    )
    assert prepared["providerOptions"] == {"openai": {"promptCacheKey": any_of(str)}}
    assert prepared["messages"][0].get("providerOptions") is None
