"""The structured reply tool a turn with an output schema answers through.

Port of ``harness/final-output.ts`` (upstream-eve/packages/eve/src). eve lowers the schema
with ``defineJsonSchema``/``toModelSchema`` into an AI SDK schema object; tool schemas in
eve-python are plain JSON Schema dicts, so the tool carries a copy of the schema itself.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any, Final

from eve_python.protocol.reply_tool import REPLY_TOOL_NAME

_REPLY_TOOL_DESCRIPTION = (
    "Reply with your final answer in the required structure by calling this tool. "
    "Call it when you are done, as your final step; do not answer in prose."
)

FINAL_OUTPUT_BESIDE_PENDING_CALLS: Final = (
    "Your reply wasn't delivered because other calls in this response were still running. "
    f"Use their results, then call {REPLY_TOOL_NAME} again."
)

FINAL_OUTPUT_MISSING: Final = (
    "Your reply wasn't delivered because text doesn't reach the caller on this turn. "
    f"Call {REPLY_TOOL_NAME} with your final answer in the required structure. "
    "Do not repeat completed work and do not mention this notice."
)


def build_final_output_tool(schema: Mapping[str, Any]) -> dict[str, Any]:
    model_schema = copy.deepcopy(dict(schema))
    return {
        "description": _REPLY_TOOL_DESCRIPTION,
        "inputSchema": model_schema,
        "outputSchema": model_schema,
    }
