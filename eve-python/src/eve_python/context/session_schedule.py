"""Provenance of the scheduled work that started the current turn.

Port of ``context/session-schedule.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, NotRequired, TypedDict

from eve_python.context.keys import OccurrenceIdKey, ScheduleIdKey, ScheduleInstanceKey


class SessionSchedule(TypedDict):
    """Keys whose TS value is ``undefined`` are absent."""

    definition: str
    instance: NotRequired[str]
    occurrenceId: NotRequired[str]


def _schedule(definition: str, instance: Any, occurrence_id: Any) -> SessionSchedule:
    schedule: SessionSchedule = {"definition": definition}
    if isinstance(instance, str):
        schedule["instance"] = instance
    if isinstance(occurrence_id, str):
        schedule["occurrenceId"] = occurrence_id
    return schedule


def read_serialized_session_schedule(values: Mapping[str, Any]) -> SessionSchedule | None:
    definition = values.get(ScheduleIdKey.name)
    if not isinstance(definition, str):
        return None
    return _schedule(
        definition, values.get(ScheduleInstanceKey.name), values.get(OccurrenceIdKey.name)
    )


def read_session_schedule(context: Any) -> SessionSchedule | None:
    definition = context.get(ScheduleIdKey)
    if definition is None:
        return None
    return _schedule(definition, context.get(ScheduleInstanceKey), context.get(OccurrenceIdKey))


def is_unattended_turn(schedule: Mapping[str, Any] | None) -> bool:
    return schedule is not None and schedule.get("instance") is not None


def turn_capabilities(
    capabilities: Mapping[str, Any] | None, schedule: Mapping[str, Any] | None
) -> dict[str, Any]:
    return {
        **(capabilities or {}),
        "requestInput": (capabilities or {}).get("requestInput") is True
        and not is_unattended_turn(schedule),
    }
