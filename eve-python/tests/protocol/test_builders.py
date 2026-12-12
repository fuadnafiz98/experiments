"""The builders emit exactly eve's wire shapes (families in
``upstream-eve/packages/eve/src/protocol/session-events/families/``): each sample passes the
type's schema, and the shapes the engine leans on are pinned field by field."""

import math
from typing import Any, Literal

import pytest

from eve_python.protocol.events import (
    FACT_BUILDERS,
    FACT_CATALOG,
    FACT_SCHEMAS,
    PROGRESS_BUILDERS,
    PROGRESS_CATALOG,
    PROGRESS_SCHEMAS,
    UNCHANGED,
    answer,
    call_input,
    call_progress,
    call_requested,
    call_settled,
    call_started,
    capability,
    child_opened,
    child_sent,
    content_completed,
    content_delta,
    context_settled,
    context_started,
    data_emitted,
    delivery_admitted,
    delivery_consumed,
    delivery_settled,
    interaction_opened,
    interaction_option,
    interaction_request,
    interaction_settled,
    model_requested,
    model_retried,
    model_settled,
    model_started,
    response_admitted,
    response_settled,
    response_submitted,
    runtime_identity,
    schema_violation,
    session_ended,
    session_started,
    task_ended,
    task_started,
    trace_context,
    turn_paused,
    turn_settled,
    turn_started,
    usage_recorded,
    validate_custom_data_payload,
)
from eve_python.protocol.events.envelope import (
    cause,
    error_info,
    file_part,
    scope,
    text_part,
    usage,
    value_reference,
)
from eve_python.protocol.events.json import js_number, js_stringify

RUN = scope(turn_id="t", run_id="r")
ERR = error_info("MODEL_CALL_FAILED", "429", name="Error")
TRACE = trace_context(trace_id="0" * 32, span_id="1" * 16, trace_flags=1)

