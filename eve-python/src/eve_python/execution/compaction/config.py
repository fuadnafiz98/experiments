"""The compaction config of a call: the session's measurements for the model and its window.

Port of ``execution/compaction/config.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.execution.compaction.engine import with_model_prompt_measurement


def compaction_config(
    compaction: Mapping[str, Any],
    reference: Mapping[str, Any],
    prompt: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    window = reference.get("contextWindowTokens")
    return {
        **with_model_prompt_measurement(compaction, reference["id"], prompt),
        **({"contextWindowTokens": window} if window is not None else {}),
    }
