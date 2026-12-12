"""Rules for AI Gateway errors.

Port of ``execution/model-port/semantic-errors/rules/gateway.ts`` (upstream-eve/packages/eve/src).
eve-python never calls the gateway; the rules are kept so errors in its shape (for example
from an imported eve session) keep eve's summaries. eve registers them from its gateway
integration, not in the core rules.
"""

from __future__ import annotations

import re

from eve_python.execution.model_port.semantic_errors.rule import (
    SemanticErrorRule,
    all_of,
    any_of,
    code_is,
    message_is,
    message_matches,
    name_is,
    type_is,
)

_GATEWAY_AUTH_FAILURE_SUMMARY_NAME = "AI Gateway authentication failed"

_gateway_authentication_failure = any_of(
    name_is("GatewayAuthenticationError"),
    type_is("authentication_error"),
    message_matches(re.compile(r"AI Gateway authentication", re.IGNORECASE)),
)

GATEWAY_RULES: tuple[SemanticErrorRule, ...] = (
    SemanticErrorRule(
        id="gateway-billing-required",
        name="AI Gateway billing setup required",
        tags=("gateway", "config", "recoverable"),
        when=message_matches(re.compile(r"AI Gateway requires a valid credit card on file")),
        message=lambda link: link["message"],
        hint="Add a valid credit card or credits in the Vercel dashboard, then retry.",
    ),
    SemanticErrorRule(
        id="gateway-credit-check-throttled",
        name="AI Gateway credit check throttled",
        tags=("gateway", "transient"),
        when=message_matches(
            re.compile(r"credit balance verification is temporarily throttled", re.IGNORECASE)
        ),
        message="AI Gateway temporarily throttled its credit balance check.",
        hint="Retries are automatic; if it persists, wait a moment and retry.",
    ),
    SemanticErrorRule(
        id="gateway-credit-exhausted",
        name="AI Gateway credit balance exhausted",
        tags=("gateway", "config", "recoverable"),
        when=any_of(
            type_is("insufficient_funds"),
            message_matches(re.compile(r"A positive credit balance is required", re.IGNORECASE)),
        ),
        message="AI Gateway requires a positive credit balance to process requests.",
        hint="Add credits in the Vercel dashboard, then retry.",
    ),
    SemanticErrorRule(
        id="gateway-budget-exhausted",
        name="AI Gateway project budget exceeded",
        tags=("gateway", "config", "recoverable"),
        when=any_of(
            type_is("quota_for_entity_exceeded"),
            message_matches(re.compile(r"Project budget exceeded", re.IGNORECASE)),
        ),
        message="The AI Gateway project budget has been exceeded.",
        hint="Ask your administrator to increase the project budget, then retry.",
    ),
    SemanticErrorRule(
        id="gateway-free-tier-model-restricted",
        name="Model unavailable on AI Gateway free tier",
        tags=("gateway", "config", "recoverable"),
        when=message_matches(re.compile(r"Free tier users do not have access to this model")),
        message=lambda link: link["message"],
        hint=(
            "Switch to a model available on the free tier or upgrade your Vercel plan, "
            "then retry."
        ),
    ),
    SemanticErrorRule(
        id="gateway-free-tier-rate-limited",
        name="AI Gateway free tier rate limit exceeded",
        tags=("gateway", "recoverable"),
        when=message_matches(re.compile(r"Free tier requests on this model are rate-limited")),
        message=lambda link: link["message"],
        hint="Wait for the free-tier limit to reset or upgrade your Vercel plan, then retry.",
    ),
    SemanticErrorRule(
        id="gateway-policy-refused",
        name="AI Gateway policy refused the request",
        tags=("gateway",),
        when=type_is("no_providers_available", "access_policy_denied"),
        message=lambda link: link.get("bodyMessage") or link["message"],
        hint=(
            "Switch to a model or provider the team's AI Gateway settings allow, or ask a team "
            "owner to change them."
        ),
    ),
    SemanticErrorRule(
        id="gateway-auth-invalid-api-key",
        name=_GATEWAY_AUTH_FAILURE_SUMMARY_NAME,
        tags=("gateway", "config"),
        when=all_of(
            _gateway_authentication_failure,
            message_matches(re.compile(r"Invalid API key", re.IGNORECASE)),
        ),
        message="AI Gateway rejected the provided API key.",
        hint=(
            "Update or unset `AI_GATEWAY_API_KEY` (check your shell profile if you did not set "
            "it for this project) — manage keys at https://vercel.com/dashboard/ai/api-keys. "
            "Unsetting it falls back to OIDC via `eve link`."
        ),
    ),
    SemanticErrorRule(
        id="gateway-auth-invalid-oidc-token",
        name=_GATEWAY_AUTH_FAILURE_SUMMARY_NAME,
        tags=("gateway", "config"),
        when=all_of(
            _gateway_authentication_failure,
            message_matches(re.compile(r"Invalid OIDC token", re.IGNORECASE)),
        ),
        message="AI Gateway rejected the OIDC token.",
        hint=(
            "Run `eve link` to refresh `VERCEL_OIDC_TOKEN` in `.env.local`, or set "
            "`AI_GATEWAY_API_KEY` — create a key at https://vercel.com/dashboard/ai/api-keys."
        ),
    ),
    SemanticErrorRule(
        id="gateway-auth-missing-credentials",
        name=_GATEWAY_AUTH_FAILURE_SUMMARY_NAME,
        tags=("gateway", "config"),
        when=_gateway_authentication_failure,
        message="AI Gateway received no credentials.",
        hint=(
            "Run `eve link` to populate `VERCEL_OIDC_TOKEN`, or set `AI_GATEWAY_API_KEY` — "
            "create a key at https://vercel.com/dashboard/ai/api-keys."
        ),
    ),
    SemanticErrorRule(
        id="model-not-found",
        name="Model not found",
        tags=("gateway", "config"),
        when=any_of(
            name_is("GatewayModelNotFoundError", "AI_NoSuchModelError"),
            type_is("model_not_found"),
        ),
        message="The requested model is not available.",
        hint=(
            "Check the model id in `agent.ts` (`model:`) or switch models with `/model` in "
            "`eve dev` — browse available models at https://vercel.com/ai-gateway/models."
        ),
    ),
    SemanticErrorRule(
        id="gateway-rate-limited",
        name="AI Gateway rate limit exceeded",
        tags=("gateway", "transient"),
        when=any_of(name_is("GatewayRateLimitError"), type_is("rate_limit_exceeded")),
        message="AI Gateway rate-limited the request.",
        hint=(
            "Retries are automatic; if it persists, reduce request volume or review your plan "
            "limits at https://vercel.com/ai-gateway."
        ),
    ),
    SemanticErrorRule(
        id="gateway-upstream-unavailable",
        name="Model provider unavailable",
        tags=("gateway", "transient"),
        when=any_of(name_is("GatewayTimeoutError"), type_is("timeout_error", "overloaded_error")),
        message="The model provider is overloaded or timing out upstream of AI Gateway.",
        hint="This is transient — retry shortly, or switch models with `/model` in `eve dev`.",
    ),
    SemanticErrorRule(
        id="gateway-stream-timeout",
        name="AI Gateway stream timed out",
        tags=("gateway", "transient"),
        when=code_is("gateway_stream_timeout"),
        message="AI Gateway ended the model stream before the response finished.",
        hint=(
            "eve already retried the request. Split the task into smaller turns, or switch "
            "models with `/model` in `eve dev`."
        ),
    ),
    SemanticErrorRule(
        id="gateway-stream-terminated",
        name="AI Gateway stream terminated",
        tags=("gateway", "transient"),
        when=any_of(
            code_is("gateway_stream_terminated"),
            message_is("Upstream stream ended before terminal chunk"),
        ),
        message=(
            "AI Gateway's stream from the model provider ended before the response finished."
        ),
    ),
)
