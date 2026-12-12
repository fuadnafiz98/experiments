"""Port of ``execution/model-port/default-policies.test.ts``."""

import json
from typing import Any

import pytest

from eve_python.context.container import ContextContainer
from eve_python.context.keys import DisabledProviderToolsKey, ModelMaxOutputTokensKey
from eve_python.definitions.harness.stack import run_call_stage, stack_of
from eve_python.execution.core.default_harness import default_eve_harness
from eve_python.execution.model_port.call import retry as retry_module
from eve_python.execution.model_port.call.errors import EmptyModelResponseError
from eve_python.shared.harness_definition import (
    InternalHarnessCallContext,
    define_harness,
    define_internal_harness,
)

MODEL_ID = "anthropic/test-model"


class _Error(Exception):
    def __init__(self, message: str, **fields: Any) -> None:
        super().__init__(message)
        self.message = message
        for key, value in fields.items():
            setattr(self, key, value)


def api_error(message: str, **extra: Any) -> _Error:
    return _Error(
        message, **{"isRetryable": False, "name": "AI_APICallError", "statusCode": 400, **extra}
    )


def make_call_ctx(**overrides: Any) -> InternalHarnessCallContext:
    return InternalHarnessCallContext(
        **{
            "attempted_max_output_tokens": lambda: 32_768,
            "can_compact_overflow": lambda: True,
            "model_id": MODEL_ID,
            "purpose": "turn",
            "request": {},
            "request_overflow_compaction": lambda: None,
            "rewrite_history": lambda _fn: None,
            "session_id": "sess-policy",
            "turn_id": "turn-policy",
            **overrides,
        }
    )


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def sleep(_ms: float, _signal: Any = None) -> None:
        return None

    monkeypatch.setattr(retry_module, "sleep", sleep)


def eve_stack() -> Any:
    return stack_of([{"harness": default_eve_harness, "label": "eve"}])


async def test_degrade_rejected_images_strips_inline_images_and_rewrites_turn_history() -> None:
    image_messages: list[Any] = [
        {
            "content": [
                {"text": "Look at this", "type": "text"},
                {"image": "abc", "mediaType": "image/png", "type": "image"},
            ],
            "role": "user",
        }
    ]
    rewritten: list[Any] = []
    attempts = 0
    seen_requests: list[Any] = []

    def rewrite(fn: Any) -> None:
        rewritten.append(fn(image_messages))

    async def call(req: Any) -> Any:
        nonlocal attempts
        attempts += 1
        seen_requests.append(req)
        if attempts == 1:
            raise api_error("Could not process image: image exceeds 5 MB maximum")
        return "recovered"

    turn_result = await run_call_stage(
        eve_stack(),
        make_call_ctx(
            purpose="turn", request={"messages": image_messages}, rewrite_history=rewrite
        ),
        call,
    )
    assert turn_result == "recovered"
    assert attempts == 2
    assert seen_requests[1].get("strippedImages") is True
    assert "Omitted image" in json.dumps(rewritten[0])

    compaction_rewritten = False
    compaction_attempts = 0

    def mark(_fn: Any) -> None:
        nonlocal compaction_rewritten
        compaction_rewritten = True

    async def compaction_call(_req: Any) -> Any:
        nonlocal compaction_attempts
        compaction_attempts += 1
        if compaction_attempts == 1:
            raise api_error("Could not process image: image exceeds 5 MB maximum")
        return "compacted"

    await run_call_stage(
        eve_stack(),
        make_call_ctx(
            purpose="compaction", request={"messages": image_messages}, rewrite_history=mark
        ),
        compaction_call,
    )
    assert compaction_attempts == 2
    assert compaction_rewritten is False


async def test_lets_a_user_internal_call_layer_intercept_image_errors_before_the_default_poli() -> (
    None
):
    async def custom_call(_ctx: Any, below: Any) -> Any:
        try:
            return await below()
        except Exception as error:
            if "image" in str(error):
                return await below({"extraSystemNote": "custom-resized-image"})
            raise

    custom = define_internal_harness({"call": custom_call})
    stack = stack_of(
        [{"harness": default_eve_harness, "label": "eve"}, {"harness": custom, "label": "user"}]
    )
    calls = 0
    last_req: Any = None

    async def call(req: Any) -> Any:
        nonlocal calls, last_req
        calls += 1
        last_req = req
        if calls == 1:
            raise Exception("Could not process image: image exceeds 5 MB maximum")
        return "resized-ok"

    assert await run_call_stage(stack, make_call_ctx(), call) == "resized-ok"
    assert calls == 2
    assert last_req.get("extraSystemNote") == "custom-resized-image"
    assert "strippedImages" not in last_req


async def test_keeps_a_named_replacement_outside_the_recovery_layers_below_its_slot() -> None:
    order: list[str] = []

    async def replacement(_ctx: Any, below: Any) -> Any:
        order.append("begin replacement")
        try:
            return await below()
        finally:
            order.append("end replacement")

    stack = stack_of(
        [
            {
                "harness": define_internal_harness(
                    {"name": "eve/max-output-tokens", "call": replacement}
                ),
                "label": "user",
            },
            {"harness": default_eve_harness, "label": "eve"},
        ]
    )

    async def call(request: Any) -> Any:
        note = request.get("trailingUserNote")
        order.append("empty attempt" if note is None else "nudged attempt")
        if note is None:
            raise EmptyModelResponseError()
        return "The report is ready."

    await run_call_stage(stack, make_call_ctx(), call)
    assert order == ["begin replacement", "empty attempt", "nudged attempt", "end replacement"]


