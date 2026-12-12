"""Port of ``execution/model-port/call/errors.test.ts``.

The AI SDK error classes (``APICallError``, ``TypeValidationError``, ``StreamProviderError``)
are plain exceptions carrying the same name and fields. Model slugs in the fixtures are
placeholders.
"""

import json
from collections.abc import Iterator
from typing import Any

import pytest

from eve_python.execution.model_port.call.errors import (
    ContentFilteredModelResponseError,
    EmptyModelResponseError,
    ModelStreamStalledError,
    classify_model_call_error,
    describe_model_call_error,
    extract_model_call_error_details,
    extract_unsupported_provider_tool_types,
    extract_upstream_rejection_message,
    is_image_rejection_error,
    is_no_output_generated_error,
    normalize_model_stream_error,
)
from eve_python.execution.model_port.call.failure import model_call_error_info
from eve_python.execution.model_port.semantic_errors import (
    register_semantic_error_rules,
    summarize_known_error,
)
from eve_python.execution.model_port.semantic_errors.rules.gateway import GATEWAY_RULES
from eve_python.execution.model_port.semantic_errors.rules.sandbox import SANDBOX_RULES
from eve_python.execution.model_port.semantic_errors.rules.workflow import WORKFLOW_RULES
from eve_python.harness.turn_cancellation import TurnCancelledError
from eve_python.testing.matchers import match_object


@pytest.fixture(autouse=True)
def eve_host_rules() -> Iterator[None]:
    """eve's test imports ``runtime/register-eve-host``, which registers these rules."""
    unregister = register_semantic_error_rules([*GATEWAY_RULES, *WORKFLOW_RULES, *SANDBOX_RULES])
    yield
    unregister()


class _Error(Exception):
    def __init__(
        self, message: str, *, cause: Any = None, name: str = "Error", **fields: Any
    ) -> None:
        super().__init__(message)
        self.message = message
        self.name = name
        self.cause = cause
        if isinstance(cause, BaseException):
            self.__cause__ = cause
        for key, value in fields.items():
            setattr(self, key, value)


def api_call_error(
    *,
    message: str,
    url: str = "https://api.example.com/v1",
    request_body_values: Any = None,
    status_code: int | None = None,
    response_body: str | None = None,
    data: Any = None,
    is_retryable: bool | None = None,
) -> _Error:
    """The AI SDK's ``APICallError`` (retryable by default for 408/409/429/5xx)."""
    return _Error(
        message,
        name="AI_APICallError",
        url=url,
        requestBodyValues=request_body_values or {},
        statusCode=status_code,
        responseBody=response_body,
        data=data,
        isRetryable=is_retryable
        if is_retryable is not None
        else status_code is not None and (status_code in (408, 409, 429) or status_code >= 500),
    )


def type_validation_error(*, cause: Any, value: Any) -> _Error:
    return _Error(
        f"Type validation failed: Value: {json.dumps(value)}.\nError message: {cause}",
        name="AI_TypeValidationError",
        cause=cause,
        value=value,
    )


def stream_provider_error(*, message: str, code: str | None = None) -> _Error:
    return _Error(
        message, name="AI_StreamProviderError", **({} if code is None else {"code": code})
    )


cyber_policy_body = {
    "code": "cyber_policy",
    "message": "This content was flagged for possible cybersecurity risk.",
    "type": "invalid_request",
}


def no_output_generated_error() -> _Error:
    return _Error(
        "No output generated. The model stream ended without a finish chunk.",
        name="AI_NoOutputGeneratedError",
    )


def gateway_auth_error(message: str) -> _Error:
    return _Error(message, name="GatewayAuthenticationError")


def gateway_model_call_error(
    *,
    gateway_name: str | None = None,
    gateway_type: str | None = None,
    status_code: int | None = None,
    upstream_message: str | None = None,
    upstream_status_code: int | None = None,
    upstream_type: str | None = None,
) -> _Error:
    message = upstream_message if upstream_message is not None else "Bad Request"
    error_body = {"message": message, **({} if upstream_type is None else {"type": upstream_type})}
    response_body = json.dumps({"error": error_body, "generationId": "gen_test"})
    upstream = _Error(
        "[object Object]",
        data={"error": error_body, "generationId": "gen_test"},
        isRetryable=False,
        name="AI_APICallError",
        requestBodyValues={"tools": [{"inputSchema": {"description": "large schema " * 500}}]},
        responseBody=response_body,
        statusCode=upstream_status_code if upstream_status_code is not None else status_code,
    )
    return _Error(
        f"{gateway_name or 'Gateway'}: {message}",
        cause=upstream,
        generationId="gen_test",
        isRetryable=False,
        name=gateway_name or "GatewayInternalServerError",
        statusCode=status_code,
        type=gateway_type,
    )


def direct_api_call_error(
    *,
    data: Any = None,
    message: str | None = None,
    response_body: str | None = None,
    status_code: int | None = None,
) -> _Error:
    return _Error(
        message or "AI_APICallError",
        data=data,
        isRetryable=False,
        name="AI_APICallError",
        responseBody=response_body,
        statusCode=status_code,
    )


