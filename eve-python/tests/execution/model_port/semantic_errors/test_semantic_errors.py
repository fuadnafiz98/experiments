"""Port of ``execution/model-port/semantic-errors/semantic-errors.test.ts``."""

import json
from collections.abc import Iterator
from typing import Any

import pytest

from eve_python.execution.model_port.semantic_errors import (
    register_semantic_error_rules,
    summarize_known_error,
)
from eve_python.execution.model_port.semantic_errors.rule import (
    SemanticErrorRule,
    all_of,
    any_of,
    code_is,
    evaluate_semantic_error_rules,
    message_is,
    name_is,
)
from eve_python.execution.model_port.semantic_errors.rules.gateway import GATEWAY_RULES
from eve_python.execution.model_port.semantic_errors.rules.sandbox import SANDBOX_RULES
from eve_python.execution.model_port.semantic_errors.rules.workflow import WORKFLOW_RULES
from eve_python.execution.model_port.semantic_errors.signals import extract_error_signals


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


def named(name: str, message: str, **extra: Any) -> _Error:
    return _Error(message, name=name, **extra)


def gateway_upstream_billing_error(type: str | None, message: str) -> _Error:
    body = {"error": {"message": message, **({} if type is None else {"type": type})}}
    upstream = _Error(
        "[object Object]",
        data=body,
        name="AI_APICallError",
        responseBody=json.dumps(body),
        statusCode=402,
    )
    return _Error(
        message,
        cause=upstream,
        name="GatewayInternalServerError",
        statusCode=402,
        type="internal_server_error",
    )


_CREDIT = (
    "A positive credit balance is required for all requests, including BYOK, so fallback "
    "providers remain available."
)
_BUDGET = (
    "Project budget exceeded. Current spend: $1.01, limit: $1.00. Please contact your "
    "administrator to increase the budget."
)

