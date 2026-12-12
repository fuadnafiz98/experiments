"""The method a workflow tool defines, which decides how its calls run.

Port of ``execution/core/workflow-entry-point.ts`` (upstream-eve/packages/eve/src).
"""

from typing import Final, Literal

type WorkflowToolEntryPoint = Literal["execute", "task", "serve"]

WORKFLOW_TOOL_ENTRY_POINTS: Final[tuple[WorkflowToolEntryPoint, ...]] = ("execute", "task", "serve")