def gateway_routed_error(
    *,
    gateway_name: str | None = None,
    gateway_type: str | None = None,
    model_attempts: list[dict[str, Any]] | None = None,
    omit_data: bool = False,
    provider_attempts: list[dict[str, Any]] | None = None,
    status_code: int = 400,
    upstream_code: str | None = None,
    upstream_message: str | None = None,
    upstream_type: str | None = None,
) -> _Error:
    message = (
        upstream_message
        if upstream_message is not None
        else "The encrypted content for item rs_1 could not be verified "
        "(invalid_encrypted_content)."
    )
    type = upstream_type or "invalid_request_error"
    attempts = (
        model_attempts
        if model_attempts is not None
        else [{"providerAttempts": provider_attempts or []}]
    )
    body = {
        "error": {
            **({} if upstream_code is None else {"code": upstream_code}),
            "message": message,
            "type": type,
        },
        "generationId": "gen_byok",
        "providerMetadata": {
            "gateway": {
                "routing": {
                    "modelAttemptCount": len(attempts),
                    "modelAttempts": [
                        {
                            "canonicalSlug": attempt.get("canonicalSlug", "openai/test-model"),
                            "providerAttemptCount": len(attempt["providerAttempts"]),
                            "providerAttempts": [
                                {**entry, "success": entry.get("success", False)}
                                for entry in attempt["providerAttempts"]
                            ],
                            "success": False,
                        }
                        for attempt in attempts
                    ],
                }
            }
        },
    }
    upstream = _Error(
        message,
        data=None if omit_data else body,
        isRetryable=False,
        name="AI_APICallError",
        responseBody=json.dumps(body),
        statusCode=status_code,
    )
    return _Error(
        f"{gateway_name or 'GatewayInvalidRequestError'}: {message}",
        cause=upstream,
        generationId="gen_byok",
        isRetryable=False,
        name=gateway_name or "GatewayInvalidRequestError",
        statusCode=status_code,
        type=gateway_type or type,
    )


def gateway_provider_tool_failure(
    *, unsupported_types: list[str], omit_data: bool = False, truncate_response_body: bool = False
) -> _Error:
    provider_attempts: list[dict[str, Any]] = [
        {
            "provider": "anthropic",
            "credentialType": "system",
            "success": False,
            "error": "Service temporarily unavailable",
            "statusCode": 503,
        },
        *(
            {
                "provider": "bedrock",
                "credentialType": "system",
                "success": False,
                "error": f"tool type '{type}' is not supported for this model",
                "statusCode": 400,
            }
            for type in unsupported_types
        ),
    ]
    body = {
        "error": {
            "message": "Bad Request",
            "type": "AI_APICallError",
            "param": {
                "error": "Bad Request",
                "statusCode": 400,
                "name": "AI_APICallError",
                "message": "Bad Request",
                "isRetryable": False,
                "type": "AI_APICallError",
            },
        },
        "providerMetadata": {
            "gateway": {
                "routing": {
                    "originalModelId": "anthropic/test-model",
                    "resolvedProvider": "anthropic",
                    "fallbacksAvailable": ["bedrock", "vertexAnthropic"],
                    "canonicalSlug": "anthropic/test-model",
                    "modelAttemptCount": 1,
                    "modelAttempts": [
                        {
                            "canonicalSlug": "anthropic/test-model",
                            "success": False,
                            "providerAttemptCount": len(provider_attempts),
                            "providerAttempts": provider_attempts,
                        }
                    ],
                }
            }
        },
    }
    full = json.dumps(body, separators=(",", ":"))
    response_body = (
        f"{full[: full.index('is not supported') + 30]}...<truncated>"
        if truncate_response_body
        else full
    )
    upstream = _Error(
        "[object Object]",
        data=None if omit_data else body,
        isRetryable=False,
        name="AI_APICallError",
        responseBody=response_body,
        statusCode=400,
    )
    return _Error(
        "GatewayInternalServerError: Bad Request",
        cause=upstream,
        generationId="gen_recovery",
        isRetryable=False,
        name="GatewayInternalServerError",
        statusCode=400,
        type="internal_server_error",
    )


# isNoOutputGeneratedError


def test_matches_the_ai_sdk_error_by_name() -> None:
    assert is_no_output_generated_error(no_output_generated_error()) is True


def test_matches_when_nested_in_a_cause_chain() -> None:
    wrapped = _Error("stream failed", cause=no_output_generated_error())
    assert is_no_output_generated_error(wrapped) is True


def test_matches_a_prototype_stripped_plain_object_shape() -> None:
    assert (
        is_no_output_generated_error(
            {"message": "No output generated.", "name": "AI_NoOutputGeneratedError"}
        )
        is True
    )


def test_rejects_other_errors_and_non_objects() -> None:
    assert is_no_output_generated_error(_Error("No output generated.")) is False
    assert is_no_output_generated_error(gateway_auth_error("denied")) is False
    assert is_no_output_generated_error("AI_NoOutputGeneratedError") is False
    assert is_no_output_generated_error(None) is False


# EmptyModelResponseError / ContentFilteredModelResponseError / normalizeModelStreamError


def test_empty_model_response_preserves_the_normalized_sdk_rejection_as_cause() -> None:
    sdk_error = no_output_generated_error()
    error = EmptyModelResponseError(cause=sdk_error)
    assert error.cause is sdk_error
    assert "did not return a response" in str(error)