CASES: list[tuple[str, Any, str]] = [
    (
        "gateway billing setup required",
        named(
            "GatewayInvalidRequestError",
            "AI Gateway requires a valid credit card on file to service requests.",
        ),
        "gateway-billing-required",
    ),
    (
        "gateway credit balance exhausted by upstream type",
        gateway_upstream_billing_error("insufficient_funds", _CREDIT),
        "gateway-credit-exhausted",
    ),
    (
        "gateway credit balance check throttled despite insufficient_funds",
        gateway_upstream_billing_error(
            "insufficient_funds",
            "AI Gateway credit balance verification is temporarily throttled. "
            "Please retry shortly.",
        ),
        "gateway-credit-check-throttled",
    ),
    (
        "gateway project budget exhausted by upstream type",
        gateway_upstream_billing_error("quota_for_entity_exceeded", _BUDGET),
        "gateway-budget-exhausted",
    ),
    (
        "gateway credit balance exhausted by message fallback",
        gateway_upstream_billing_error(None, _CREDIT),
        "gateway-credit-exhausted",
    ),
    (
        "gateway project budget exhausted by message fallback",
        gateway_upstream_billing_error(None, _BUDGET),
        "gateway-budget-exhausted",
    ),
    (
        "gateway free-tier model restriction",
        named(
            "GatewayInvalidRequestError",
            "Model call failed: Free tier users do not have access to this model.",
        ),
        "gateway-free-tier-model-restricted",
    ),
    (
        "gateway policy refusal by upstream type",
        gateway_upstream_billing_error(
            "no_providers_available",
            "Your team (acme-test) has restricted access to this provider.",
        ),
        "gateway-policy-refused",
    ),
    (
        "gateway free-tier model rate limit",
        named(
            "GatewayInvalidRequestError",
            "Model call failed: Free tier requests on this model are rate-limited.",
        ),
        "gateway-free-tier-rate-limited",
    ),
    (
        "gateway invalid api key",
        named(
            "GatewayAuthenticationError",
            "AI Gateway authentication failed: Invalid API key provided.",
        ),
        "gateway-auth-invalid-api-key",
    ),
    (
        "gateway invalid oidc token",
        named(
            "GatewayAuthenticationError", "AI Gateway authentication failed: Invalid OIDC token."
        ),
        "gateway-auth-invalid-oidc-token",
    ),
    (
        "gateway auth without a recognizable variant",
        named(
            "GatewayAuthenticationError",
            "AI Gateway authentication failed: No authentication provided.",
        ),
        "gateway-auth-missing-credentials",
    ),
    (
        "gateway model not found by name",
        named("GatewayModelNotFoundError", "model not found"),
        "model-not-found",
    ),
    (
        "model not found by gateway body type",
        _Error("bad request", type="model_not_found"),
        "model-not-found",
    ),
    ("ai sdk unknown model id", named("AI_NoSuchModelError", "no such model"), "model-not-found"),
    ("gateway rate limit", named("GatewayRateLimitError", "rate limited"), "gateway-rate-limited"),
    (
        "gateway upstream overloaded",
        _Error("overloaded", type="overloaded_error"),
        "gateway-upstream-unavailable",
    ),
    (
        "gateway stream timeout",
        _Error(
            "Stream exceeded maximum duration before function timeout",
            cause={
                "code": "gateway_stream_timeout",
                "message": "Stream exceeded maximum duration before function timeout",
                "origin": "gateway",
            },
        ),
        "gateway-stream-timeout",
    ),
    (
        "gateway stream terminated before its finish",
        _Error(
            "Upstream stream ended before terminal chunk",
            cause={
                "code": "gateway_stream_terminated",
                "message": "Upstream stream ended before terminal chunk",
                "origin": "gateway",
            },
        ),
        "gateway-stream-terminated",
    ),
    (
        "gateway stream terminated without its code",
        _Error("Upstream stream ended before terminal chunk"),
        "gateway-stream-terminated",
    ),
    (
        "provider api key missing",
        named("LoadAPIKeyError", "OpenAI API key is missing."),
        "model-provider-api-key-missing",
    ),
    (
        "empty model response",
        named("EmptyModelResponseError", "The model did not return a response. Please try again."),
        "empty-model-response",
    ),
    (
        "content-filtered model response",
        named("ContentFilteredModelResponseError", "The model provider filtered this response."),
        "model-response-content-filtered",
    ),
    (
        "cybersecurity policy refusal",
        named(
            "AI_StreamProviderError",
            "This content was flagged for possible cybersecurity risk.",
            code="cyber_policy",
            statusCode=400,
            type="invalid_request",
        ),
        "model-request-cyber-policy-refused",
    ),
    (
        "biological policy refusal",
        named(
            "AI_StreamProviderError",
            "This content was flagged for possible biological risk.",
            code="bio_policy",
            statusCode=400,
            type="invalid_request",
        ),
        "model-request-bio-policy-refused",
    ),
    (
        "invalid prompt usage policy refusal",
        named(
            "AI_StreamProviderError",
            "Invalid prompt: your prompt was flagged as potentially violating our usage policy.",
            code="invalid_prompt",
            statusCode=400,
            type="invalid_request_error",
        ),
        "model-request-invalid-prompt-refused",
    ),
    (
        "prompt content filter refusal",
        named(
            "AI_StreamProviderError",
            "The response was filtered",
            code="content_filter",
            statusCode=400,
        ),
        "model-request-content-filter-refused",
    ),
    (
        "unsupported model capability",
        named("AI_UnsupportedFunctionalityError", "tool type not supported"),
        "model-capability-unsupported",
    ),
    (
        "workflow store version mismatch",
        named("NewerSchemaError", "database was written by a newer version"),
        "workflow-store-version-mismatch",
    ),
    (
        "workflow store inaccessible",
        named("DataDirAccessError", "EACCES"),
        "workflow-store-inaccessible",
    ),
    (
        "workflow replay divergence",
        named("ReplayDivergenceError", "replay diverged at step 3"),
        "workflow-replay-divergence",
    ),
    (
        "workflow event log corrupted",
        named("CorruptedEventLogError", "corrupted"),
        "workflow-event-log-corrupted",
    ),
    (
        "workflow run not found",
        named("WorkflowRunNotFoundError", "wrun_x not found"),
        "workflow-run-not-found",
    ),
    (
        "docker cli missing",
        named("DockerUnavailableError", "Docker CLI not found. Install Docker Desktop."),
        "sandbox-docker-cli-missing",
    ),
    (
        "docker daemon unreachable",
        named(
            "DockerDaemonUnavailableError",
            "The Docker sandbox backend requires a running Docker daemon.",
        ),
        "sandbox-docker-daemon-unreachable",
    ),
    (
        "port in use",
        _Error("listen EADDRINUSE: address already in use", code="EADDRINUSE"),
        "port-already-in-use",
    ),
    ("disk full", _Error("write failed", code="ENOSPC"), "disk-full"),
    (
        "network failure by code on the cause chain",
        _Error(
            "fetch failed",
            name="TypeError",
            cause=_Error("connect ECONNREFUSED 127.0.0.1:3000", code="ECONNREFUSED"),
        ),
        "network-request-failed",
    ),
    (
        "bare fetch failure without a structured code",
        _Error("fetch failed", name="TypeError"),
        "network-request-failed",
    ),
    (
        "undici body timeout on the cause chain",
        _Error(
            "terminated",
            name="TypeError",
            cause=_Error("Body Timeout Error", code="UND_ERR_BODY_TIMEOUT"),
        ),
        "network-request-failed",
    ),
    (
        "undici headers timeout on the cause chain",
        _Error(
            "request aborted",
            name="TypeError",
            cause=_Error("Headers Timeout Error", code="UND_ERR_HEADERS_TIMEOUT"),
        ),
        "network-request-failed",
    ),
    (
        "bare undici termination without a structured code",
        _Error("terminated", name="TypeError"),
        "network-request-failed",
    ),
]


