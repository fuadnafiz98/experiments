"""Token estimates for model requests: four bytes of JSON per token, plus media.

Port of ``execution/model-port/token-estimate.ts`` (upstream-eve/packages/eve/src). eve measures
``JSON.stringify`` bytes; here ``json.dumps`` with compact separators and UTF-8. Sandbox file
references are not ported (``shared/attachments/sandbox-refs``), so they are never recognized;
eve's per-item measurement cache is not kept.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from eve_python.shared.attachments.media_metadata import (
    estimate_media_tokens,
    read_image_dimensions,
)
from eve_python.shared.missing import MISSING

HEADER_BASE64_CHARS = 96 * 1024
_REMOTE_URL = re.compile(r"^https?://", re.IGNORECASE)


@dataclass(frozen=True)
class Measurement:
    bytes: int
    media_tokens: int


_NULL_ITEM = Measurement(4, 0)


def measure_value_tokens(value: Any) -> Measurement:
    if _is_plain_array(value):
        return _measure_array(value)
    if _is_plain_record(value):
        return _measure_record(value)
    return _measure(value)


def estimate_tokens(value: Any) -> int:
    measured = measure_value_tokens(value)
    return math.ceil(measured.bytes / 4) + measured.media_tokens


def _is_plain_array(value: Any) -> bool:
    return isinstance(value, (list, tuple))


def _is_plain_record(value: Any) -> bool:
    return (
        isinstance(value, Mapping)
        and not _is_opaque_provider_part(value)
        and _estimate_file_part_tokens(value) is None
    )


def _measure_record(record: Mapping[str, Any]) -> Measurement:
    shell: dict[str, Any] = {}
    size = 0
    media_tokens = 0
    for key, item in record.items():
        if not _is_plain_array(item):
            shell[key] = item
            continue
        shell[key] = []
        measured = _measure_array(item)
        size += measured.bytes - 2
        media_tokens += measured.media_tokens
    measured = _measure(shell)
    return Measurement(size + measured.bytes, media_tokens + measured.media_tokens)


def _measure_array(items: Sequence[Any]) -> Measurement:
    size = 2 + max(0, len(items) - 1)
    media_tokens = 0
    for item in items:
        measured = _measure(item)
        if measured.bytes == 0:
            measured = _NULL_ITEM
        size += measured.bytes
        media_tokens += measured.media_tokens
    return Measurement(size, media_tokens)


def _measure(value: Any) -> Measurement:
    media_tokens = 0

    def replace(candidate: Any) -> Any:
        nonlocal media_tokens
        if candidate is MISSING:
            return MISSING
        if _is_opaque_provider_part(candidate):
            candidate = _without_encrypted_content(candidate)
        media = _estimate_file_part_tokens(candidate)
        if media is not None:
            media_tokens += media
            return {k: candidate[k] for k in ("mediaType", "type") if candidate.get(k) is not None}
        if isinstance(candidate, Mapping):
            out = {}
            for k, v in candidate.items():
                replaced = replace(v)
                if replaced is not MISSING:
                    out[k] = replaced
            return out
        if isinstance(candidate, (list, tuple)):
            return [None if (r := replace(v)) is MISSING else r for v in candidate]
        if isinstance(candidate, (bytes, bytearray)):
            return {str(i): b for i, b in enumerate(candidate)}
        return candidate

    replaced = replace(value)
    if replaced is MISSING:
        return Measurement(0, media_tokens)
    serialized = json.dumps(replaced, separators=(",", ":"), ensure_ascii=False, default=_default)
    return Measurement(len(serialized.encode("utf-8")), media_tokens)


def _default(value: Any) -> Any:
    json_schema = getattr(value, "json_schema", None)
    if json_schema is not None:
        return json_schema
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        return dump(mode="json")
    return str(value)


def _is_opaque_provider_part(value: Any) -> bool:
    return (
        isinstance(value, Mapping)
        and value.get("type") == "custom"
        and isinstance(value.get("providerOptions"), Mapping)
    )


def _without_encrypted_content(part: Mapping[str, Any]) -> dict[str, Any]:
    return {
        **part,
        "providerOptions": {
            provider: {k: v for k, v in options.items() if k != "encryptedContent"}
            if isinstance(options, Mapping)
            else options
            for provider, options in part["providerOptions"].items()
        },
    }


def _estimate_file_part_tokens(value: Any) -> int | None:
    if not isinstance(value, Mapping):
        return None
    if value.get("type") == "image" and value.get("image") is not None:
        media_type = value.get("mediaType")
        return _estimate_file_data_tokens(
            value["image"], media_type if isinstance(media_type, str) else "image/*"
        )
    if value.get("type") not in ("file", "media") or not isinstance(value.get("mediaType"), str):
        return None
    return _estimate_file_data_tokens(value.get("data"), value["mediaType"])


def _estimate_file_data_tokens(data: Any, media_type: str) -> int | None:
    if isinstance(data, Mapping) and isinstance(data.get("type"), str):
        kind = data["type"]
        if kind == "data":
            return _estimate_inline_tokens(data.get("data"), media_type)
        if kind in ("url", "reference"):
            return _estimate_remote_tokens(media_type)
        return None
    return _estimate_inline_tokens(data, media_type)


def _estimate_remote_tokens(media_type: str) -> int | None:
    return (
        estimate_media_tokens({"mediaType": media_type, "size": 0})
        if media_type.startswith("image/")
        else None
    )


def _estimate_inline_tokens(data: Any, media_type: str) -> int | None:
    if isinstance(data, str):
        if _REMOTE_URL.match(data):
            return _estimate_remote_tokens(media_type)
        encoded = data[data.index(",") + 1 :] if data.startswith("data:") else data
        size = (len(encoded) * 3) // 4
        return estimate_media_tokens(
            _with_header_metadata(_base64_header(encoded), media_type, size)
        )
    if isinstance(data, (bytes, bytearray, memoryview)):
        raw = bytes(data)
        return estimate_media_tokens(_with_header_metadata(raw, media_type, len(raw)))
    return None


def _base64_header(encoded: str) -> bytes:
    head = encoded[:HEADER_BASE64_CHARS]
    try:
        return base64.b64decode(head + "=" * (-len(head) % 4), validate=False)
    except (binascii.Error, ValueError):
        return b""


def _with_header_metadata(header: bytes, media_type: str, size: int) -> dict[str, Any]:
    if not media_type.startswith("image/"):
        return {"mediaType": media_type, "size": size}
    return {**(read_image_dimensions(header) or {}), "mediaType": media_type, "size": size}