def test_reports_safe_filtering_diagnostics_without_classifying_the_response_as_retryable() -> None:
    error = ContentFilteredModelResponseError("gen_filtered")
    assert classify_model_call_error(error) == "recoverable"
    assert extract_model_call_error_details(error) == {
        "finishReason": "content-filter",
        "generationId": "gen_filtered",
    }
    assert extract_model_call_error_details(ContentFilteredModelResponseError()) == {
        "finishReason": "content-filter"
    }


def test_retains_a_plain_provider_payload_for_classification() -> None:
    raw = {"message": "Overloaded", "type": "overloaded_error"}
    error = normalize_model_stream_error(raw)
    assert isinstance(error, Exception)
    assert str(error) == "Overloaded"
    assert error.cause is raw  # type: ignore[attr-defined]
    assert classify_model_call_error(error) == "retry"


def test_returns_error_instances_unchanged() -> None:
    raw = _Error("stream failed")
    assert normalize_model_stream_error(raw) is raw


# classifyModelCallError


def test_returns_recoverable_for_an_empty_model_response_never_retry() -> None:
    assert classify_model_call_error(EmptyModelResponseError()) == "recoverable"


def test_retries_a_stalled_model_stream() -> None:
    timeout = _Error("Chunk timeout of 600000ms exceeded", name="TimeoutError")
    assert classify_model_call_error(ModelStreamStalledError(cause=timeout)) == "retry"


def test_returns_terminal_for_a_turn_cancellation_even_when_marked_retryable() -> None:
    assert classify_model_call_error(TurnCancelledError()) == "terminal"
    wrapped = _Error("socket hang up", cause=TurnCancelledError(), isRetryable=True)
    assert classify_model_call_error(wrapped) == "terminal"


def test_returns_retry_when_the_ai_sdk_marks_the_error_as_retryable() -> None:
    assert classify_model_call_error(_Error("upstream flaky", isRetryable=True)) == "retry"


def test_returns_retry_for_overloaded_stream_payloads() -> None:
    overloaded = {"message": "Overloaded", "type": "overloaded_error"}
    assert classify_model_call_error(overloaded) == "retry"
    assert classify_model_call_error(_Error("stream failed", cause=overloaded)) == "retry"


def test_returns_retry_for_an_ai_gateway_stream_timeout_payload() -> None:
    payload = {
        "code": "gateway_stream_timeout",
        "message": "Stream exceeded maximum duration before function timeout",
        "origin": "gateway",
    }
    assert classify_model_call_error(normalize_model_stream_error(payload)) == "retry"
    assert classify_model_call_error(payload) == "retry"


def test_returns_retry_for_a_stream_chunk_that_failed_the_provider_schema() -> None:
    error = type_validation_error(
        cause=_Error("Invalid input: expected string, received undefined"),
        value={"type": "response.output_text.delta"},
    )
    assert classify_model_call_error(normalize_model_stream_error(error)) == "retry"


def test_does_not_retry_invalid_provider_options_that_wrap_a_validation_error() -> None:
    error = _Error(
        "invalid openai provider options",
        cause=type_validation_error(cause=_Error("Invalid input"), value={}),
        name="AI_InvalidArgumentError",
    )
    assert classify_model_call_error(error) == "recoverable"
    assert model_call_error_info(error)["message"] == "invalid openai provider options"


def test_returns_retry_for_an_ai_gateway_stream_the_provider_ended_before_its_finish() -> None:
    message = "Upstream stream ended before terminal chunk"
    assert (
        classify_model_call_error(
            normalize_model_stream_error(
                stream_provider_error(code="gateway_stream_terminated", message=message)
            )
        )
        == "retry"
    )
    assert (
        classify_model_call_error(
            normalize_model_stream_error(stream_provider_error(message=message))
        )
        == "retry"
    )


def test_returns_retry_for_http_statuses_the_ai_sdk_treats_as_retryable() -> None:
    for status_code in (408, 409, 429):
        assert classify_model_call_error(_Error("retryable", statusCode=status_code)) == "retry"


def test_returns_retry_for_5xx_server_errors() -> None:
    for status_code in (500, 502, 503, 504):
        assert classify_model_call_error(_Error("server down", statusCode=status_code)) == "retry"


def test_returns_recoverable_for_ambiguous_gateway_internal_server_error_400_responses() -> None:
    err = gateway_model_call_error(
        gateway_name="GatewayInternalServerError",
        gateway_type="internal_server_error",
        status_code=400,
        upstream_status_code=400,
        upstream_type="internal_server_error",
    )
    assert classify_model_call_error(err) == "recoverable"


def test_returns_recoverable_when_ai_gateway_billing_can_be_fixed_outside_the_session() -> None:
    assert classify_model_call_error(_Error("payment required", statusCode=402)) == "recoverable"


def test_retries_an_ai_gateway_402_that_asks_to_retry_shortly() -> None:
    err = gateway_model_call_error(
        gateway_name="GatewayInternalServerError",
        gateway_type="internal_server_error",
        status_code=402,
        upstream_message="AI Gateway credit balance verification is temporarily throttled. "
        "Please retry shortly.",
        upstream_type="insufficient_funds",
    )
    summary = summarize_known_error(err)
    assert summary is not None and summary["id"] == "gateway-credit-check-throttled"
    assert classify_model_call_error(err) == "retry"


