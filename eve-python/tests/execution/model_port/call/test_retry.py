"""Port of ``execution/model-port/call/retry.test.ts``."""

from typing import Any

import pytest

from eve_python.definitions.harness.stack import run_call_stage, stack_of
from eve_python.execution.core.default_harness import default_eve_harness
from eve_python.execution.model_port.call import retry as retry_module
from eve_python.execution.model_port.call.errors import EmptyModelResponseError
from eve_python.execution.model_port.call.retry import ALLOW_RETRY, STOP_RETRY
from eve_python.execution.model_port.semantic_errors import register_semantic_error_rules
from eve_python.execution.model_port.semantic_errors.rules.gateway import GATEWAY_RULES
from eve_python.execution.model_port.semantic_errors.rules.sandbox import SANDBOX_RULES
from eve_python.execution.model_port.semantic_errors.rules.workflow import WORKFLOW_RULES
from eve_python.harness.session_stream_write_error import SessionStreamWriteError
from eve_python.shared.harness_definition import InternalHarnessCallContext


class _Error(Exception):
    def __init__(self, message: str, *, cause: Any = None, **fields: Any) -> None:
        super().__init__(message)
        self.cause = cause
        if isinstance(cause, BaseException):
            self.__cause__ = cause
        for key, value in fields.items():
            setattr(self, key, value)


def session(**overrides: Any) -> InternalHarnessCallContext:
    return InternalHarnessCallContext(
        **{
            "attempted_max_output_tokens": lambda: None,
            "can_compact_overflow": lambda: False,
            "model_id": "test",
            "purpose": "turn",
            "request": {},
            "request_overflow_compaction": lambda: None,
            "rewrite_history": lambda _transform: None,
            "session_id": "session-alice",
            "turn_id": "turn-1",
            **overrides,
        }
    )


stack = stack_of([{"harness": default_eve_harness, "label": "eve"}])


def busy() -> _Error:
    return _Error("The provider is busy.", isRetryable=True)


@pytest.fixture(autouse=True)
def eve_host_rules() -> Any:
    """eve's test imports ``runtime/register-eve-host``, which registers these rules."""
    unregister = register_semantic_error_rules([*GATEWAY_RULES, *WORKFLOW_RULES, *SANDBOX_RULES])
    yield
    unregister()


@pytest.fixture(autouse=True)
def sleeps(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    calls: list[Any] = []

    async def sleep(ms: float, signal: Any = None) -> None:
        calls.append((ms, signal))

    monkeypatch.setattr(retry_module, "sleep", sleep)
    return calls


class Counted:
    def __init__(self, fn: Any) -> None:
        self.fn = fn
        self.calls = 0

    async def __call__(self, request: Any) -> Any:
        self.calls += 1
        return await self.fn(request)


async def test_doesnt_retry_a_dead_session_stream_even_when_its_cause_reads_as_transient() -> None:
    dead = SessionStreamWriteError(busy())

    async def fail(_request: Any) -> Any:
        raise _Error("The model call failed.", cause=dead)

    call = Counted(fail)
    with pytest.raises(SessionStreamWriteError) as caught:
        await run_call_stage(stack, session(), call)
    assert caught.value is dead
    assert call.calls == 1


async def test_doesnt_retry_a_failure_eves_policies_stop_whatever_another_policy_allows() -> None:
    async def fail(_request: Any) -> Any:
        raise _Error("The request is malformed.")

    call = Counted(fail)
    with pytest.raises(Exception, match="malformed"):
        await run_call_stage(stack, session(retry_policies=[lambda _q: ALLOW_RETRY]), call)
    assert call.calls == 1


async def test_stops_retrying_a_transient_failure_when_a_policy_stops_it() -> None:
    async def fail(_request: Any) -> Any:
        raise busy()

    call = Counted(fail)
    with pytest.raises(Exception, match="busy"):
        await run_call_stage(stack, session(retry_policies=[lambda _q: STOP_RETRY]), call)
    assert call.calls == 1


async def test_retries_a_gateway_stream_timeout_only_once() -> None:
    async def fail(_request: Any) -> Any:
        raise _Error(
            "Stream exceeded maximum duration before function timeout",
            cause={"code": "gateway_stream_timeout", "origin": "gateway"},
        )

    call = Counted(fail)
    with pytest.raises(Exception, match="maximum duration"):
        await run_call_stage(stack, session(), call)
    assert call.calls == 2


async def test_keeps_the_full_retry_budget_for_other_transient_failures() -> None:
    async def fail(_request: Any) -> Any:
        raise busy()

    call = Counted(fail)
    with pytest.raises(Exception, match="busy"):
        await run_call_stage(stack, session(), call)
    assert call.calls == 5


async def test_keeps_an_empty_response_nudge_when_the_nudged_attempt_gets_a_transient_503() -> None:
    requests: list[Any] = []

    async def call(request: Any) -> Any:
        requests.append(request)
        if len(requests) == 1:
            raise EmptyModelResponseError(
                finish_reason="length", reasoning_tail="Check the report."
            )
        if len(requests) == 2:
            raise _Error(
                "The provider is busy.", isRetryable=True, name="AI_APICallError", statusCode=503
            )
        return "The report is ready."

    await run_call_stage(stack, session(), call)
    assert requests[0] == {}
    for nudge in requests[1:]:
        assert nudge["reasoning"] == "low"
        assert "Check the report." in nudge["trailingUserNote"]
    assert len(requests) == 3


async def test_honors_retry_after_headers_on_rate_limited_responses(sleeps: list[Any]) -> None:
    attempts = 0

    async def call(_request: Any) -> Any:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise _Error(
                "Too Many Requests",
                isRetryable=True,
                responseHeaders={"retry-after": "7"},
                statusCode=429,
            )
        return "ok"

    assert await run_call_stage(stack, session(), call) == "ok"
    assert (7_000, None) in sleeps
