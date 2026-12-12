"""Port of ``execution/model-port/call/overflow.test.ts``."""

import json
from typing import Any

from eve_python.execution.model_port.call.errors import is_context_overflow_error


class _Error(Exception):
    def __init__(self, message: str, *, cause: Any = None, **fields: Any) -> None:
        super().__init__(message)
        self.message = message
        self.cause = cause
        if isinstance(cause, BaseException):
            self.__cause__ = cause
        for key, value in fields.items():
            setattr(self, key, value)


def api_call_error(status_code: int, body: dict[str, Any]) -> _Error:
    """The AI SDK's ``APICallError``."""
    return _Error(
        (body.get("error") or {}).get("message") or "Bad Request",
        name="AI_APICallError",
        data=body,
        isRetryable=False,
        requestBodyValues={},
        responseBody=json.dumps(body),
        statusCode=status_code,
        url="https://api.example.com/v1",
    )


def test_recognizes_a_prompt_is_too_long_message() -> None:
    error = api_call_error(
        400,
        {
            "error": {
                "message": "prompt is too long: 208310 tokens > 200000 maximum",
                "type": "invalid_request_error",
            },
            "type": "error",
        },
    )
    assert is_context_overflow_error(error) is True


def test_recognizes_a_context_length_exceeded_code() -> None:
    error = api_call_error(
        400,
        {
            "error": {
                "code": "context_length_exceeded",
                "message": "This model's maximum context length is 128000 tokens. However, your "
                "messages resulted in 130512 tokens.",
                "param": "messages",
                "type": "invalid_request_error",
            }
        },
    )
    assert is_context_overflow_error(error) is True


def test_recognizes_an_input_exceeds_the_context_window_message() -> None:
    error = api_call_error(
        400,
        {
            "error": {
                "code": "context_length_exceeded",
                "message": "Your input exceeds the context window of this model.",
                "type": "invalid_request_error",
            }
        },
    )
    assert is_context_overflow_error(error) is True


def test_recognizes_an_ai_gateway_invalid_request_wrapping_the_providers_rejection() -> None:
    upstream = api_call_error(
        400, {"error": {"message": "prompt is too long: 1000000 tokens > 200000 maximum"}}
    )
    gateway = _Error(
        "Invalid request: prompt is too long: 1000000 tokens > 200000 maximum",
        cause=upstream,
        name="GatewayInvalidRequestError",
        statusCode=400,
        type="invalid_request_error",
    )
    assert is_context_overflow_error(gateway) is True


def test_recognizes_the_exceed_context_limit_wording() -> None:
    error = api_call_error(
        400,
        {
            "error": {
                "message": "input length and `max_tokens` exceed context limit: "
                "188240 + 21333 > 200000",
                "type": "invalid_request_error",
            }
        },
    )
    assert is_context_overflow_error(error) is True


def test_ignores_rate_limits_and_other_rejections() -> None:
    rate_limit = api_call_error(
        429,
        {
            "error": {
                "code": "rate_limit_exceeded",
                "message": "Request too large: Limit 30000, Requested 45000 tokens per min.",
            }
        },
    )
    assert is_context_overflow_error(rate_limit) is False
    assert (
        is_context_overflow_error(
            api_call_error(400, {"error": {"message": "messages: field required"}})
        )
        is False
    )
    assert (
        is_context_overflow_error(api_call_error(401, {"error": {"message": "invalid x-api-key"}}))
        is False
    )
    assert is_context_overflow_error(Exception("socket hang up")) is False
