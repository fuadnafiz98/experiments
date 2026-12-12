"""Port of ``upstream-eve/packages/eve/src/protocol/session-lines.test.ts``, plus checks of the
line helpers (``lines_of``, ``events_of_line``, ``classify_record``, ``encode_line``)."""

import json

import pytest

from eve_python.protocol.events import content_delta, session_started, turn_started
from eve_python.protocol.lines import (
    EPOCH,
    HEARTBEAT_RECORD,
    LEASE_ENDED_RECORD,
    MAX_SESSION_LINE_BYTES,
    STREAM_ENDED_RECORD,
    SessionLineTooLargeError,
    classify_record,
    create_event_reader,
    encode_line,
    encode_line_bytes,
    events_of_line,
    is_stored_line,
    lines_of,
    position_marker,
)


def test_preserves_a_progress_lines_prior_commit_time_when_reading_from_a_checkpoint() -> None:
    previous_commit_at = "2024-03-04T05:06:07.000Z"
    reader = create_event_reader(previous_commit_at)
    [progress] = reader.read(
        {"progress": {"type": "content.delta", "data": {"partId": "part_0", "delta": "hello"}}},
        42,
    )
    assert progress["meta"]["at"] == previous_commit_at
    assert progress["meta"]["position"] == {"line": 42, "index": 0}
    [commit] = reader.read(
        {"at": "2024-03-04T05:06:08.000Z", "facts": [{"type": "session.started", "data": {}}]},
        43,
    )
    assert commit["meta"]["at"] == "2024-03-04T05:06:08.000Z"


def test_a_reader_with_no_checkpoint_dates_early_progress_at_the_epoch() -> None:
    [progress] = create_event_reader().read({"progress": content_delta(part_id="p", delta="x")}, 0)
    assert progress["meta"]["at"] == EPOCH == "1970-01-01T00:00:00.000Z"


def test_lines_of_groups_consecutive_facts_and_gives_each_progress_its_own_line() -> None:
    at = "2026-01-01T00:00:00.000Z"
    a = session_started()
    b = turn_started(turn_id="t", cause={"deliveryId": "d"}, follows=None)
    p = content_delta(part_id="p", delta="x", kind="text")
    assert lines_of([a, b, p, p, a], at) == [
        {"at": at, "facts": [a, b]},
        {"progress": p},
        {"progress": p},
        {"at": at, "facts": [a]},
    ]
    assert lines_of([], at) == []


def test_events_of_line_skips_unknown_records_and_marks_the_end_of_the_line() -> None:
    line = {
        "at": "x",
        "facts": [
            {"type": "session.started", "data": {}},
            {"type": "future.thing", "data": {}},
            None,
            {"type": "delivery.admitted", "data": {"deliveryId": "d"}},
        ],
    }
    events = events_of_line(line, 7, "ignored")
    assert [e["type"] for e in events] == ["session.started", "delivery.admitted"]
    assert [e["meta"] for e in events] == [
        {"at": "x", "endOfLine": False, "position": {"index": 0, "line": 7}},
        {"at": "x", "endOfLine": True, "position": {"index": 3, "line": 7}},
    ]
    assert events_of_line({"at": "x", "facts": [{"type": "nope"}]}, 0, "") == []


def test_classify_record_tells_lines_transport_records_and_invalid_records_apart() -> None:
    commit = {"at": "x", "facts": []}
    progress = {"progress": {"type": "content.delta", "data": {}}}
    assert classify_record(commit) == {"kind": "commit", "line": commit}
    assert classify_record(progress) == {"kind": "progress", "line": progress}
    for record in (HEARTBEAT_RECORD, LEASE_ENDED_RECORD, STREAM_ENDED_RECORD):
        assert classify_record(record) == {"kind": "transport", "record": record}
    assert classify_record({"$eve": "position", "next": 3}) == {
        "kind": "transport",
        "record": {"$eve": "position", "next": 3},
    }
    assert classify_record({"$eve": "position", "next": 1.5})["kind"] == "unknown-transport"
    assert classify_record({"$eve": "position", "next": True})["kind"] == "unknown-transport"
    assert classify_record({"$eve": "later"}) == {"kind": "unknown-transport", "name": "later"}
    assert classify_record([1])["kind"] == "invalid"
    assert classify_record({"at": 1, "facts": []})["kind"] == "invalid"
    assert classify_record({"type": "message.received"})["kind"] == "invalid"
    assert is_stored_line(commit) and is_stored_line(progress)
    assert not is_stored_line(HEARTBEAT_RECORD)
    assert position_marker(5) == {"$eve": "position", "next": 5}


def test_encode_line_writes_compact_json_and_a_newline_as_json_stringify_does() -> None:
    line = {"at": "x", "facts": [{"data": {"n": 1.0, "e": 1e21, "s": "é "}, "type": "t"}]}
    encoded = encode_line(line)
    assert encoded == '{"at":"x","facts":[{"data":{"n":1,"e":1e+21,"s":"é "},"type":"t"}]}\n'
    assert json.loads(encoded) == line
    assert encode_line(HEARTBEAT_RECORD) == '{"$eve":"heartbeat"}\n'


def test_encode_line_bytes_refuses_a_line_over_the_limit() -> None:
    assert MAX_SESSION_LINE_BYTES == 8 * 1024 * 1024
    assert encode_line_bytes({"progress": {}}) == b'{"progress":{}}\n'
    with pytest.raises(SessionLineTooLargeError, match="limit is 8388608"):
        encode_line_bytes({"at": "x", "facts": ["a" * MAX_SESSION_LINE_BYTES]})