# Two samples of every type: the fewest arguments, and every optional field set.
SAMPLES: dict[str, list[Any]] = {
    "session.started": [
        session_started(),
        session_started(
            parent={"sessionId": "p", "callId": "c"},
            predecessor={"sessionId": "s0"},
            runtime=runtime_identity(
                agent_id="a",
                eve_version="1.0.0",
                agent_name="Agent",
                deployed_at="2026-01-01T00:00:00.000Z",
                git_branch="main",
                git_sha="abc",
            ),
            trace=TRACE,
        ),
    ],
    "session.ended": [
        session_ended(outcome="completed"),
        session_ended(outcome="failed", cause=cause(hook="h"), error=ERR),
    ],
    "delivery.admitted": [
        delivery_admitted(delivery_id="d"),
        delivery_admitted(
            delivery_id="d",
            principal={"id": "u", "type": "user", "issuer": "i"},
            source={"channel": "eve", "scheduleId": "s", "hook": "h"},
            reply=True,
        ),
    ],
    "delivery.consumed": [
        delivery_consumed(delivery_id="d", turn_id="t", parts=[]),
        delivery_consumed(
            delivery_id="d",
            turn_id="t",
            parts=[
                text_part("hi"),
                file_part("image/png", filename="a.png", size=3, ref="blob:1"),
            ],
            history=[
                {"role": "user", "text": "earlier"},
                {
                    "id": "m",
                    "role": "assistant",
                    "text": "",
                    "parts": [{"type": "tool", "name": "x", "input": {}, "output": 1}],
                },
            ],
        ),
    ],
    "delivery.settled": [
        delivery_settled(delivery_id="d", outcome="handled"),
        delivery_settled(delivery_id="d", outcome="refused", turn_id="t", reason="busy"),
    ],
    "turn.started": [
        turn_started(turn_id="t", cause=cause(delivery_id="d"), follows=None),
        turn_started(turn_id="t", cause=cause(hook="h"), follows="t0", trace=TRACE, scope=RUN),
    ],
    "turn.paused": [turn_paused(turn_id="t", awaiting=["i"])],
    "turn.settled": [
        turn_settled(turn_id="t", outcome="completed"),
        turn_settled(
            turn_id="t", outcome="failed", reply=["p"], cause=cause(turn_id="t"), error=ERR
        ),
    ],
    "model.requested": [
        model_requested(run_id="r", owner={"turnId": "t"}),
        model_requested(run_id="r", owner={"changeId": "c"}),
    ],
    "model.started": [model_started(run_id="r", model_id="m", attempt=0)],
    "model.retried": [model_retried(run_id="r", attempt=0, error=ERR)],
    "model.settled": [
        model_settled(run_id="r", outcome="completed"),
        model_settled(
            run_id="r", outcome="failed", finish_reason="stop", generation_id="g", error=ERR
        ),
    ],
    "content.completed": [
        content_completed(part_id="p", kind="text", phase="reply", value="Hi.", run_id="r"),
        content_completed(
            part_id="p",
            kind="file",
            phase="reply",
            run_id="r",
            value_ref=value_reference(ref="blob:1", media_type="image/png", size=1),
            interrupted=True,
            media_type="image/png",
            fallback_text="[image]",
        ),
    ],
    "call.requested": [
        call_requested(
            call_id="c", owner={"runId": "r"}, capability=capability("tool", "deploy"), input={}
        ),
        call_requested(
            call_id="c",
            owner={"callId": "c0"},
            capability=capability("agent", "a", label="A", remote=True, hidden=True),
            input_error=ERR,
        ),
    ],
    "call.started": [
        call_started(call_id="c"),
        call_started(call_id="c", cleared_by={"interactionId": "i"}, task_id="k"),
    ],
    "call.settled": [
        call_settled(call_id="c", outcome="completed", output={"ok": True}),
        call_settled(
            call_id="c",
            outcome="failed",
            output_ref=value_reference(ref="blob:2", preview="..."),
            error=ERR,
            reason="r",
            cause=cause(interaction_id="i"),
            label="Deploy",
        ),
    ],
    "task.started": [task_started(task_id="k", started_by="c", kind="agent", name="a")],
    "task.ended": [
        task_ended(task_id="k", outcome="completed"),
        task_ended(task_id="k", outcome="failed", reason="r", error=ERR),
    ],
    "interaction.opened": [
        interaction_opened(
            interaction_id="i",
            subject={"callId": "c"},
            request=interaction_request("approval", "Deploy?"),
        ),
        interaction_opened(
            interaction_id="i",
            subject={"turnId": "t"},
            request=interaction_request(
                "question",
                "Which?",
                title="Pick",
                options=[
                    interaction_option("a", "A", description="first", style="primary"),
                    interaction_option("b", "B"),
                ],
                allow_freeform=True,
                display="select",
                initial_option_id="a",
            ),
            origin={"sessionId": "child", "interactionId": "ci"},
            audience=["u"],
        ),
    ],
    "interaction.settled": [
        interaction_settled(interaction_id="i", outcome="accepted"),
        interaction_settled(
            interaction_id="i",
            outcome="declined",
            reason="no",
            cause=cause(response_id="x"),
            response={"optionId": "deny"},
        ),
    ],
    "response.submitted": [
        response_submitted(response_id="x", interaction_id="i", delivery_id="d"),
        response_submitted(
            response_id="x", interaction_id="i", delivery_id="d", option_id="a", text="t"
        ),
    ],
    "response.admitted": [response_admitted(response_id="x")],
    "response.settled": [
        response_settled(response_id="x", outcome="applied"),
        response_settled(response_id="x", outcome="refused", reason="closed"),
    ],
    "child.opened": [
        child_opened(session_id="s", owner={"callId": "c"}, name="a", stream="/s/stream"),
    ],
    "child.sent": [child_sent(session_id="s", child_delivery_id="d", call_id="c")],
    "context.started": [
        context_started(change_id="g", kind="compaction"),
        context_started(
            change_id="g",
            kind="compaction",
            turn_id="t",
            cause=cause(delivery_id="d"),
            trigger_input_tokens=100,
        ),
    ],
    "context.settled": [
        context_settled(change_id="g", kind="compaction", outcome="completed"),
        context_settled(change_id="g", kind="clear", outcome="completed", selects=None),
        context_settled(
            change_id="g", kind="compaction", outcome="failed", selects={"turnId": "t"}, error=ERR
        ),
    ],
    "data.emitted": [
        data_emitted(kind="chart", value=[1, 2]),
        data_emitted(kind="chart", value={"a": None}, id="x"),
    ],
    "usage.recorded": [
        usage_recorded(usage=usage(input_tokens=1, output_tokens=2)),
        usage_recorded(
            usage=usage(cache_read_tokens=1, cache_write_tokens=1, cost_usd=0.25),
            owner={"runId": "r"},
        ),
    ],
    "content.delta": [
        content_delta(part_id="p", delta="x"),
        content_delta(part_id="p", delta="x", kind="reasoning", scope=RUN),
    ],
    "call.input": [
        call_input(call_id="c", delta="{"),
        call_input(call_id="c", delta="{", name="deploy", kind="tool"),
    ],
    "call.progress": [
        call_progress(call_id="c", output={"n": 1}),
        call_progress(call_id="c", output="x", label="Working"),
    ],
}


def test_there_is_a_builder_for_every_fact_and_progress_type() -> None:
    assert set(FACT_BUILDERS) == set(FACT_CATALOG) == set(FACT_SCHEMAS)
    assert set(PROGRESS_BUILDERS) == set(PROGRESS_CATALOG) == set(PROGRESS_SCHEMAS)
    assert set(SAMPLES) == set(FACT_CATALOG) | set(PROGRESS_CATALOG)