async def test_adjust_max_output_tokens_lowers_cap_on_rejection_and_persists_it() -> None:
    ctx = ContextContainer()
    calls = 0
    seen: list[Any] = []

    async def call(req: Any) -> Any:
        nonlocal calls
        calls += 1
        seen.append(req.get("maxOutputTokens"))
        if calls == 1:
            raise api_error("max_tokens must be less than or equal to 8192")
        return "ok"

    result = await run_call_stage(
        eve_stack(), make_call_ctx(attempted_max_output_tokens=lambda: 32_768, store=ctx), call
    )
    assert result == "ok"
    assert seen == [None, 8192]
    assert (ctx.get(ModelMaxOutputTokensKey) or {}).get(MODEL_ID) == 8192


_UNSUPPORTED_BODY = {
    "error": {
        "message": "Invalid value: 'web_search_call.action.sources'. Supported values are: "
        "'reasoning.encrypted_content'.",
        "param": "include",
    }
}


async def test_strip_unsupported_provider_tools_removes_rejected_tool_and_persists_it_per_mod() -> (
    None
):
    ctx = ContextContainer()
    calls = 0
    last_req: Any = None

    async def call(req: Any) -> Any:
        nonlocal calls, last_req
        calls += 1
        last_req = req
        if calls == 1:
            raise api_error(
                _UNSUPPORTED_BODY["error"]["message"],
                data=_UNSUPPORTED_BODY,
                responseBody=json.dumps(_UNSUPPORTED_BODY),
            )
        return "ok"

    assert await run_call_stage(eve_stack(), make_call_ctx(store=ctx), call) == "ok"
    assert calls == 2
    assert "web_search" in last_req["disabledProviderTools"]
    assert "web_search" in (ctx.get(DisabledProviderToolsKey) or {})[MODEL_ID]


async def test_nudges_reasoning_only_length_responses_with_low_reasoning_and_the_reasoning_ta() -> (
    None
):
    calls = 0
    last_req: Any = None

    async def call(req: Any) -> Any:
        nonlocal calls, last_req
        calls += 1
        last_req = req
        if calls == 1:
            raise EmptyModelResponseError(finish_reason="length", reasoning_tail="almost there")
        return "done"

    assert await run_call_stage(eve_stack(), make_call_ctx(), call) == "done"
    assert calls == 2
    assert last_req["reasoning"] == "low"
    assert "almost there" in last_req["trailingUserNote"]


async def test_compact_on_overflow_requests_overflow_compaction_once_and_retries() -> None:
    compacted = 0
    calls = 0

    def request_overflow() -> None:
        nonlocal compacted
        compacted += 1

    async def call(_req: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise api_error("prompt is too long: 250000 tokens > 200000 maximum")
        return "compacted-ok"

    result = await run_call_stage(
        eve_stack(), make_call_ctx(request_overflow_compaction=request_overflow), call
    )
    assert result == "compacted-ok"
    assert compacted == 1
    assert calls == 2


async def test_caps_empty_response_nudges_across_a_max_output_token_recovery() -> None:
    nudges: list[Any] = []
    caps: list[Any] = []
    empty = EmptyModelResponseError()

    async def call(request: Any) -> Any:
        nudges.append(request.get("trailingUserNote"))
        caps.append(request.get("maxOutputTokens"))
        if len(caps) == 4:
            raise api_error("max_tokens must be less than or equal to 8192")
        raise empty

    with pytest.raises(EmptyModelResponseError) as caught:
        await run_call_stage(eve_stack(), make_call_ctx(), call)
    assert caught.value is empty
    assert caps == [None, None, None, None, 8192]
    assert len([nudge for nudge in nudges if nudge is not None]) == 3


async def test_does_not_remove_provider_tools_when_the_empty_response_nudge_is_rejected() -> None:
    store = ContextContainer()
    rejected = api_error(
        _UNSUPPORTED_BODY["error"]["message"],
        data=_UNSUPPORTED_BODY,
        responseBody=json.dumps(_UNSUPPORTED_BODY),
    )
    calls = 0

    async def call(_req: Any) -> Any:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise EmptyModelResponseError()
        raise rejected

    with pytest.raises(_Error) as caught:
        await run_call_stage(eve_stack(), make_call_ctx(store=store), call)
    assert caught.value is rejected
    assert calls == 2
    assert store.get(DisabledProviderToolsKey) is None


async def test_disables_only_image_degradation_with_disable_eve_degrade_images() -> None:
    stack = stack_of(
        [
            {"harness": define_harness({"disable": ["eve/degrade-images"]}), "label": "user"},
            {"harness": default_eve_harness, "label": "eve"},
        ]
    )
    requests: list[Any] = []
    rejected = api_error("Could not process image: image exceeds 5 MB maximum")

    async def call(request: Any) -> Any:
        requests.append(request)
        if len(requests) == 1:
            raise api_error("max_tokens must be less than or equal to 8192")
        raise rejected

    with pytest.raises(_Error) as caught:
        await run_call_stage(stack, make_call_ctx(), call)
    assert caught.value is rejected
    assert requests == [{}, {"maxOutputTokens": 8192}]
