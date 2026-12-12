"""Classifying and describing model call errors.

Port of ``execution/model-port/call/errors.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable
from typing import Any, Literal, TypedDict

from eve_python.execution.model_port.semantic_errors import (
    ErrorLink,
    ErrorSignals,
    SemanticErrorSummary,
    extract_error_signals,
    summarize_known_error,
    summarize_known_error_signals,
)
from eve_python.harness.turn_cancellation import is_turn_cancellation
from eve_python.shared.authorization_errors import (
    ScopedAuthorization,
    is_scoped_authorization_required_error,
)
from eve_python.shared.errors import to_error, to_error_message, walk_cause_chain
from eve_python.shared.guards import is_object

_RESPONSE_BODY_SNIPPET_LIMIT = 1_000
_API_ERROR_SUMMARY_LIMIT = 800
_GATEWAY_MODEL_REQUEST_REJECTED_MESSAGE = (
    "AI Gateway rejected the model request before the agent produced a response."
)

_RETRYABLE_GATEWAY_TYPES = frozenset({"overloaded_error", "rate_limit_exceeded", "timeout_error"})
_TERMINAL_GATEWAY_TYPES = frozenset(
    {"authentication_error", "invalid_request_error", "model_not_found"}
)
_UNINFORMATIVE_MESSAGES = frozenset(
    {"[object Object]", "AI_APICallError", "Bad Request", "Internal Server Error"}
)


def _group(pattern: str) -> Callable[[str], str | None]:
    compiled = re.compile(pattern, re.IGNORECASE)

    def match(text: str) -> str | None:
        found = compiled.search(text)
        return None if found is None else found.group(1)

    return match


_UNSUPPORTED_PROVIDER_TOOL_MATCHERS: tuple[Callable[[str], str | None], ...] = (
    _group(r"tool type ['\"]([\w.-]+)['\"] is not supported"),
    _group(r"Input tag ['\"]([\w.-]+)['\"] found using ['\"]type['\"] does not match"),
    _group(r"Invalid value: ['\"]([\w.-]+)['\"]"),
    lambda text: (
        "web_search"
        if re.search(r"web search is not supported for this request", text, re.IGNORECASE)
        else None
    ),
)


class UpstreamRejectionSummary(TypedDict):
    name: str
    message: str


class _ModelCallErrorSignals(TypedDict, total=False):
    apiCallError: bool
    apiErrorMessage: str | None
    gatewayName: str | None
    gatewayType: str | None
    generationId: str | None
    responseBodySnippet: str | None
    statusCode: int | None
    upstreamMessage: str | None
    upstreamStatusCode: int | None
    upstreamType: str | None


_DETAIL_KEYS = (
    "apiErrorMessage",
    "gatewayName",
    "gatewayType",
    "statusCode",
    "generationId",
    "upstreamStatusCode",
    "upstreamType",
    "upstreamMessage",
    "responseBodySnippet",
)


class _MaskedByokFailure(TypedDict):
    message: str | None
    transient: bool


def _read_masked_byok_failure(signals: ErrorSignals) -> _MaskedByokFailure | None:
    for link in signals["chain"]:
        for body in link.get("bodies") or []:
            masked = _read_masked_byok_failure_from_body(body)
            if masked is not None:
                return masked
    return None


def _read_masked_byok_failure_from_body(body: Any) -> _MaskedByokFailure | None:
    routing = _read_object_field(
        _read_object_field(_read_object_field(body, "providerMetadata"), "gateway"), "routing"
    )
    model_attempts = None if routing is None else routing.get("modelAttempts")
    last_model_attempt = (
        model_attempts[-1] if isinstance(model_attempts, list) and model_attempts else None
    )
    provider_attempts = (
        last_model_attempt.get("providerAttempts") if is_object(last_model_attempt) else None
    )
    if not isinstance(provider_attempts, list) or len(provider_attempts) < 2:
        return None
    last = provider_attempts[-1]
    provider = _read_string_field(last, "provider")
    if (
        not is_object(last)
        or last.get("success") is not False
        or last.get("credentialType") != "system"
        or not provider
    ):
        return None
    for index in range(len(provider_attempts) - 2, -1, -1):
        attempt = provider_attempts[index]
        if (
            is_object(attempt)
            and attempt.get("success") is False
            and attempt.get("credentialType") == "byok"
            and attempt.get("provider") == provider
        ):
            raw_status = attempt.get("statusCode")
            status = (
                raw_status
                if isinstance(raw_status, (int, float)) and not isinstance(raw_status, bool)
                else None
            )
            error_text = _read_string_field(attempt, "error")
            return {
                "message": (error_text.strip() if error_text is not None else "") or None,
                "transient": status is None
                or not math.isfinite(status)
                or status <= 0
                or _is_retryable_http_status(int(status)),
            }
    return None


class ModelCallErrorDescription(TypedDict):
    message: str
    refused: bool
    rejection: UpstreamRejectionSummary | None
    summary: SemanticErrorSummary | None


def describe_model_call_error(error: Any) -> ModelCallErrorDescription:
    signals = extract_error_signals(error)
    masked = _read_masked_byok_failure(signals)
    known = summarize_known_error_signals(signals)
    summary = known if masked is None or masked["message"] is None else None
    rejection = (
        _extract_upstream_rejection(signals, None if masked is None else masked["message"])
        if summary is None
        else None
    )
    message = (
        summary["message"]
        if summary is not None
        else rejection["message"]
        if rejection is not None
        else to_error_message(error)
    )
    refused = (masked is None or masked["transient"] is not True) and (
        known is not None and "refused" in known["tags"]
    )
    return {"message": message, "refused": refused, "rejection": rejection, "summary": summary}


def extract_upstream_rejection_message(error: Any) -> UpstreamRejectionSummary | None:
    signals = extract_error_signals(error)
    masked = _read_masked_byok_failure(signals)
    return _extract_upstream_rejection(signals, None if masked is None else masked["message"])


def _extract_upstream_rejection(
    signals: ErrorSignals, masked_message: str | None = None
) -> UpstreamRejectionSummary | None:
    model_signals = _read_model_call_signals(signals)
    if masked_message is not None:
        return {
            "name": _upstream_rejection_name(model_signals),
            "message": _truncate_snippet(masked_message, _API_ERROR_SUMMARY_LIMIT),
        }
    status = model_signals.get("statusCode")
    if _is_transient_http_status(
        status if status is not None else model_signals.get("upstreamStatusCode")
    ):
        return None
    api_error_message = model_signals.get("apiErrorMessage")
    if api_error_message is not None:
        return {"name": _upstream_rejection_name(model_signals), "message": api_error_message}
    if model_signals.get("statusCode") == 400 and _is_gateway_error_signal(model_signals):
        return {
            "name": "AI Gateway model request rejected",
            "message": _GATEWAY_MODEL_REQUEST_REJECTED_MESSAGE,
        }
    fallback = _format_api_call_error_fallback(model_signals)
    return (
        None
        if fallback is None
        else {"name": _upstream_rejection_name(model_signals), "message": fallback}
    )


def _upstream_rejection_name(signals: _ModelCallErrorSignals) -> str:
    return (
        "AI Gateway model request rejected"
        if _is_gateway_error_signal(signals)
        else "Model provider API error"
    )


def _is_transient_http_status(status: int | None) -> bool:
    return status == 408 or status == 429 or (status is not None and status >= 500)


def _is_retryable_http_status(status: int) -> bool:
    return status in (408, 409, 429) or status >= 500


def extract_unsupported_provider_tool_types(error: Any) -> list[str]:
    found: dict[str, None] = {}
    for link in extract_error_signals(error)["chain"]:
        bodies = link.get("bodies")
        if bodies is not None and len(bodies) > 0:
            for body in bodies:
                _collect_unsupported_tool_types_from_value(body, found)
        elif link.get("responseBody") is not None:
            _collect_unsupported_tool_types(link["responseBody"], found)
    return list(found)


def _collect_unsupported_tool_types(text: str, out: dict[str, None]) -> None:
    for match in _UNSUPPORTED_PROVIDER_TOOL_MATCHERS:
        type_ = match(text)
        if type_ is not None:
            out[type_] = None


def _collect_unsupported_tool_types_from_value(value: Any, out: dict[str, None]) -> None:
    if value is None:
        return
    if isinstance(value, str):
        _collect_unsupported_tool_types(value, out)
    elif isinstance(value, list):
        for entry in value:
            _collect_unsupported_tool_types_from_value(entry, out)
    elif is_object(value):
        for entry in value.values():
            _collect_unsupported_tool_types_from_value(entry, out)


def extract_model_call_error_details(error: Any) -> dict[str, Any]:
    model_signals = _read_model_call_signals(extract_error_signals(error))
    details: dict[str, Any] = {}
    if isinstance(error, ContentFilteredModelResponseError):
        details["finishReason"] = "content-filter"
        if error.generation_id:
            details["generationId"] = error.generation_id
    for key in _DETAIL_KEYS:
        value = model_signals.get(key)
        if (isinstance(value, str) and len(value) > 0) or (
            isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
        ):
            details[key] = value
    return details


_MAX_TOKENS_FIELD_RE = re.compile(
    r"\b(?:max_tokens|max_completion_tokens|max_output_tokens|maxOutputTokens)\b", re.IGNORECASE
)
_OUTPUT_TOKENS_RE = re.compile(r"\boutput tokens?\b", re.IGNORECASE)
_MAX_ALLOWED_RE = re.compile(
    r"(?:<=|maximum(?:\s+of)?|at most|limit(?:\s+of)?|cannot exceed|must be less than or equal to"
    r"|max(?:imum)?\s+value\s+is|up to)\s*([0-9,]+)",
    re.IGNORECASE,
)


def extract_max_output_tokens_rejection(error: Any) -> dict[str, Any] | None:
    """``{"rejected": True, "maxAllowed"?: int}``, or ``None``."""
    model_signals = _read_model_call_signals(extract_error_signals(error))
    status = model_signals.get("statusCode")
    if status is None:
        status = model_signals.get("upstreamStatusCode")
    if status != 400 and status != 422:
        return None
    text = " ".join(
        value
        for value in (
            str(error) if isinstance(error, BaseException) else None,
            model_signals.get("apiErrorMessage"),
            model_signals.get("upstreamMessage"),
            model_signals.get("responseBodySnippet"),
        )
        if value is not None and len(value) > 0
    )
    if _MAX_TOKENS_FIELD_RE.search(text) is None and _OUTPUT_TOKENS_RE.search(text) is None:
        return None
    match = _MAX_ALLOWED_RE.search(text)
    parsed: int | None = None
    if match is not None:
        digits = match.group(1).replace(",", "")
        if digits.isdigit():
            parsed = int(digits)
    out: dict[str, Any] = {"rejected": True}
    if parsed is not None and parsed >= 256:
        out["maxAllowed"] = parsed
    return out


class EmptyModelResponseError(Exception):
    def __init__(
        self,
        *,
        cause: Any = None,
        finish_reason: str | None = None,
        reasoning_tail: str | None = None,
    ) -> None:
        super().__init__("The model did not return a response. Please try again.")
        self.name = "EmptyModelResponseError"
        self.cause = cause
        if isinstance(cause, BaseException):
            self.__cause__ = cause
        self.finish_reason = finish_reason
        self.reasoning_tail = reasoning_tail


class ModelStreamStalledError(Exception):
    is_retryable = True
    isRetryable = True

    def __init__(self, *, cause: Any) -> None:
        super().__init__("The model stopped responding. Please try again.")
        self.name = "ModelStreamStalledError"
        self.cause = cause
        if isinstance(cause, BaseException):
            self.__cause__ = cause


class ContentFilteredModelResponseError(Exception):
    def __init__(self, generation_id: str | None = None) -> None:
        super().__init__("The model provider filtered this response.")
        self.name = "ContentFilteredModelResponseError"
        self.generation_id = generation_id


def normalize_model_stream_error(raw: Any) -> BaseException:
    error = to_error(raw)
    if error is raw:
        return error
    error.cause = raw  # type: ignore[attr-defined]
    return error


def is_no_output_generated_error(error: Any) -> bool:
    return any(
        link.get("name") == "AI_NoOutputGeneratedError"
        for link in extract_error_signals(error)["chain"]
    )


type ModelCredentialFailureCode = Literal[
    "MODEL_AUTHORIZATION_FAILED", "MODEL_CREATE_FAILED", "MODEL_CREDENTIAL_FAILED"
]


class ModelCredentialFailure(Exception):
    def __init__(
        self, code: ModelCredentialFailureCode, scoped: ScopedAuthorization, cause: Any
    ) -> None:
        super().__init__(f"{code}: {scoped['scope']}")
        self.name = "ModelCredentialFailure"
        self.code = code
        self.scoped = scoped
        self.cause = cause
        if isinstance(cause, BaseException):
            self.__cause__ = cause


def credential_error_in(error: Any) -> BaseException | None:
    """The ``ModelCredentialFailure`` or ``ScopedAuthorizationRequiredError`` in the chain."""
    for current in walk_cause_chain(error):
        if isinstance(current, ModelCredentialFailure):
            return current
        if is_scoped_authorization_required_error(current):
            assert isinstance(current, BaseException)
            return current
    return None


def rejects_credential(error: Any) -> bool:
    return _read_model_call_signals(extract_error_signals(error)).get("statusCode") == 401


def refuses_only_the_caller(error: Any, per_user_model: bool) -> bool:
    status = _read_model_call_signals(extract_error_signals(error)).get("statusCode")
    return per_user_model and status is not None and 400 <= status < 500


def classify_model_call_error(error: Any) -> Literal["retry", "recoverable", "terminal"]:
    if is_turn_cancellation(error) or credential_error_in(error) is not None:
        return "terminal"
    if isinstance(error, EmptyModelResponseError):
        return "recoverable"

    signals = extract_error_signals(error)
    masked = _read_masked_byok_failure(signals)
    if masked is not None and masked["transient"] is True:
        return "retry"

    summary = summarize_known_error_signals(signals)
    if summary is not None and "recoverable" in summary["tags"]:
        return "recoverable"
    if summary is not None and "config" in summary["tags"]:
        return "terminal"
    if summary is not None and "transient" in summary["tags"]:
        return "retry"

    if any(link.get("isRetryable") is True for link in signals["chain"]):
        return "retry"
    if len(signals["chain"]) > 0 and signals["chain"][0].get("name") == "AI_TypeValidationError":
        return "retry"

    model_signals = _read_model_call_signals(signals)
    if model_signals.get("statusCode") == 402:
        return "recoverable"
    upstream_type = model_signals.get("upstreamType")
    if upstream_type is not None and upstream_type in _RETRYABLE_GATEWAY_TYPES:
        return "retry"
    if (
        (upstream_type is not None and upstream_type in _TERMINAL_GATEWAY_TYPES)
        or model_signals.get("gatewayType") == "invalid_request_error"
        or model_signals.get("gatewayName") == "GatewayInvalidRequestError"
    ):
        return "terminal"

    status = model_signals.get("statusCode")
    if status is not None:
        if _is_retryable_http_status(status):
            return "retry"
        if _is_ambiguous_gateway_internal_bad_request(model_signals):
            return "recoverable"
        if 400 <= status < 500:
            return "terminal"
    return "recoverable"


def _read_model_call_signals(signals: ErrorSignals) -> _ModelCallErrorSignals:
    chain = signals["chain"]
    gateway_link = next(
        (
            link
            for link in chain
            if (link.get("name") or "").startswith("Gateway")
            or (link.get("ownType") or "").endswith("_error")
            or link.get("ownType") == "rate_limit_exceeded"
        ),
        None,
    )
    upstream_link = next(
        (
            link
            for link in chain
            if link.get("name") == "AI_APICallError"
            or link.get("responseBody") is not None
            or len(link.get("bodies") or []) > 0
            or link.get("hasRequestBody") is True
        ),
        None,
    )
    upstream_body = _read_upstream_body(upstream_link)
    any_status = next(
        (link["statusCode"] for link in chain if link.get("statusCode") is not None), None
    )
    gateway_status = None if gateway_link is None else gateway_link.get("statusCode")
    upstream_status = None if upstream_link is None else upstream_link.get("statusCode")
    api_error_message = None if upstream_body is None else upstream_body["apiErrorMessage"]
    if api_error_message is None:
        api_error_message = _first_informative_api_message(
            [None if upstream_link is None else upstream_link["message"]]
        )
    generation_id = None if gateway_link is None else gateway_link.get("generationId")
    if generation_id is None and upstream_body is not None:
        generation_id = upstream_body["generationId"]
    response_body = None if upstream_link is None else upstream_link.get("responseBody")
    return {
        "apiCallError": upstream_link is not None,
        "apiErrorMessage": api_error_message,
        "gatewayName": None if gateway_link is None else gateway_link.get("name"),
        "gatewayType": None if gateway_link is None else gateway_link.get("ownType"),
        "generationId": generation_id,
        "responseBodySnippet": None
        if response_body is None
        else _truncate_snippet(response_body, _RESPONSE_BODY_SNIPPET_LIMIT),
        "statusCode": gateway_status
        if gateway_status is not None
        else upstream_status
        if upstream_status is not None
        else any_status,
        "upstreamMessage": None if upstream_body is None else upstream_body["message"],
        "upstreamStatusCode": upstream_status,
        "upstreamType": None if upstream_body is None else upstream_body["type"],
    }


def _read_upstream_body(link: ErrorLink | None) -> dict[str, Any] | None:
    for body in (link or {}).get("bodies") or []:  # type: ignore[call-overload]
        if not is_object(body):
            continue
        error = _read_object_field(body, "error")
        generation_id = _read_string_field(body, "generationId")
        message = _read_string_field(error, "message")
        if message is None:
            message = _read_string_field(body, "message")
        type_ = _read_string_field(error, "type")
        if type_ is None:
            type_ = _read_string_field(body, "type")
        api_error_message = _first_informative_api_message(
            [
                message,
                *_read_nested_api_error_messages(error),
                *_read_nested_api_error_messages(body),
            ]
        )
        if (
            message is not None
            or type_ is not None
            or generation_id is not None
            or api_error_message is not None
        ):
            return {
                "apiErrorMessage": api_error_message,
                "generationId": generation_id,
                "message": message,
                "type": type_,
            }
    return None


def _read_string_field(value: Any, key: str) -> str | None:
    if not is_object(value):
        return None
    field = value.get(key)
    return field if isinstance(field, str) and len(field) > 0 else None


def _read_object_field(value: Any, key: str) -> dict[str, Any] | None:
    if not is_object(value):
        return None
    field = value.get(key)
    return field if is_object(field) else None


def _read_nested_api_error_messages(value: Any) -> list[str]:
    if not is_object(value):
        return []
    out: list[str] = []
    for key in ("message", "error_description"):
        field = _read_string_field(value, key)
        if field is not None:
            out.append(field)
    _append_nested_api_field_messages(out, value.get("error"))
    _append_nested_api_field_messages(out, value.get("code"))
    return out


def _append_nested_api_field_messages(out: list[str], value: Any) -> None:
    if isinstance(value, str):
        if len(value) > 0:
            out.append(value)
        return
    if not is_object(value):
        return
    for key in ("message", "error", "description", "error_description"):
        field = _read_string_field(value, key)
        if field is not None:
            out.append(field)
    _append_nested_api_field_messages(out, value.get("error"))


def _first_informative_api_message(messages: list[str | None]) -> str | None:
    for message in messages:
        if message is not None and _is_informative_api_message(message):
            return _truncate_snippet(message, _API_ERROR_SUMMARY_LIMIT)
    return None


def _is_informative_api_message(message: str) -> bool:
    normalized = message.strip()
    return len(normalized) > 0 and normalized not in _UNINFORMATIVE_MESSAGES


def _format_api_call_error_fallback(signals: _ModelCallErrorSignals) -> str | None:
    if not signals.get("apiCallError"):
        return None
    status = signals.get("statusCode")
    if status is None:
        status = signals.get("upstreamStatusCode")
    body = signals.get("responseBodySnippet")
    upstream_type = signals.get("upstreamType")
    type_ = (
        upstream_type
        if upstream_type is not None and _is_informative_api_message(upstream_type)
        else None
    )
    if status is None and body is None and type_ is None:
        return None
    qualifiers = ", ".join(
        part for part in (None if status is None else f"HTTP {status}", type_) if part is not None
    )
    prefix = (
        "Model provider API request failed"
        if len(qualifiers) == 0
        else f"Model provider API request failed ({qualifiers})"
    )
    return f"{prefix}." if body is None else f"{prefix}: {body}"


def _is_gateway_error_signal(signals: _ModelCallErrorSignals) -> bool:
    return signals.get("gatewayName") is not None or signals.get("gatewayType") is not None


def _is_ambiguous_gateway_internal_bad_request(signals: _ModelCallErrorSignals) -> bool:
    upstream_type = signals.get("upstreamType")
    return (
        signals.get("statusCode") == 400
        and (
            signals.get("gatewayName") == "GatewayInternalServerError"
            or signals.get("gatewayType") == "internal_server_error"
        )
        and (upstream_type is None or upstream_type == "internal_server_error")
    )


def _truncate_snippet(value: str, max_length: int) -> str:
    return value if len(value) <= max_length else f"{value[:max_length]}...<truncated>"


def is_context_overflow_error(error: Any) -> bool:
    summary = summarize_known_error(error)
    return summary is not None and summary["id"] == "model-context-overflow"


def is_image_rejection_error(error: Any) -> bool:
    summary = summarize_known_error(error)
    return summary is not None and summary["id"] == "model-image-rejected"
