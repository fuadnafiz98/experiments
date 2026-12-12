"""Replaces inline images in model messages with a text note, after a provider rejected them.

Port of ``harness/strip-inline-images.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any


def strip_inline_images(messages: Sequence[Mapping[str, Any]]) -> list[Any]:
    out: list[Any] = []
    for message in messages:
        content = message.get("content")
        if not isinstance(content, list):
            out.append(message)
            continue
        stripped = [_strip_part(part) for part in content]
        changed = any(part is not content[index] for index, part in enumerate(stripped))
        out.append({**message, "content": stripped} if changed else message)
    return out


def _strip_part(part: Mapping[str, Any]) -> Mapping[str, Any]:
    if _is_image(part):
        return _omitted_image(part)
    output = part.get("output")
    if part.get("type") != "tool-result" or not isinstance(output, Mapping):
        return part
    if output.get("type") != "content":
        return part
    value = output.get("value") or []
    if not any(_is_image(item) for item in value):
        return part
    return {**part, "output": {**output, "value": [_strip_part(item) for item in value]}}


def _is_image(part: Mapping[str, Any]) -> bool:
    type_ = part.get("type")
    media_type = part.get("mediaType")
    return (
        type_ == "image"
        or (isinstance(type_, str) and type_.startswith("image-"))
        or (isinstance(media_type, str) and media_type.lower().startswith("image"))
    )


def _omitted_image(part: Mapping[str, Any]) -> dict[str, Any]:
    media_type = part.get("mediaType")
    media = media_type if isinstance(media_type, str) else "image"
    return {
        "text": f"Omitted image {_image_name(part)} ({media}): rejected by the model provider.",
        "type": "text",
    }


def _image_name(part: Mapping[str, Any]) -> str:
    # eve names an image staged in the sandbox by its path (`eve-sandbox:` URLs). Sandbox
    # attachments are a later roadmap item, so file data here never is one.
    filename = part.get("filename")
    return filename if isinstance(filename, str) and len(filename) > 0 else "file"
