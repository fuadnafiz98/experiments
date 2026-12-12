"""Session stream lines: grouping events into lines, reading events back, and NDJSON records.

Port of ``protocol/session-lines.ts`` (upstream-eve/packages/eve/src). The line and transport
record helpers of ``protocol/session-events/envelope.ts`` are re-exported here.

- :func:`lines_of` turns the events of one transition into stored lines: consecutive facts form
  one commit line ``{"at", "facts"}``; each progress record is a line of its own
  ``{"progress"}``.
- :func:`events_of_line` reads a line back as events with ``meta`` (``position``, ``at``,
  ``endOfLine``), skipping records of unknown types.
- :func:`create_event_reader` does the same over a stream, giving progress lines the time of the
  latest commit read.
- :func:`classify_record` says what one parsed NDJSON record is; :func:`encode_line` writes one.
"""

from collections.abc import Iterable, Mapping
from typing import Any

from eve_python.protocol.events.catalog import is_fact_type, is_progress_type
from eve_python.protocol.events.envelope import (
    HEARTBEAT_RECORD,
    LEASE_ENDED_RECORD,
    MAX_SESSION_LINE_BYTES,
    STREAM_ENDED_RECORD,
    CommitLine,
    HeartbeatRecord,
    LeaseEndedRecord,
    PositionMarker,
    ProgressLine,
    ReadRecord,
    SessionLineTooLargeError,
    StoredLine,
    StreamEndedRecord,
    TransportRecord,
    classify_record,
    encode_line,
    encode_line_bytes,
    is_stored_line,
    position_marker,
)
from eve_python.protocol.events.facts import SessionStreamEvent

__all__ = [
    "EPOCH",
    "HEARTBEAT_RECORD",
    "LEASE_ENDED_RECORD",
    "MAX_SESSION_LINE_BYTES",
    "STREAM_ENDED_RECORD",
    "CommitLine",
    "EventReader",
    "HeartbeatRecord",
    "LeaseEndedRecord",
    "PositionMarker",
    "ProgressLine",
    "ReadRecord",
    "SessionLineTooLargeError",
    "StoredLine",
    "StreamEndedRecord",
    "TransportRecord",
    "classify_record",
    "create_event_reader",
    "encode_line",
    "encode_line_bytes",
    "events_of_line",
    "is_known_record_type",
    "is_stored_line",
    "lines_of",
    "position_marker",
]

EPOCH = "1970-01-01T00:00:00.000Z"
"""``new Date(0).toISOString()``: the time a reader gives progress read before any commit."""


def is_known_record_type(type: object) -> bool:
    return is_fact_type(type) or is_progress_type(type)


def lines_of(events: Iterable[Mapping[str, Any]], at: str) -> list[StoredLine]:
    """The stored lines of one transition's events, all written at ``at`` (ISO 8601, UTC)."""
    lines: list[StoredLine] = []
    facts: list[Any] = []
    for event in events:
        if is_progress_type(event.get("type")):
            if facts:
                lines.append({"at": at, "facts": facts})
                facts = []
            lines.append({"progress": event})
        else:
            facts.append(event)
    if facts:
        lines.append({"at": at, "facts": facts})
    return lines


def events_of_line(
    line: Mapping[str, Any], position: int, progress_at: str
) -> list[SessionStreamEvent]:
    """A line's known events, each with ``meta``; the last has ``endOfLine: True``."""
    if "facts" in line:
        records = line["facts"]
        at = line["at"]
    else:
        records = [line["progress"]]
        at = progress_at
    events: list[SessionStreamEvent] = []
    for index, raw in enumerate(records):
        if not isinstance(raw, dict):
            continue
        if not is_known_record_type(raw.get("type")):
            continue
        events.append(
            {  # type: ignore[typeddict-item]
                **raw,
                "meta": {
                    "at": at,
                    "endOfLine": False,
                    "position": {"index": index, "line": position},
                },
            }
        )
    if events:
        last = events[-1]
        events[-1] = {**last, "meta": {**last["meta"], "endOfLine": True}}
    return events


class EventReader:
    """Reads lines as events, remembering the latest commit's time for progress lines."""

    def __init__(self, progress_at: str = EPOCH) -> None:
        self._last_at = progress_at

    def read(self, line: Mapping[str, Any], position: int) -> list[SessionStreamEvent]:
        if "facts" in line:
            self._last_at = line["at"]
        return events_of_line(line, position, self._last_at)


def create_event_reader(progress_at: str = EPOCH) -> EventReader:
    """An :class:`EventReader`. Pass the prior commit's time when reading from a checkpoint."""
    return EventReader(progress_at)
