"""The task control tools' names and checks.

Port of ``protocol/task-tools.ts`` (upstream-eve/packages/eve/src).
"""

from collections.abc import Mapping
from typing import Any, Final

TASK_ID_INPUT: Final = "taskId"
TASK_WAIT_TOOL_NAME: Final = "eve__task_wait"
TASK_CANCEL_TOOL_NAME: Final = "eve__task_cancel"

TASK_TOOL_NAMES: Final[tuple[str, ...]] = (TASK_WAIT_TOOL_NAME, TASK_CANCEL_TOOL_NAME)


def is_task_control_tool(tool_name: str) -> bool:
    return tool_name in TASK_TOOL_NAMES


TOO_MANY_TASKS_CODE: Final = "TOO_MANY_TASKS"
UNKNOWN_TASK_CODE: Final = "UNKNOWN_TASK"


def is_task_admission_refused(call: Mapping[str, Any]) -> bool:
    outcome = call.get("outcome")
    cause = call.get("cause")
    return (
        outcome == "rejected"
        and cause is not None
        and "policy" in cause
        and cause["policy"] in ("task-limit", "task-unavailable")
    )
