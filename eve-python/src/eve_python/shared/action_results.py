"""Ordering runtime action results by the calls waiting for them.

Port of ``shared/action-results.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def resolve_runtime_action_results_for_call_ids[R: Mapping[str, Any]](
    *, pending_call_ids: Sequence[str], results: Sequence[R]
) -> list[R] | None:
    pending = set(pending_call_ids)
    by_call_id: dict[str, R] = {}
    for result in results:
        if result["callId"] not in pending:
            continue
        by_call_id[result["callId"]] = result
    ordered: list[R] = []
    for call_id in pending_call_ids:
        found = by_call_id.get(call_id)
        if found is None:
            return None
        ordered.append(found)
    return ordered
