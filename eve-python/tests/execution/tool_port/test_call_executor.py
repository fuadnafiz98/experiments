"""Port of ``execution/tool-port/call-executor.test.ts``."""

from typing import Any

import pytest

from eve_python.approval.definition import ApprovalConfiguration
from eve_python.context.container import ContextContainer, context_storage
from eve_python.context.keys import SessionKey
from eve_python.execution.tool_port.call_executor import execute_inline_calls, execute_tool_call
from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.harness.publication import events_of
from eve_python.testing.matchers import match_object
from eve_python.tools.schema import define_json_schema


class Calls:
    def __init__(self, fn: Any = None) -> None:
        self.calls: list[tuple[Any, ...]] = []
        self.fn = fn

    def __call__(self, *args: Any) -> Any:
        self.calls.append(args)
        return None if self.fn is None else self.fn(*args)


def _ctx() -> ContextContainer:
    ctx = ContextContainer()
    ctx.set(
        SessionKey,
        {
            "auth": {"current": None, "initiator": None},
            "sessionId": "session-1",
            "turn": {"id": "turn_0", "sequence": 0},
        },
    )
    return ctx


def _schema() -> Any:
    return define_json_schema({"type": "object"})


async def _inline(
    ctx: ContextContainer, tools: dict[str, Any], tool_calls: list[dict[str, Any]], **options: Any
) -> Any:
    async def publish(_publication: Any, _messages: Any = None) -> None:
        return None

    kwargs: dict[str, Any] = {
        "ctx": ctx,
        "abort_signal": None,
        "approval_memory": {"pending": [], "remembered": {}},
        "before_execute": lambda: None,
        "excluded_call_ids": set(),
        "messages": [],
        "publish": publish,
        "tool_calls": tool_calls,
        "tools": tools,
        **options,
    }
    return await execute_inline_calls(**kwargs)


def _collector() -> tuple[list[dict[str, Any]], Any]:
    events: list[dict[str, Any]] = []

    async def publish(publication: Any, _messages: Any = None) -> None:
        events.extend(events_of(publication))

    return events, publish


@pytest.mark.parametrize(
    ("status", "outcome"),
    [
        (None, "run"),
        (False, "run"),
        (True, "ask"),
        ("not-applicable", "run"),
        ("approved", "run"),
        ("denied", "deny"),
        ("user-approval", "ask"),
        ({"type": "not-applicable"}, "run"),
        ({"type": "approved", "reason": "Within the team's policy."}, "run"),
        ({"type": "denied", "reason": "Outside the team's policy."}, "deny"),
        ({"type": "user-approval"}, "ask"),
    ],
)
async def test_preserves_policy_return_and_records_the_decision(status: Any, outcome: str) -> None:
    execute = Calls(lambda *_: "saved")
    ctx = _ctx()
    events, publish = _collector()
    tools = {
        "save": HarnessToolDefinition(
            name="save",
            description="Save notes",
            input_schema=_schema(),
            execute=execute,
            approval=lambda _context: status,
        )
    }
    results = await context_storage.run(
        ctx,
        lambda: _inline(
            ctx,
            tools,
            [{"input": {}, "toolCallId": "call-1", "toolName": "save", "type": "tool-call"}],
            publish=publish,
        ),
    )
    assert len(execute.calls) == (1 if outcome == "run" else 0)
    assert len(results["approvals"]) == (1 if outcome == "ask" else 0)
    reason = status.get("reason") if isinstance(status, dict) else None
    if outcome == "run":
        type = status["type"] if isinstance(status, dict) else status
        started = next(e for e in events if e["type"] == "call.started")
        assert started["data"].get("clearedBy") == (
            {"policy": "approval"} if type == "approved" else None
        )
        assert results["parts"][0]["output"] == {"type": "text", "value": "saved"}
    elif outcome == "deny":
        output = results["parts"][0]["output"]
        assert output["type"] == "execution-denied" and output.get("reason") == reason
        assert "call.started" not in [e["type"] for e in events]
        match_object(
            next(e for e in events if e["type"] == "call.settled")["data"],
            {
                "cause": {"policy": "approval"},
                "outcome": "rejected",
                "output": {"code": "TOOL_EXECUTION_DENIED", "tool": {"result": "not_run"}},
            },
        )


@pytest.mark.parametrize("status", [None, "allow", {"type": "approved", "reason": 123}])
async def test_fails_closed_for_an_invalid_javascript_approval_return(status: Any) -> None:
    if status is None:
        pytest.skip(
            "Python None is both undefined and null; an undefined return means not-applicable"
        )
    execute = Calls()
    ctx = _ctx()
    tools = {
        "save": HarnessToolDefinition(
            name="save",
            description="Save notes",
            input_schema=_schema(),
            execute=execute,
            approval=lambda _context: status,
        )
    }
    result = await context_storage.run(
        ctx,
        lambda: _inline(
            ctx,
            tools,
            [{"input": {}, "toolCallId": "call-1", "toolName": "save", "type": "tool-call"}],
        ),
    )
    assert execute.calls == []
    assert result["parts"][0]["output"]["type"] == "error-text"