@pytest.mark.parametrize(
    "message",
    [
        "AI Gateway requires a valid credit card on file to service requests.",
        "Model call failed: Free tier users do not have access to this model.",
        "Model call failed: Free tier requests on this model are rate-limited.",
    ],
)
def test_returns_recoverable_for_the_ai_gateway_plan_error(message: str) -> None:
    err = _Error(
        message, name="GatewayInvalidRequestError", statusCode=403, type="invalid_request_error"
    )
    assert classify_model_call_error(err) == "recoverable"


def test_keeps_a_policy_refusal_terminal_and_reports_ai_gateways_message() -> None:
    upstream_message = (
        "Your team (acme-test) has restricted access to this provider. "
        "Providers considered: mistral"
    )
    err = gateway_model_call_error(
        gateway_type="internal_server_error",
        status_code=403,
        upstream_message=upstream_message,
        upstream_type="no_providers_available",
    )
    summary = summarize_known_error(err)
    assert summary is not None and summary["id"] == "gateway-policy-refused"
    assert classify_model_call_error(err) == "terminal"
    assert model_call_error_info(err) == {"code": "MODEL_CALL_FAILED", "message": upstream_message}


def test_returns_terminal_for_explicit_gateway_invalid_request_errors() -> None:
    err = gateway_model_call_error(
        gateway_name="GatewayInvalidRequestError",
        gateway_type="invalid_request_error",
        status_code=400,
        upstream_status_code=400,
        upstream_type="invalid_request_error",
    )
    assert classify_model_call_error(err) == "terminal"


_INVALID_PROMPT_MESSAGE = (
    "Invalid prompt: your prompt was flagged as potentially violating our usage policy."
)
_AZURE_URL = "https://example.openai.azure.com/openai/deployments/test/chat/completions"
_AZURE_CONTENT_FILTER_BODY = {
    "error": {
        "code": "content_filter",
        "innererror": {"code": "ResponsibleAIPolicyViolation"},
        "message": "The response was filtered",
        "param": "prompt",
        "status": 400,
        "type": None,
    }
}

REFUSALS: list[dict[str, Any]] = [
    {
        "title": "OpenAI cyber_policy error frame before any output",
        "message": cyber_policy_body["message"],
        "body": {"type": "error", "error": cyber_policy_body},
    },
    {
        "title": "OpenAI cyber_policy HTTP 400",
        "message": cyber_policy_body["message"],
        "body": {"error": cyber_policy_body},
    },
    {
        "title": "OpenAI invalid_prompt HTTP 400",
        "message": _INVALID_PROMPT_MESSAGE,
        "body": {
            "error": {
                "code": "invalid_prompt",
                "message": _INVALID_PROMPT_MESSAGE,
                "type": "invalid_request_error",
            }
        },
    },
    {
        "title": "OpenAI invalid_prompt response.failed frame before any output",
        "message": _INVALID_PROMPT_MESSAGE,
        "body": {
            "type": "response.failed",
            "response": {"error": {"code": "invalid_prompt", "message": _INVALID_PROMPT_MESSAGE}},
        },
    },
    {
        "title": "OpenAI bio_policy response.failed frame marked retryable",
        "message": "This content was flagged for possible biological risk.",
        "status_code": 500,
        "is_retryable": True,
        "body": {
            "type": "response.failed",
            "response": {
                "error": {
                    "code": "bio_policy",
                    "message": "This content was flagged for possible biological risk.",
                }
            },
        },
    },
    {
        "title": "Azure OpenAI content_filter HTTP 400",
        "url": _AZURE_URL,
        "message": _AZURE_CONTENT_FILTER_BODY["error"]["message"],
        "body": _AZURE_CONTENT_FILTER_BODY,
    },
    {
        "title": "Azure OpenAI content_filter stream frame marked retryable",
        "url": _AZURE_URL,
        "message": _AZURE_CONTENT_FILTER_BODY["error"]["message"],
        "status_code": 500,
        "is_retryable": True,
        "body": _AZURE_CONTENT_FILTER_BODY,
    },
]


@pytest.mark.parametrize("case", REFUSALS, ids=[case["title"] for case in REFUSALS])
def test_returns_recoverable_without_retrying_when_the_provider_refuses_a_prompt(
    case: dict[str, Any],
) -> None:
    err = api_call_error(
        message=case["message"],
        url=case.get("url", "https://api.openai.com/v1/responses"),
        status_code=case.get("status_code", 400),
        response_body=json.dumps(case["body"]),
        data=case["body"],
        is_retryable=case.get("is_retryable", False),
    )
    assert classify_model_call_error(err) == "recoverable"
    summary = summarize_known_error(err)
    assert summary is not None and "refused" in summary["tags"]


TOO_LONG: list[tuple[str, Any]] = [
    (
        "Anthropic's 400",
        direct_api_call_error(
            message="prompt is too long: 215000 tokens > 200000 maximum", status_code=400
        ),
    ),
    (
        "Bedrock's 400 relayed by AI Gateway",
        gateway_model_call_error(
            gateway_name="GatewayInvalidRequestError",
            gateway_type="invalid_request_error",
            status_code=400,
            upstream_message="Input is too long for requested model.",
            upstream_type="invalid_request_error",
        ),
    ),
    (
        "OpenAI's stream error",
        normalize_model_stream_error(
            {
                "code": "context_length_exceeded",
                "message": "Your input exceeds the context window of this model.",
                "sequence_number": 1,
                "type": "error",
            }
        ),
    ),
]


