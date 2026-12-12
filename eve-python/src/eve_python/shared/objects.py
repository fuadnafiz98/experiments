"""Deep merge of plain objects.

Port of ``shared/objects.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.shared.guards import is_plain_record


def merge_objects(base: Mapping[str, Any], overrides: Mapping[str, Any] | None) -> dict[str, Any]:
    merged: dict[str, Any] = {**base, **(overrides or {})}
    for key, override_value in (overrides or {}).items():
        base_value = base.get(key)
        if is_plain_record(base_value) and is_plain_record(override_value):
            merged[key] = merge_objects(base_value, override_value)
    return merged