@pytest.mark.parametrize(
    ("type", "record"),
    [(type, record) for type, records in SAMPLES.items() for record in records],
)
def test_every_builder_emits_a_record_its_schema_accepts(type: str, record: dict[str, Any]) -> None:
    assert record["type"] == type
    kind: Literal["fact", "progress"] = "progress" if type in PROGRESS_CATALOG else "fact"
    assert schema_violation(record, kind) is None
    # The schema strips nothing: every field the builder writes is one eve knows.
    schemas = PROGRESS_SCHEMAS if kind == "progress" else FACT_SCHEMAS
    assert schemas[type].parse(record) == record


def test_the_envelope_puts_data_and_type_first_and_scope_last() -> None:
    fact = turn_started(turn_id="t", cause=cause(delivery_id="d"), follows=None, scope=RUN)
    assert list(fact) == ["data", "type", "scope"]
    assert fact == {
        "data": {"cause": {"deliveryId": "d"}, "follows": None, "turnId": "t"},
        "type": "turn.started",
        "scope": {"turnId": "t", "runId": "r"},
    }
    assert "scope" not in session_started()


def test_shapes_the_engine_leans_on() -> None:
    assert turn_paused(turn_id="t", awaiting=["i"])["data"] == {
        "awaiting": [{"interactionId": "i"}],
        "turnId": "t",
    }
    assert task_started(task_id="k", started_by="c", kind="agent", name="a")["data"] == {
        "kind": "agent",
        "name": "a",
        "startedBy": {"callId": "c"},
        "taskId": "k",
    }
    assert delivery_admitted(delivery_id="d")["data"] == {"deliveryId": "d"}
    assert delivery_admitted(delivery_id="d", reply=True)["data"]["reply"] is True
    assert (
        "value"
        not in content_completed(part_id="p", kind="file", phase="reply", run_id="r")["data"]
    )
    assert (
        content_completed(part_id="p", kind="text", phase="reply", value=None)["data"]["value"]
        is None
    )
    assert call_settled(call_id="c", outcome="completed", output=None)["data"]["output"] is None
    assert "output" not in call_settled(call_id="c", outcome="completed")["data"]
    assert (
        "selects" not in context_settled(change_id="g", kind="clear", outcome="completed")["data"]
    )
    assert UNCHANGED is not None
    assert usage(input_tokens=3) == {
        "inputTokens": 3,
        "outputTokens": 0,
        "cacheReadTokens": 0,
        "cacheWriteTokens": 0,
    }
    assert answer("i", option_id="approve") == {"interactionId": "i", "optionId": "approve"}
    assert interaction_opened(
        interaction_id="i",
        subject={"callId": "c"},
        request=interaction_request("approval", "Deploy?"),
        audience=["u"],
    )["data"]["audience"] == {"principalIds": ["u"]}


def test_cause_names_exactly_one_thing() -> None:
    assert cause(call_id="c") == {"callId": "c"}
    with pytest.raises(TypeError):
        cause()
    with pytest.raises(TypeError):
        cause(call_id="c", turn_id="t")


def test_schema_violation_explains_a_bad_record() -> None:
    # Outcomes are open strings in eve's schemas (``known()``); the checker's ``closed-outcome``
    # rule enforces the closed set.
    assert (
        schema_violation(
            {"data": {"outcome": "done", "turnId": "t"}, "type": "turn.settled"}, "fact"
        )
        is None
    )
    bad = {"data": {"outcome": 1, "turnId": "t"}, "type": "turn.settled"}
    message = schema_violation(bad, "fact")
    assert message is not None and message.startswith("turn.settled: ")
    assert "outcome" in message
    assert schema_violation({"data": {}}, "fact") == "A fact has no type."
    assert schema_violation({"data": {}, "type": "future.thing"}, "fact") is None
    nan = model_started(run_id="r", model_id="m", attempt=0)
    nan["data"]["attempt"] = math.nan  # type: ignore[typeddict-item]
    assert schema_violation(nan, "fact") is not None


def test_custom_data_payloads_are_capped() -> None:
    assert validate_custom_data_payload("chart", {"a": 1})["kind"] == "chart"
    with pytest.raises(ValueError):
        validate_custom_data_payload("chart", "x" * (1024 * 1024 + 1))


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (0, "0"),
        (-0.0, "0"),
        (1.0, "1"),
        (1.5, "1.5"),
        (1e21, "1e+21"),
        (1e20, "100000000000000000000"),
        (1e-7, "1e-7"),
        (0.000001, "0.000001"),
        (123456789012345680000.0, "123456789012345680000"),
    ],
)
def test_numbers_are_written_as_javascript_writes_them(value: float, text: str) -> None:
    assert js_number(value) == text


def test_js_stringify_writes_non_ascii_and_nested_values_as_json_stringify_does() -> None:
    assert js_stringify({"a": [1, 2.5, None, True], "b": "é"}) == '{"a":[1,2.5,null,true],"b":"é"}'