@pytest.mark.parametrize(("title", "error"), TOO_LONG, ids=[case[0] for case in TOO_LONG])
def test_returns_recoverable_when_the_provider_rejects_a_request_as_too_long(
    title: str, error: Any
) -> None:
    assert classify_model_call_error(error) == "recoverable"
    summary = summarize_known_error(error)
    assert summary is not None and summary["id"] == "model-context-overflow"


def test_returns_terminal_for_structural_4xx_errors() -> None:
    for status_code in (400, 401, 403, 404, 413):
        assert classify_model_call_error(_Error("bad req", statusCode=status_code)) == "terminal"


def test_reads_status_code_off_the_cause_chain() -> None:
    inner = _Error("upstream", statusCode=503)
    assert classify_model_call_error(_Error("gateway", cause=inner)) == "retry"


def test_treats_known_network_failures_as_retry_worthy_by_structural_signals_only() -> None:
    econnreset = _Error("socket error", cause=_Error("read ECONNRESET", code="ECONNRESET"))
    assert classify_model_call_error(econnreset) == "retry"
    assert classify_model_call_error(_Error("fetch failed")) == "retry"
    for code in ("UND_ERR_BODY_TIMEOUT", "UND_ERR_HEADERS_TIMEOUT"):
        timeout = _Error(
            "request aborted", name="TypeError", cause=_Error("undici timeout", code=code)
        )
        assert classify_model_call_error(timeout) == "retry"
    assert classify_model_call_error(_Error("terminated", name="TypeError")) == "retry"
    assert classify_model_call_error(_Error("network configuration invalid")) == "recoverable"
    assert classify_model_call_error(_Error("provider terminated the request")) == "recoverable"


def test_falls_back_to_recoverable_for_unknown_errors_so_the_session_parks_instead_of_dying() -> (
    None
):
    assert classify_model_call_error(_Error("mystery")) == "recoverable"
    assert classify_model_call_error("weird string throw") == "recoverable"
    assert classify_model_call_error(None) == "recoverable"


def test_retries_a_transient_byok_failure_masked_by_ai_gateways_system_credential_400_retry() -> (
    None
):
    for status_code in (408, 409, 429, 503):
        err = gateway_routed_error(
            provider_attempts=[
                {
                    "credentialType": "byok",
                    "error": f"Provider returned {status_code}",
                    "provider": "azure",
                    "statusCode": status_code,
                },
                {
                    "credentialType": "system",
                    "error": "invalid_encrypted_content",
                    "provider": "azure",
                    "statusCode": 400,
                },
            ]
        )
        assert classify_model_call_error(err) == "retry"


def test_retries_a_masked_byok_attempt_with_no_http_status_when_routing_is_only_in_the_body() -> (
    None
):
    err = gateway_routed_error(
        omit_data=True,
        provider_attempts=[
            {
                "credentialType": "byok",
                "error": "getaddrinfo ENOTFOUND my-azure.openai.azure.com",
                "provider": "azure",
            },
            {
                "credentialType": "system",
                "error": "invalid_encrypted_content",
                "provider": "azure",
                "statusCode": 400,
            },
        ],
    )
    assert classify_model_call_error(err) == "retry"
    assert model_call_error_info(err) == {
        "code": "MODEL_CALL_FAILED",
        "message": "getaddrinfo ENOTFOUND my-azure.openai.azure.com",
    }


def test_keeps_a_masked_non_transient_byok_4xx_terminal_and_names_it_by_the_byok_error() -> None:
    err = gateway_routed_error(
        provider_attempts=[
            {
                "credentialType": "byok",
                "error": "Unsupported image media type",
                "provider": "azure",
                "statusCode": 400,
            },
            {
                "credentialType": "system",
                "error": "invalid_encrypted_content",
                "provider": "azure",
                "statusCode": 400,
            },
        ]
    )
    assert classify_model_call_error(err) == "terminal"
    assert model_call_error_info(err) == {
        "code": "MODEL_CALL_FAILED",
        "message": "Unsupported image media type",
    }


def test_does_not_treat_a_fallback_to_another_provider_or_model_as_a_masked_byok_failure() -> None:
    byok = {
        "credentialType": "byok",
        "error": "Azure upstream unavailable",
        "provider": "azure",
        "statusCode": 503,
    }
    other_provider = gateway_routed_error(
        provider_attempts=[
            byok,
            {
                "credentialType": "system",
                "error": "invalid_encrypted_content",
                "provider": "openai",
                "statusCode": 400,
            },
        ]
    )
    other_model = gateway_routed_error(
        model_attempts=[
            {
                "canonicalSlug": "openai/test-model",
                "providerAttempts": [
                    byok,
                    {
                        "credentialType": "system",
                        "error": "invalid_encrypted_content",
                        "provider": "azure",
                        "statusCode": 400,
                    },
                ],
            },
            {
                "canonicalSlug": "anthropic/test-model",
                "providerAttempts": [
                    {
                        "credentialType": "system",
                        "error": "Bad Request",
                        "provider": "anthropic",
                        "statusCode": 400,
                    }
                ],
            },
        ]
    )
    assert classify_model_call_error(other_provider) == "terminal"
    assert classify_model_call_error(other_model) == "terminal"


