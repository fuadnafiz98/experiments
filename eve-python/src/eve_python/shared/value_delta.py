"""Snapshots of plain values.

Port of ``snapshotValue`` from ``shared/value-delta.ts`` (upstream-eve/packages/eve/src): a
deep copy of plain dicts and lists; other values are kept as they are.
"""

from typing import Any, cast


def snapshot_value[T](value: T) -> T:
    if isinstance(value, list):
        return [snapshot_value(entry) for entry in value]  # type: ignore[return-value]
    if isinstance(value, tuple):
        return [snapshot_value(entry) for entry in value]  # type: ignore[return-value]
    if type(value) is dict:
        source: dict[str, Any] = cast(dict[str, Any], value)
        copied: dict[str, Any] = {key: snapshot_value(entry) for key, entry in source.items()}
        return copied  # type: ignore[return-value]
    return value