@pytest.mark.parametrize(("title", "error", "id"), CASES, ids=[case[0] for case in CASES])
def test_classifies(title: str, error: Any, id: str) -> None:
    summary = summarize_known_error(error)
    assert summary is not None and summary["id"] == id


@pytest.mark.parametrize(
    "message",
    [
        "AI Gateway requires a valid credit card on file to service requests.",
        "Model call failed: Free tier users do not have access to this model.",
        "Model call failed: Free tier requests on this model are rate-limited.",
    ],
)
def test_preserves_recoverable_ai_gateway_messages(message: str) -> None:
    summary = summarize_known_error(named("GatewayInvalidRequestError", message))
    assert summary is not None and summary["message"] == message


def test_prefers_the_structured_code_as_network_evidence_over_the_generic_wrapper_message() -> None:
    error = _Error(
        "fetch failed",
        name="TypeError",
        cause=_Error("connect ECONNREFUSED 127.0.0.1:3000", code="ECONNREFUSED"),
    )
    summary = summarize_known_error(error)
    assert summary is not None and "ECONNREFUSED" in summary["message"]


def test_splits_what_happened_message_from_what_to_do_hint() -> None:
    summary = summarize_known_error(
        named("GatewayAuthenticationError", "AI Gateway authentication failed: Invalid API key.")
    )
    assert summary is not None
    assert summary["message"] == "AI Gateway rejected the provided API key."
    assert "AI_GATEWAY_API_KEY" in summary["hint"]
    assert "AI_GATEWAY_API_KEY" not in summary["message"]


def test_passes_structured_hints_authored_at_the_throw_site_through() -> None:
    summary = summarize_known_error(
        named(
            "DockerUnavailableError",
            "the `docker` CLI was not found.",
            hint="Install and start Docker Desktop.",
        )
    )
    assert summary is not None
    assert summary["message"] == "the `docker` CLI was not found."
    assert summary["hint"] == "Install and start Docker Desktop."


def test_matches_plain_object_throwables_that_crossed_a_workflow_step_boundary() -> None:
    summary = summarize_known_error(
        {"name": "NewerSchemaError", "message": "written by a newer version"}
    )
    assert summary is not None and summary["id"] == "workflow-store-version-mismatch"


def test_requires_exact_message_equality_never_containment() -> None:
    assert summarize_known_error(_Error("upstream fetch failed for user 42")) is None
    assert summarize_known_error(_Error("upstream terminated unexpectedly")) is None
    assert summarize_known_error(_Error("network configuration invalid")) is None


def test_returns_null_for_unrecognized_errors_and_non_error_throwables() -> None:
    assert summarize_known_error(_Error("something else went wrong")) is None
    assert summarize_known_error("string throw") is None
    assert summarize_known_error(None) is None


def tags_of(error: Any) -> list[str]:
    summary = summarize_known_error(error)
    assert summary is not None
    return list(summary["tags"])


def test_carries_the_rules_recovery_judgment_so_classifiers_need_no_second_registry() -> None:
    assert "config" in tags_of(named("GatewayModelNotFoundError", "model not found"))
    assert "transient" in tags_of(named("GatewayRateLimitError", "rate limited"))
    assert "transient" in tags_of(_Error("fetch failed", name="TypeError"))
    assert "transient" in tags_of(_Error("terminated", name="TypeError"))


def test_evaluates_rules_in_order_first_match_wins_on_any_chain_link() -> None:
    signals = extract_error_signals(_Error("outer", cause=_Error("inner", code="X")))
    summary = evaluate_semantic_error_rules(
        [
            SemanticErrorRule(
                id="second", name="b", tags=("system",), when=code_is("X"), message="late"
            ),
            SemanticErrorRule(
                id="first", name="a", tags=("system",), when=code_is("X"), message="never wins"
            ),
        ],
        signals,
    )
    assert summary == {"id": "second", "name": "b", "tags": ["system"], "message": "late"}


def test_all_of_requires_all_predicates_on_the_same_link() -> None:
    signals = extract_error_signals(named("Split", "outer", cause=_Error("target")))
    rule = SemanticErrorRule(
        id="x",
        name="x",
        tags=("system",),
        when=all_of(name_is("Split"), message_is("target")),
        message="m",
    )
    assert evaluate_semantic_error_rules([rule], signals) is None


def test_any_of_matches_when_either_predicate_holds() -> None:
    predicate = any_of(name_is("A"), code_is("B"))
    assert predicate({"message": "", "name": "A"}) is True
    assert predicate({"message": "", "code": "B"}) is True
    assert predicate({"message": ""}) is False
