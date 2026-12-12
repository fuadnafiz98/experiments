"""Round trip of recorded NDJSON session streams: parse, check, encode back equal.

eve ships no recorded v27 stream. The only ``*.ndjson`` files under ``upstream-eve`` are two
eval-metrics fixtures (``scripts/eval-metrics/fixtures/durable-harness/eve-tool-turn.ndjson`` and
``eve-steer.ndjson``). They hold the older v26 event stream (``message.received``,
``step.started`` with ``meta``), which a v27 reader classifies as invalid records and eve's
client refuses (``session_version_unsupported``). They are checked for that here.

The v27 golden streams in ``fixtures/`` were written with this package's builders from the
lifecycles the family modules describe. Each one parses, passes the contract checker with payload
validation, folds into the view it describes, and encodes back byte for byte. Each is also
rebuilt from the builders here, so a builder that drifts from the recorded shape fails.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from eve_python.protocol.events import (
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
    turn_paused,
    turn_settled,
    turn_started,
    usage_recorded,
)
from eve_python.protocol.events.checker import create_stream_checker
from eve_python.protocol.events.envelope import cause, scope, text_part, usage
from eve_python.protocol.lines import (
    HEARTBEAT_RECORD,
    STREAM_ENDED_RECORD,
    classify_record,
    create_event_reader,
    encode_line,
    lines_of,
)
from eve_python.protocol.projection import empty_session_view, fold_lines, waiting

UPSTREAM = Path(__file__).resolve().parents[2] / "upstream-eve"
V26_FIXTURES = sorted((UPSTREAM / "scripts/eval-metrics/fixtures/durable-harness").glob("*.ndjson"))
FIXTURES = Path(__file__).parent / "fixtures"

AT = "2026-10-09T00:00:00.000Z"


def _approval_turn() -> list[dict[str, Any]]:
    """One session: a message, a tool call a person approves, an agent call served by a task
    with a child session, a reply, a manual compaction, and the end."""
    t0 = scope(turn_id="turn_0")
    r0 = scope(turn_id="turn_0", run_id="run_0")
    r1 = scope(turn_id="turn_0", run_id="run_1")
    g0 = scope(change_id="chg_0")
    rg = scope(change_id="chg_0", run_id="run_2")
    deploy = capability("tool", "deploy", label="Deploy")
    transitions: list[list[Any]] = [
        [
            session_started(runtime=runtime_identity(agent_id="agent", eve_version="0.0.0")),
            delivery_admitted(
                delivery_id="d_0",
                principal={"id": "user_1", "type": "user"},
                source={"channel": "eve"},
            ),
        ],
        [
            turn_started(turn_id="turn_0", cause=cause(delivery_id="d_0"), follows=None, scope=t0),
            delivery_consumed(
                delivery_id="d_0", turn_id="turn_0", parts=[text_part("Deploy it.")], scope=t0
            ),
            model_requested(run_id="run_0", owner={"turnId": "turn_0"}, scope=r0),
        ],
        [model_started(run_id="run_0", model_id="m", attempt=0, scope=r0)],
        [content_delta(part_id="p_0", delta="Deploying", kind="text", scope=r0)],
        [content_delta(part_id="p_0", delta=" now.", scope=r0)],
        [call_input(call_id="c_0", delta='{"env":', name="deploy", kind="tool", scope=r0)],
        [
            content_completed(
                part_id="p_0",
                kind="text",
                phase="narration",
                value="Deploying now.",
                run_id="run_0",
                scope=r0,
            ),
            call_requested(
                call_id="c_0",
                owner={"runId": "run_0"},
                capability=deploy,
                input={"env": "prod"},
                scope=r0,
            ),
            call_requested(
                call_id="c_1",
                owner={"runId": "run_0"},
                capability=capability("agent", "checker"),
                input={"task": "verify"},
                scope=r0,
            ),
            usage_recorded(
                usage=usage(input_tokens=120, output_tokens=30), owner={"runId": "run_0"}, scope=r0
            ),
            model_settled(
                run_id="run_0", outcome="completed", finish_reason="tool-calls", scope=r0
            ),
            interaction_opened(
                interaction_id="i_0",
                subject={"callId": "c_0"},
                request=interaction_request(
                    "approval",
                    "Deploy to prod?",
                    options=[
                        interaction_option("approve", "Approve", style="primary"),
                        interaction_option("deny", "Deny", style="danger"),
                    ],
                ),
                scope=t0,
            ),
            task_started(task_id="task_0", started_by="c_1", kind="agent", name="checker"),
            call_started(call_id="c_1", task_id="task_0"),
            child_opened(
                session_id="sess_child",
                owner={"callId": "c_1"},
                name="checker",
                stream="/eve/v1/session/sess_child/stream",
            ),
            child_sent(session_id="sess_child", child_delivery_id="cd_0", call_id="c_1"),
            turn_paused(turn_id="turn_0", awaiting=["i_0"], scope=t0),
            delivery_settled(
                delivery_id="d_0", outcome="awaiting-input", turn_id="turn_0", scope=t0
            ),
        ],
        [
            delivery_admitted(delivery_id="d_1", principal={"id": "user_1", "type": "user"}),
            response_submitted(
                response_id="resp_0", interaction_id="i_0", delivery_id="d_1", option_id="approve"
            ),
        ],
        [
            response_admitted(response_id="resp_0"),
            interaction_settled(
                interaction_id="i_0",
                outcome="accepted",
                cause=cause(response_id="resp_0"),
                response={"optionId": "approve"},
                scope=t0,
            ),
            response_settled(response_id="resp_0", outcome="applied"),
            delivery_settled(delivery_id="d_1", outcome="handled", turn_id="turn_0"),
            call_started(call_id="c_0", cleared_by={"interactionId": "i_0"}, scope=r0),
        ],
        [call_progress(call_id="c_0", output={"step": 1}, label="Uploading", scope=r0)],
        [
            call_settled(call_id="c_0", outcome="completed", output={"url": "https://x"}, scope=r0),
            task_ended(task_id="task_0", outcome="completed"),
            call_settled(call_id="c_1", outcome="completed", output="ok", label="Checked"),
            model_requested(run_id="run_1", owner={"turnId": "turn_0"}, scope=r1),
        ],
        [model_started(run_id="run_1", model_id="m", attempt=0, scope=r1)],
        [content_delta(part_id="p_1", delta="Done: 1.5 s, ", kind="text", scope=r1)],
        [
            content_completed(
                part_id="p_1",
                kind="text",
                phase="reply",
                value="Done: 1.5 s, 1e+21 bytes.",
                run_id="run_1",
                scope=r1,
            ),
            data_emitted(kind="metrics", value={"seconds": 1.5, "bytes": 1e21}, scope=t0),
            usage_recorded(
                usage=usage(input_tokens=200, output_tokens=12, cost_usd=0.0001),
                owner={"runId": "run_1"},
                scope=r1,
            ),
            model_settled(run_id="run_1", outcome="completed", finish_reason="stop", scope=r1),
            turn_settled(turn_id="turn_0", outcome="completed", reply=["p_1"], scope=t0),
        ],
        [
            delivery_admitted(delivery_id="d_2", source={"control": "compact"}),
            context_started(
                change_id="chg_0", kind="compaction", cause=cause(delivery_id="d_2"), scope=g0
            ),
            model_requested(run_id="run_2", owner={"changeId": "chg_0"}, scope=rg),
        ],
        [model_started(run_id="run_2", model_id="m", attempt=0, scope=rg)],
        [
            model_settled(run_id="run_2", outcome="completed", finish_reason="stop", scope=rg),
            context_settled(change_id="chg_0", kind="compaction", outcome="completed", scope=g0),
            delivery_settled(delivery_id="d_2", outcome="applied"),
        ],
        [session_ended(outcome="completed")],
    ]
    return [dict(line) for events in transitions for line in lines_of(events, AT)]


GOLDEN = {"approval-turn.ndjson": _approval_turn}


def _check(lines: list[dict[str, Any]]) -> list[str]:
    checker = create_stream_checker(validate=schema_violation)
    return [
        f"{v.rule} at {v.position}: {v.message}"
        for position, line in enumerate(lines)
        for v in checker.check(line, position)
    ]


@pytest.mark.parametrize("path", V26_FIXTURES, ids=lambda p: p.name)
def test_eves_recorded_streams_are_v26_and_a_v27_reader_refuses_them(path: Path) -> None:
    records = [json.loads(text) for text in path.read_text().splitlines() if text]
    assert records
    for record in records:
        assert classify_record(record)["kind"] == "invalid"
        assert isinstance(record.get("type"), str)  # eve's isV26Line


def test_eve_ships_the_two_v26_fixtures_and_no_v27_stream() -> None:
    assert [p.name for p in V26_FIXTURES] == ["eve-steer.ndjson", "eve-tool-turn.ndjson"]
    v27 = [
        p
        for p in UPSTREAM.rglob("*.ndjson")
        if "node_modules" not in p.parts and p not in V26_FIXTURES
    ]
    assert v27 == []


@pytest.mark.parametrize("name", sorted(GOLDEN))
def test_a_golden_stream_round_trips(name: str) -> None:
    text = (FIXTURES / name).read_text(encoding="utf-8")
    records = [json.loads(line) for line in text.splitlines()]
    assert all(classify_record(r)["kind"] in ("commit", "progress") for r in records)
    # The builders still write exactly what was recorded.
    assert records == GOLDEN[name]()
    assert "".join(encode_line(r) for r in GOLDEN[name]()) == text
    # It honours the contract, payloads included.
    assert _check(records) == []
    # Serialised back, it is byte-equal.
    assert "".join(encode_line(r) for r in records) == text


def test_the_golden_stream_folds_into_the_session_it_describes() -> None:
    lines = _approval_turn()
    view = empty_session_view()
    fold_lines(view, lines, 0)
    assert view["session"]["status"] == "ended"
    assert {k: r["status"] for k, r in view["turns"].items()} == {"turn_0": "settled"}
    assert all(r["status"] == "settled" for r in view["calls"].values())
    assert waiting(view, "turn_0") is None
    # Paused on the approval, the turn waits on a person.
    paused = empty_session_view()
    fold_lines(paused, lines[:7], 0)
    on = waiting(paused, "turn_0")
    assert on is not None and on["on"] == "interaction"
    assert [row["interactionId"] for row in on["interactions"]] == ["i_0"]  # type: ignore[typeddict-item]


def test_the_golden_stream_reads_as_events_with_positions() -> None:
    lines = _approval_turn()
    reader = create_event_reader()
    events = [event for position, line in enumerate(lines) for event in reader.read(line, position)]
    assert sum(1 for line in lines for _ in line.get("facts", [None])) == len(events)
    assert events[0]["type"] == "session.started"
    assert events[-1]["meta"]["endOfLine"] is True
    delta = next(e for e in events if e["type"] == "content.delta")
    assert delta["meta"]["at"] == AT


def test_a_stream_response_body_is_a_heartbeat_the_lines_and_the_end() -> None:
    lines = _approval_turn()
    body = encode_line(HEARTBEAT_RECORD) + "".join(map(encode_line, lines))
    body += encode_line(STREAM_ENDED_RECORD)
    kinds = [classify_record(json.loads(record))["kind"] for record in body.splitlines()]
    assert kinds[0] == kinds[-1] == "transport"
    assert kinds[1:-1] == [classify_record(line)["kind"] for line in lines]


def test_a_broken_golden_stream_is_refused() -> None:
    lines = _approval_turn()
    # Drop the approval's settlement: the call starts while a person is still asked about it.
    broken = [
        {**line, "facts": [f for f in line["facts"] if f["type"] != "interaction.settled"]}
        if "facts" in line
        else line
        for line in lines
    ]
    assert _check(broken)[0] == (
        'cleared-before-start at 8: call "c_0" starts while its approval is open.'
    )