# extractUpstreamRejectionMessage


def test_summarizes_gateway_400_model_request_failures_without_blaming_tool_input() -> None:
    summary = extract_upstream_rejection_message(
        gateway_model_call_error(
            gateway_name="GatewayInternalServerError",
            gateway_type="internal_server_error",
            status_code=400,
            upstream_status_code=400,
            upstream_type="internal_server_error",
        )
    )
    assert summary == {
        "name": "AI Gateway model request rejected",
        "message": "AI Gateway rejected the model request before the agent produced a response.",
    }


def test_uses_nested_openai_error_code_messages_when_the_top_level_api_message_is_generic() -> None:
    data = {
        "error": {
            "code": {"message": "The requested model does not support this tool."},
            "message": "AI_APICallError",
            "type": "invalid_request_error",
        }
    }
    summary = extract_upstream_rejection_message(
        direct_api_call_error(data=data, response_body=json.dumps(data), status_code=400)
    )
    assert summary == {
        "name": "Model provider API error",
        "message": "The requested model does not support this tool.",
    }


def test_uses_the_direct_api_error_message_when_there_is_no_response_body() -> None:
    summary = extract_upstream_rejection_message(
        direct_api_call_error(
            message="No endpoints found for anthropic/test-model", status_code=404
        )
    )
    assert summary == {
        "name": "Model provider API error",
        "message": "No endpoints found for anthropic/test-model",
    }


def test_falls_back_to_http_status_and_response_body_for_direct_generic_api_call_errors() -> None:
    response_body = json.dumps(
        {"error": {"message": "AI_APICallError", "type": "invalid_request_error"}},
        separators=(",", ":"),
    )
    summary = extract_upstream_rejection_message(
        direct_api_call_error(response_body=response_body, status_code=400)
    )
    assert summary == {
        "name": "Model provider API error",
        "message": "Model provider API request failed (HTTP 400, invalid_request_error): "
        f"{response_body}",
    }


def test_does_not_promote_bare_parameter_names_from_the_error_body_to_the_summary() -> None:
    data = {"error": {"message": "Bad Request", "type": "invalid_request_error", "param": "input"}}
    summary = extract_upstream_rejection_message(
        direct_api_call_error(data=data, response_body=json.dumps(data), status_code=400)
    )
    assert summary is not None
    assert summary["message"] != "input"
    assert "Model provider API request failed (HTTP 400" in summary["message"]


def test_keeps_the_generic_framing_for_transient_upstream_failures() -> None:
    summary = extract_upstream_rejection_message(
        gateway_model_call_error(
            gateway_name="GatewayInternalServerError",
            gateway_type="overloaded_error",
            status_code=503,
            upstream_message="Service temporarily unavailable",
            upstream_status_code=503,
            upstream_type="overloaded_error",
        )
    )
    assert summary is None


def test_names_a_masked_byok_failure_by_the_byok_attempt_even_when_the_retry_looks_like_a_rat() -> (
    None
):
    err = gateway_routed_error(
        gateway_name="GatewayRateLimitError",
        gateway_type="rate_limit_exceeded",
        provider_attempts=[
            {
                "credentialType": "byok",
                "error": "Unable to download content from the provided URL before the timeout",
                "provider": "azure",
                "statusCode": 400,
            },
            {
                "credentialType": "system",
                "error": "Rate limit exceeded",
                "provider": "azure",
                "statusCode": 429,
            },
        ],
        status_code=429,
        upstream_message="Rate limit exceeded",
        upstream_type="rate_limit_exceeded",
    )
    assert extract_upstream_rejection_message(err) == {
        "name": "AI Gateway model request rejected",
        "message": "Unable to download content from the provided URL before the timeout",
    }
    assert model_call_error_info(err) == {
        "code": "MODEL_CALL_FAILED",
        "message": "Unable to download content from the provided URL before the timeout",
    }


def test_preserves_refused_turn_cleanup_on_masked_byok_policy_refusals() -> None:
    system_refusal = {
        "credentialType": "system",
        "error": cyber_policy_body["message"],
        "provider": "azure",
        "statusCode": 400,
    }
    refused_byok = gateway_routed_error(
        provider_attempts=[
            {
                "credentialType": "byok",
                "error": "Blocked by Azure cybersecurity policy",
                "provider": "azure",
                "statusCode": 400,
            },
            system_refusal,
        ],
        upstream_code=cyber_policy_body["code"],
        upstream_message=cyber_policy_body["message"],
        upstream_type=cyber_policy_body["type"],
    )
    transient_byok = gateway_routed_error(
        provider_attempts=[
            {
                "credentialType": "byok",
                "error": "Upstream unavailable",
                "provider": "azure",
                "statusCode": 503,
            },
            system_refusal,
        ],
        upstream_code=cyber_policy_body["code"],
        upstream_message=cyber_policy_body["message"],
        upstream_type=cyber_policy_body["type"],
    )
    blank_byok_error = gateway_routed_error(
        gateway_name="GatewayRateLimitError",
        gateway_type="rate_limit_exceeded",
        provider_attempts=[
            {"credentialType": "byok", "error": "   ", "provider": "azure", "statusCode": 400},
            {
                "credentialType": "system",
                "error": "Rate limit exceeded",
                "provider": "azure",
                "statusCode": 429,
            },
        ],
        status_code=429,
        upstream_message="Rate limit exceeded",
        upstream_type="rate_limit_exceeded",
    )
    match_object(
        describe_model_call_error(refused_byok),
        {"message": "Blocked by Azure cybersecurity policy", "refused": True, "summary": None},
    )
    match_object(
        describe_model_call_error(transient_byok),
        {"message": "Upstream unavailable", "refused": False, "summary": None},
    )
    match_object(
        describe_model_call_error(blank_byok_error),
        {
            "message": "AI Gateway rate-limited the request.",
            "summary": {"id": "gateway-rate-limited"},
        },
    )


