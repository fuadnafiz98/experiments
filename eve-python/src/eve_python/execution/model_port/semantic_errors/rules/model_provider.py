"""Rules for model provider errors.

Port of ``execution/model-port/semantic-errors/rules/model-provider.ts``
(upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import re

from eve_python.execution.model_port.semantic_errors.rule import (
    SemanticErrorRule,
    all_of,
    any_of,
    code_is,
    message_matches,
    name_is,
    status_code_is,
)
from eve_python.execution.model_port.semantic_errors.signals import ErrorLink

_IMAGE_REJECTION_RE = re.compile(
    r"image\s+dimensions?\s+exceed|at\s+most\s+\d+\s+image\s+blocks?|too\s+many\s+images?\b"
    r"|maximum\s+(?:number\s+of\s+)?images?\b"
    r"|image\s+exceeds\s+\d+(?:\.\d+)?\s*(?:[KM]i?B|bytes?)\s+maximum|could\s+not\s+process\s+image"
    r"|image\s+is\s+corrupt|invalid[\s_]image|unsupported[\s_]image|image_too_large"
    r"|image_parse_error",
    re.IGNORECASE,
)


def _image_rejection_text(link: ErrorLink) -> bool:
    return (
        _IMAGE_REJECTION_RE.search(f"{link['message']} {link.get('bodyMessage') or ''}") is not None
    )


_is_image_rejection_link = all_of(status_code_is(400, 413, 422), _image_rejection_text)

_is_context_overflow_link = any_of(
    code_is("context_length_exceeded"),
    all_of(
        status_code_is(400, 413),
        message_matches(
            re.compile(
                r"prompt is too long|exceed context limit|input is too long|maximum context length"
                r"|exceeds the context window|input token count.*exceeds the maximum",
                re.IGNORECASE,
            )
        ),
    ),
)

MODEL_PROVIDER_RULES: tuple[SemanticErrorRule, ...] = (
    SemanticErrorRule(
        id="model-context-overflow",
        name="Model context window exceeded",
        tags=("model-provider", "recoverable"),
        when=_is_context_overflow_link,
        message="The request exceeds the model's context window.",
        hint=(
            "Send a shorter message or start a new session. If this repeats, lower "
            "`compaction.threshold` in `agent.ts` so compaction runs sooner, or shorten the "
            "agent's instructions, tools, or memory."
        ),
    ),
    SemanticErrorRule(
        id="model-image-rejected",
        name="Model provider rejected image input",
        tags=("model-provider", "recoverable"),
        when=_is_image_rejection_link,
        message="The model provider rejected one or more images in the request.",
        hint="Resize or remove the image and try again.",
    ),
    SemanticErrorRule(
        id="model-provider-api-key-missing",
        name="Model provider API key missing",
        tags=("model-provider", "config"),
        when=any_of(
            name_is("LoadAPIKeyError", "AI_LoadAPIKeyError"),
            message_matches(re.compile(r"API key is missing", re.IGNORECASE)),
        ),
        message="The model provider could not load an API key.",
        hint=(
            "Export the provider's API key environment variable (for example "
            "`AI_GATEWAY_API_KEY` or `OPENAI_API_KEY`) and try again."
        ),
    ),
    SemanticErrorRule(
        id="empty-model-response",
        name="Empty model response",
        tags=("model-provider", "transient"),
        when=name_is("EmptyModelResponseError"),
        message=lambda link: link["message"],
    ),
    SemanticErrorRule(
        id="model-response-content-filtered",
        name="Model response filtered",
        tags=("model-provider", "recoverable", "refused"),
        when=name_is("ContentFilteredModelResponseError"),
        message="The model provider filtered this response.",
        hint="Review the request and its context against your model provider's content policy.",
    ),
    SemanticErrorRule(
        id="model-request-cyber-policy-refused",
        name="Model request refused",
        tags=("model-provider", "recoverable", "refused"),
        when=code_is("cyber_policy"),
        message="The model provider refused this request for possible cybersecurity risk.",
        hint="Review the request against your model provider's usage policies.",
    ),
    SemanticErrorRule(
        id="model-request-bio-policy-refused",
        name="Model request refused",
        tags=("model-provider", "recoverable", "refused"),
        when=code_is("bio_policy"),
        message="The model provider refused this request for possible biological risk.",
        hint="Review the request against your model provider's usage policies.",
    ),
    SemanticErrorRule(
        id="model-request-invalid-prompt-refused",
        name="Model request refused",
        tags=("model-provider", "recoverable", "refused"),
        when=code_is("invalid_prompt"),
        message="The model provider refused this request for a possible usage policy violation.",
        hint="Review the request against your model provider's usage policies.",
    ),
    SemanticErrorRule(
        id="model-request-content-filter-refused",
        name="Model request refused",
        tags=("model-provider", "recoverable", "refused"),
        when=code_is("content_filter"),
        message="The model provider's content filter blocked this request.",
        hint="Review the request and its context against your model provider's content policy.",
    ),
    SemanticErrorRule(
        id="model-capability-unsupported",
        name="Model capability not supported",
        tags=("model-provider",),
        when=name_is("AI_UnsupportedFunctionalityError"),
        message=(
            "The selected model does not support a capability this agent uses (a tool type, "
            "modality, or feature)."
        ),
        hint="Remove the unsupported tool or switch to a model that supports it.",
    ),
)