async def test_asks_with_the_tool_s_approval_prompt_and_styled_approve_and_deny_options() -> None:
    async def sent(_input: Any, _options: Any) -> str:
        return "sent"

    send_payment = HarnessToolDefinition(
        name="send_payment",
        description="Send a payment.",
        input_schema=_schema(),
        execute=sent,
        approval=ApprovalConfiguration(
            prompt=lambda c: f"Send ${c['input']['amount']} to {c['input']['recipient']}?",
            request=lambda _c: "user-approval",
        ),
    )
    ctx = _ctx()
    results = await context_storage.run(
        ctx,
        lambda: _inline(
            ctx,
            {"send_payment": send_payment},
            [
                {
                    "input": {"amount": 125, "recipient": "Ada"},
                    "toolCallId": "call-1",
                    "toolName": "send_payment",
                    "type": "tool-call",
                }
            ],
        ),
    )
    assert [ask["request"]["prompt"] for ask in results["approvals"]] == ["Send $125 to Ada?"]
    assert results["approvals"][0]["request"]["options"] == [
        {"id": "approve", "label": "Approve", "style": "primary"},
        {"id": "deny", "label": "Deny", "style": "danger"},
    ]


class QuotaError(Exception):
    pass


async def test_keeps_a_thrown_tool_error_s_name_in_the_durable_call_ending() -> None:
    events, publish = _collector()

    async def lookup(_input: Any, _options: Any) -> Any:
        raise QuotaError("quota exceeded")

    await _inline(
        ContextContainer(),
        {
            "lookup": HarnessToolDefinition(
                name="lookup",
                description="Look up a record",
                input_schema=_schema(),
                execute=lookup,
            )
        },
        [{"input": {}, "toolCallId": "call-1", "toolName": "lookup", "type": "tool-call"}],
        publish=publish,
    )
    match_object(
        next(e for e in events if e["type"] == "call.settled")["data"],
        {"error": {"name": "QuotaError", "message": "quota exceeded"}, "outcome": "failed"},
    )


@pytest.mark.parametrize("failure_at", ["policy", "prompt"])
async def test_settles_a_broken_deferred_failure_without_losing_a_sibling_s_result(
    failure_at: str,
) -> None:
    events, publish = _collector()

    def broken_policy(_context: Any) -> Any:
        raise Exception("Approval service unavailable")

    def broken_prompt(_context: Any) -> Any:
        raise Exception("Approval prompt unavailable")

    deferred = HarnessToolDefinition(
        name="schedule",
        description="Schedule work",
        input_schema=_schema(),
        workflow_id="schedule-workflow",
        approval=broken_policy
        if failure_at == "policy"
        else ApprovalConfiguration(request=lambda _c: "user-approval", prompt=broken_prompt),
    )

    async def saved(_input: Any, _options: Any) -> str:
        return "saved"

    result = await _inline(
        ContextContainer(),
        {
            "schedule": deferred,
            "save": HarnessToolDefinition(
                name="save", description="Save notes", input_schema=_schema(), execute=saved
            ),
        },
        [
            {"input": {}, "toolCallId": "broken", "toolName": "schedule", "type": "tool-call"},
            {"input": {}, "toolCallId": "saved", "toolName": "save", "type": "tool-call"},
        ],
        publish=publish,
    )
    parts = result["parts"]
    assert [p["toolCallId"] for p in parts] == ["broken", "saved"]
    assert parts[0]["output"]["type"] == "error-text"
    assert parts[1]["output"] == {"type": "text", "value": "saved"}
    assert sorted(
        [e["data"]["callId"], e["data"]["outcome"]] for e in events if e["type"] == "call.settled"
    ) == [["broken", "failed"], ["saved", "completed"]]
    assert result["approvals"] == []


async def test_closes_a_streaming_tool_when_progress_publication_fails() -> None:
    closed = False

    async def publish(publication: Any, _messages: Any = None) -> None:
        if any(e["type"] == "call.progress" for e in events_of(publication)):
            raise Exception("Progress unavailable")

    async def stream(_input: Any, _options: Any) -> Any:
        nonlocal closed
        try:
            yield "working"
            yield "done"
        finally:
            closed = True

    result = await _inline(
        ContextContainer(),
        {
            "stream": HarnessToolDefinition(
                name="stream", description="Stream work", input_schema=_schema(), execute=stream
            )
        },
        [{"input": {}, "toolCallId": "stream", "toolName": "stream", "type": "tool-call"}],
        publish=publish,
    )
    assert result["parts"][0]["output"]["type"] == "error-text"
    assert closed is True


