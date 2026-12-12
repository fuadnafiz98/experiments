"""Content digests for declarations and memoized values.

Port of ``definitions/memo-version.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from eve_python.protocol.events.json import js_stringify
from eve_python.shared.sha256 import sha256_base64_url

MEMOS_CAP = 4 * 1024 * 1024


def memo_bytes(result: Any) -> int:
    return len(js_stringify(result).encode("utf-8"))


def canonical_json(value: Any) -> str:
    if value is None or not isinstance(value, (dict, list, tuple)):
        return js_stringify(value)
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(canonical_json(entry) for entry in value) + "]"
    return (
        "{"
        + ",".join(f"{js_stringify(key)}:{canonical_json(value[key])}" for key in sorted(value))
        + "}"
    )


def digest_of(value: Any) -> str:
    return sha256_base64_url(canonical_json(value))[:22]


def declaration_version_for(declaration: Any) -> str:
    return digest_of(declaration)


def override_declaration_version(base_version: str | None, override: Mapping[str, Any]) -> str:
    return digest_of({"base": base_version, **override})
