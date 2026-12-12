"""Port of ``harness/workflow-stream-error.test.ts``."""

from eve_python.harness.workflow_stream_error import extract_workflow_stream_write_error_details


class _Error(Exception):
    def __init__(self, message: str, *, cause: object = None, **fields: object) -> None:
        super().__init__(message)
        self.cause = cause
        for key, value in fields.items():
            setattr(self, key, value)


def test_parses_status_url_and_vercel_headers_from_the_timeout_signature() -> None:
    error = _Error(
        "Stream write failed: HTTP 504 (PUT https://vercel-workflow.com/api/v2/runs/wrun_x/stream/strm_x_user; "  # noqa: E501
        "x-vercel-id=iad1:iad1::jgpkw-1780499981373-7a2add4f423f; "
        "x-vercel-error=FUNCTION_INVOCATION_TIMEOUT): An error occurred with your deployment"
    )
    assert extract_workflow_stream_write_error_details(error) == {
        "operation": "write",
        "statusCode": 504,
        "url": "https://vercel-workflow.com/api/v2/runs/wrun_x/stream/strm_x_user",
        "vercelId": "iad1:iad1::jgpkw-1780499981373-7a2add4f423f",
        "vercelError": "FUNCTION_INVOCATION_TIMEOUT",
    }


def test_parses_the_stream_close_variant() -> None:
    assert extract_workflow_stream_write_error_details(
        _Error("Stream close failed: HTTP 500 (PUT https://vercel-workflow.com/x): boom")
    ) == {"operation": "close", "statusCode": 500, "url": "https://vercel-workflow.com/x"}


def test_parses_through_a_wrapped_cause_chain() -> None:
    cause = _Error("Stream write failed: HTTP 502 (PUT https://vercel-workflow.com/y): bad")
    wrapper = _Error("emit failed", cause=cause)
    details = extract_workflow_stream_write_error_details(wrapper)
    assert details is not None and details["statusCode"] == 502


def test_returns_operation_only_when_no_request_context_is_present() -> None:
    assert extract_workflow_stream_write_error_details(_Error("Stream write failed: HTTP 503")) == {
        "operation": "write",
        "statusCode": 503,
    }


def test_returns_null_for_genuine_model_call_errors() -> None:
    assert extract_workflow_stream_write_error_details(_Error("model overloaded")) is None
    gateway_like = _Error("AI Gateway rejected the model request", statusCode=504)
    assert extract_workflow_stream_write_error_details(gateway_like) is None


def test_returns_null_for_stream_read_fetch_failures() -> None:
    assert (
        extract_workflow_stream_write_error_details(_Error("Failed to fetch stream: 504")) is None
    )


def test_returns_null_for_non_error_inputs() -> None:
    assert extract_workflow_stream_write_error_details(None) is None
    assert extract_workflow_stream_write_error_details("Stream write failed: HTTP 504") is None
    assert extract_workflow_stream_write_error_details(504) is None