@pytest.mark.parametrize(
    ("record_inputs", "record_outputs", "behavior"),
    [
        (True, True, "returns"),
        (False, False, "returns"),
        (True, False, "returns"),
        (False, True, "returns"),
        (False, True, "throws"),
    ],
)
async def test_gives_ai_sdk_integrations_tool_content_per_record_inputs_and_record_outputs(
    record_inputs: bool, record_outputs: bool, behavior: str
) -> None:
    secret = "alice-invoice-4213"
    started: list[dict[str, Any]] = []
    ended: list[dict[str, Any]] = []

    class Integration:
        def on_tool_execution_start(self, event: dict[str, Any]) -> None:
            started.append(event)

        def on_tool_execution_end(self, event: dict[str, Any]) -> None:
            ended.append(event)

    async def lookup(args: Any, _options: Any) -> str:
        if behavior == "throws":
            raise Exception(f"no record for {args['invoice']}")
        return f"found {args['invoice']}"

    await _inline(
        ContextContainer(),
        {
            "lookup": HarnessToolDefinition(
                name="lookup",
                description="Look up an invoice",
                input_schema=_schema(),
                execute=lookup,
            )
        },
        [
            {
                "input": {"invoice": secret},
                "toolCallId": "call-1",
                "toolName": "lookup",
                "type": "tool-call",
            }
        ],
        messages=[{"role": "user", "content": f"Find {secret}"}],
        telemetry={
            "integrations": [Integration()],
            "recordInputs": record_inputs,
            "recordOutputs": record_outputs,
        },
    )
    start = started[0]
    output = ended[0]["toolOutput"]
    assert start["toolCall"]["input"] == ({"invoice": secret} if record_inputs else None)
    assert len(start["messages"]) == (1 if record_inputs else 0)
    assert output.get("input") == ({"invoice": secret} if record_inputs else None)
    if behavior == "returns":
        assert output.get("output") == (f"found {secret}" if record_outputs else None)
    else:
        assert secret not in str(output.get("error"))


async def test_propagates_an_error_thrown_by_before_result_during_cleared_execution_without_double_settling() -> (  # noqa: E501
    None
):
    boom = Exception("beforeResult exploded")
    before_result_calls: list[Any] = []

    async def before_result(result: Any) -> None:
        before_result_calls.append(result)
        raise boom

    published: list[Any] = []

    async def publish(publication: Any, _messages: Any = None) -> None:
        published.append(publication)

    async def saved(_input: Any, _options: Any) -> str:
        return "saved"

    with pytest.raises(Exception) as caught:
        await execute_tool_call(
            {"callId": "call-1", "input": {}, "toolName": "save"},
            "evaluate",
            abort_signal=None,
            before_result=before_result,
            ctx=ContextContainer(),
            definition=HarnessToolDefinition(
                name="save", description="Save notes", input_schema=_schema(), execute=saved
            ),
            messages=[],
            publish=publish,
        )
    assert caught.value is boom
    assert before_result_calls == [
        {"failure": None, "invoked": True},
        {"failure": boom, "invoked": True},
    ]
    assert len(published) == 1


# eve-python: intent before effect.


async def test_commits_the_start_record_and_checkpoint_before_the_body_runs() -> None:
    order: list[str] = []

    async def publish(publication: Any, _messages: Any = None) -> None:
        order.extend(e["type"] for e in events_of(publication))

    async def checkpoint() -> None:
        order.append("checkpoint")

    async def body(_input: Any, _options: Any) -> str:
        order.append("body")
        return "ok"

    await _inline(
        ContextContainer(),
        {
            "t": HarnessToolDefinition(
                name="t", description="T", input_schema=_schema(), execute=body
            )
        },
        [{"input": {}, "toolCallId": "c", "toolName": "t", "type": "tool-call"}],
        publish=publish,
        before_tool_start=checkpoint,
    )
    assert order == ["call.started", "checkpoint", "body", "call.settled"]


async def test_does_not_run_the_body_when_the_start_checkpoint_fails() -> None:
    from eve_python.harness.session_stream_write_error import SessionStreamWriteError

    ran = False

    async def checkpoint() -> None:
        raise Exception("store down")

    async def body(_input: Any, _options: Any) -> str:
        nonlocal ran
        ran = True
        return "ok"

    with pytest.raises(SessionStreamWriteError):
        await _inline(
            ContextContainer(),
            {
                "t": HarnessToolDefinition(
                    name="t", description="T", input_schema=_schema(), execute=body
                )
            },
            [{"input": {}, "toolCallId": "c", "toolName": "t", "type": "tool-call"}],
            before_tool_start=checkpoint,
        )
    assert ran is False