# extractUnsupportedProviderToolTypes


def test_returns_the_upstream_tool_type_from_a_bedrock_fallback_rejection() -> None:
    error = gateway_provider_tool_failure(unsupported_types=["web_search_20250305"])
    assert extract_unsupported_provider_tool_types(error) == ["web_search_20250305"]


def test_returns_the_upstream_tool_type_from_bedrocks_raw_rejection_when_every_host_failed() -> (
    None
):
    upstream = _Error(
        "Bad Request",
        data={
            "providerAttempts": [
                {
                    "error": "tools.0: Input tag 'web_search_20250305' found using 'type' does not "
                    "match any of the expected tags: 'bash_20250124', 'custom'",
                    "provider": "bedrock",
                },
                {"error": "Bad Request", "provider": "vertexAnthropic"},
            ]
        },
    )
    error = _Error("gateway", cause=upstream, name="GatewayInternalServerError")
    assert extract_unsupported_provider_tool_types(error) == ["web_search_20250305"]


def test_deduplicates_when_multiple_provider_attempts_reference_the_same_tool_type() -> None:
    error = gateway_provider_tool_failure(
        unsupported_types=["web_search_20250305", "web_search_20250305"]
    )
    assert extract_unsupported_provider_tool_types(error) == ["web_search_20250305"]


def test_returns_multiple_types_when_distinct_tools_were_rejected() -> None:
    error = gateway_provider_tool_failure(
        unsupported_types=["web_search_20250305", "computer_20251022"]
    )
    assert sorted(extract_unsupported_provider_tool_types(error)) == [
        "computer_20251022",
        "web_search_20250305",
    ]


def test_recovers_the_tool_type_from_a_truncated_response_body_via_raw_string_scan() -> None:
    error = gateway_provider_tool_failure(
        unsupported_types=["web_search_20250305"], omit_data=True, truncate_response_body=True
    )
    assert extract_unsupported_provider_tool_types(error) == ["web_search_20250305"]


def test_returns_empty_for_the_ambiguous_internal_server_error_case() -> None:
    inner_body = {
        "error": {"message": "Bad Request", "type": "internal_server_error"},
        "generationId": "gen_no_tool",
    }
    upstream = _Error(
        "[object Object]",
        data=inner_body,
        isRetryable=False,
        name="AI_APICallError",
        responseBody=json.dumps(inner_body),
        statusCode=400,
    )
    error = _Error(
        "gateway",
        cause=upstream,
        isRetryable=False,
        name="GatewayInternalServerError",
        statusCode=400,
        type="internal_server_error",
    )
    assert extract_unsupported_provider_tool_types(error) == []


def test_returns_empty_for_generic_structural_4xx_errors() -> None:
    error = _Error("invalid api key", name="AI_APICallError", statusCode=401)
    assert extract_unsupported_provider_tool_types(error) == []


def test_returns_empty_for_non_tool_not_supported_phrasing() -> None:
    upstream = _Error(
        "[object Object]",
        responseBody='{"error":{"message":"streaming is not supported for this model"}}',
        statusCode=400,
    )
    error = _Error("gateway", cause=upstream, name="GatewayInternalServerError", statusCode=400)
    assert extract_unsupported_provider_tool_types(error) == []


_INCLUDE_MESSAGE = (
    "Invalid value: 'web_search_call.action.sources'. Supported values are: "
    "'reasoning.encrypted_content'."
)


def test_returns_the_include_value_an_openai_compatible_endpoint_rejected() -> None:
    body = {
        "error": {
            "code": "invalid_value",
            "message": _INCLUDE_MESSAGE,
            "param": "include",
            "type": "invalid_request_error",
        }
    }
    error = _Error(
        _INCLUDE_MESSAGE,
        data=body,
        name="AI_APICallError",
        responseBody=json.dumps(body),
        statusCode=400,
    )
    assert extract_unsupported_provider_tool_types(error) == ["web_search_call.action.sources"]


def test_returns_only_the_rejected_value_not_the_supported_values_listed_after_it() -> None:
    upstream = _Error(
        "Bad Request",
        responseBody=json.dumps(
            {
                "error": {
                    "message": "Invalid value: 'file_search_call.results'. Supported values are: "
                    "'web_search_call.action.sources'.",
                    "param": "include",
                }
            }
        ),
        statusCode=400,
    )
    assert extract_unsupported_provider_tool_types(upstream) == ["file_search_call.results"]


