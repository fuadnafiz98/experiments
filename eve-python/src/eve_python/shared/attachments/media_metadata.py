"""Media sizes and token estimates from file headers.

Port of ``shared/attachments/media-metadata.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

import math
import struct
from typing import Any, NotRequired, TypedDict


class MediaMetadata(TypedDict):
    mediaType: str
    size: int
    width: NotRequired[int]
    height: NotRequired[int]
    pages: NotRequired[int]


IMAGE_PATCH_PX = 28
MAX_IMAGE_TOKENS = 4_784
PDF_PAGE_TOKENS = 3_000


def estimate_media_tokens(metadata: MediaMetadata | dict[str, Any]) -> int:
    if metadata["mediaType"].startswith("image/"):
        width, height = metadata.get("width"), metadata.get("height")
        if width is None or height is None:
            return MAX_IMAGE_TOKENS
        patches = math.ceil(width / IMAGE_PATCH_PX) * math.ceil(height / IMAGE_PATCH_PX)
        return min(patches, MAX_IMAGE_TOKENS)
    if metadata["mediaType"] == "application/pdf" and metadata.get("pages") is not None:
        return metadata["pages"] * PDF_PAGE_TOKENS  # type: ignore[no-any-return]
    return math.ceil(metadata["size"] / 3)


GENERIC_MEDIA_TYPE = "application/octet-stream"
PDF_MEDIA_TYPE = "application/pdf"
INLINE_IMAGE_MEDIA_TYPES = frozenset({"image/gif", "image/jpeg", "image/png", "image/webp"})
_VERIFIABLE_MEDIA_TYPES = INLINE_IMAGE_MEDIA_TYPES | {"image/jpg", PDF_MEDIA_TYPE}


def verify_media_type(data: bytes, declared: str) -> str:
    normalized = declared.lower()
    checkable = (
        normalized.startswith("image/")
        or normalized == PDF_MEDIA_TYPE
        or normalized == GENERIC_MEDIA_TYPE
    )
    if not checkable:
        return declared
    detected = detect_image_media_type(data) or (PDF_MEDIA_TYPE if has_pdf_header(data) else None)
    if detected is not None:
        return detected
    return GENERIC_MEDIA_TYPE if normalized in _VERIFIABLE_MEDIA_TYPES else declared


def _ascii(data: bytes, start: int, end: int) -> str:
    return data[start:end].decode("latin-1")


def has_pdf_header(data: bytes) -> bool:
    return _ascii(data, 0, 5) == "%PDF-"


def detect_image_media_type(data: bytes) -> str | None:
    if len(data) >= 8 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if len(data) >= 3 and data[0] == 0xFF and data[1] == 0xD8 and data[2] == 0xFF:
        return "image/jpeg"
    if _ascii(data, 0, 6) in ("GIF87a", "GIF89a"):
        return "image/gif"
    if _ascii(data, 0, 4) == "RIFF" and _ascii(data, 8, 12) == "WEBP":
        return "image/webp"
    return None


def read_image_dimensions(data: bytes) -> dict[str, int] | None:
    if len(data) >= 24 and data[:4] == b"\x89PNG":
        return _dimensions(*struct.unpack(">II", data[16:24]))
    if len(data) >= 10 and _ascii(data, 0, 4) == "GIF8":
        return _dimensions(*struct.unpack("<HH", data[6:10]))
    if len(data) >= 4 and data[0] == 0xFF and data[1] == 0xD8:
        return _read_jpeg_dimensions(data)
    if len(data) >= 30 and _ascii(data, 0, 4) == "RIFF" and _ascii(data, 8, 12) == "WEBP":
        chunk = _ascii(data, 12, 16)
        if chunk == "VP8 ":
            width, height = struct.unpack("<HH", data[26:30])
            return _dimensions(width & 0x3FFF, height & 0x3FFF)
        if chunk == "VP8L":
            (bits,) = struct.unpack("<I", data[21:25])
            return _dimensions((bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1)
        if chunk == "VP8X":
            return _dimensions(_read_uint24(data, 24) + 1, _read_uint24(data, 27) + 1)
    return None


def _read_jpeg_dimensions(data: bytes) -> dict[str, int] | None:
    offset = 2
    while offset + 9 < len(data):
        if data[offset] != 0xFF:
            return None
        marker = data[offset + 1]
        if marker == 0xFF:
            offset += 1
            continue
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            (height,) = struct.unpack(">H", data[offset + 5 : offset + 7])
            (width,) = struct.unpack(">H", data[offset + 7 : offset + 9])
            return _dimensions(width, height)
        (length,) = struct.unpack(">H", data[offset + 2 : offset + 4])
        offset += 2 + length
    return None


def _read_uint24(data: bytes, offset: int) -> int:
    return data[offset] | (data[offset + 1] << 8) | (data[offset + 2] << 16)


def _dimensions(width: int, height: int) -> dict[str, int] | None:
    return {"height": height, "width": width} if width > 0 and height > 0 else None