def test_returns_openais_web_search_type_when_ai_gateway_routed_it_to_a_host_without_web_sear() -> (
    None
):
    body = {
        "error": {
            "message": "web search is not supported for this request",
            "param": {
                "message": "web search is not supported for this request",
                "name": "AI_APICallError",
                "statusCode": 400,
            },
            "type": "AI_APICallError",
        }
    }
    upstream = _Error(
        body["error"]["message"],
        data=body,
        name="AI_APICallError",
        responseBody=json.dumps(body),
        statusCode=400,
    )
    error = _Error(
        body["error"]["message"], cause=upstream, name="GatewayInternalServerError", statusCode=400
    )
    assert extract_unsupported_provider_tool_types(error) == ["web_search"]


def test_returns_empty_for_plain_errors_and_null_inputs() -> None:
    assert extract_unsupported_provider_tool_types(_Error("mystery")) == []
    assert extract_unsupported_provider_tool_types(None) == []


# extractModelCallErrorDetails


def test_lifts_compact_gateway_diagnostics_out_of_a_huge_request_body() -> None:
    details = extract_model_call_error_details(
        gateway_model_call_error(
            gateway_name="GatewayInternalServerError",
            gateway_type="internal_server_error",
            status_code=400,
            upstream_message="Bad Request",
            upstream_status_code=400,
            upstream_type="internal_server_error",
        )
    )
    match_object(
        details,
        {
            "gatewayName": "GatewayInternalServerError",
            "gatewayType": "internal_server_error",
            "generationId": "gen_test",
            "statusCode": 400,
            "upstreamMessage": "Bad Request",
            "upstreamStatusCode": 400,
            "upstreamType": "internal_server_error",
        },
    )
    assert "internal_server_error" in details["responseBodySnippet"]
    assert "large schema" not in json.dumps(details)


def test_keeps_direct_api_response_snippets_when_no_parsed_api_message_is_useful() -> None:
    response_body = json.dumps(
        {"error": {"message": "AI_APICallError", "type": "invalid_request_error"}}
    )
    details = extract_model_call_error_details(
        direct_api_call_error(response_body=response_body, status_code=400)
    )
    match_object(
        details,
        {
            "responseBodySnippet": response_body,
            "statusCode": 400,
            "upstreamMessage": "AI_APICallError",
            "upstreamStatusCode": 400,
            "upstreamType": "invalid_request_error",
        },
    )


# isImageRejectionError

IMAGE_REJECTIONS = [
    (
        "many-image pixel limit",
        "messages.4.content.1.image: image dimensions exceed max allowed size for many-image "
        "requests: 3000 pixels",
    ),
    (
        "single-image pixel limit",
        "messages.0.content.0.image: image dimensions exceed max allowed size: 8000 pixels",
    ),
    ("image count limit", "At most 100 image blocks may be provided."),
    (
        "image byte-size limit",
        "messages.0.content.0.image: image exceeds 5 MB maximum: 6291456 bytes > 5242880 bytes",
    ),
    ("unreadable image payload", "messages.0.content.0.image: Could not process image"),
]


@pytest.mark.parametrize(
    ("title", "message"), IMAGE_REJECTIONS, ids=[c[0] for c in IMAGE_REJECTIONS]
)
def test_recognizes_a_recoverable_image_rejection(title: str, message: str) -> None:
    response_body = json.dumps(
        {"error": {"message": message, "type": "invalid_request_error"}, "type": "error"}
    )
    error = direct_api_call_error(
        message="Bad Request", response_body=response_body, status_code=400
    )
    assert is_image_rejection_error(error) is True
    assert classify_model_call_error(error) == "recoverable"


def test_recognizes_a_gateway_wrapped_anthropic_rejection() -> None:
    message = (
        "messages.10.content.3.image.source.base64.data: At least one of the image dimensions "
        "exceed max allowed size for many-image requests: 3000 pixels"
    )
    upstream = api_call_error(
        data={"error": {"message": message, "type": "invalid_request_error"}},
        message="Bad Request",
        status_code=400,
        url="https://provider.example/v1/messages",
    )
    error = _Error(
        "Invalid request", cause=upstream, name="GatewayInvalidRequestError", statusCode=400
    )
    assert is_image_rejection_error(error) is True


def test_recognizes_provider_neutral_image_rejections() -> None:
    error = direct_api_call_error(message="Invalid image_url format", status_code=422)
    assert is_image_rejection_error(error) is True


def test_does_not_treat_a_policy_refusal_mentioning_an_image_as_an_image_rejection() -> None:
    message = "This image was flagged for possible cybersecurity risk."
    error = direct_api_call_error(
        data={"error": {**cyber_policy_body, "message": message}}, status_code=400
    )
    assert is_image_rejection_error(error) is False


def test_does_not_treat_an_incidental_image_mention_as_an_image_rejection() -> None:
    error = direct_api_call_error(message="Tool choice is required with images", status_code=400)
    assert is_image_rejection_error(error) is False


def test_ignores_unrelated_400_invalid_request_error_responses() -> None:
    error = direct_api_call_error(
        message="messages.0.content: expected string",
        response_body=json.dumps(
            {
                "error": {
                    "message": "messages.0.content: expected string",
                    "type": "invalid_request_error",
                }
            }
        ),
        status_code=400,
    )
    assert is_image_rejection_error(error) is False
    assert classify_model_call_error(error) == "terminal"
