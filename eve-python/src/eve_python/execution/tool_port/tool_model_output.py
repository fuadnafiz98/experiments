"""Checking and normalizing what a tool's ``to_model_output`` returns.

Port of ``execution/tool-port/tool-model-output.ts`` (upstream-eve/packages/eve/src). eve checks
the output with a zod schema and reports zod's issues; ``_parse_model_output`` checks the same
shape and reports the same messages, in the same order (``<message> at "<path>"``, joined with
``"; "``).

Deviation: an ``https:`` file URL stays a string (eve turns it into a ``URL`` object, which is not
JSON); it is checked the same way.
"""

from __future__ import annotations

import urllib.parse
from collections.abc import Mapping
from typing import Any

from eve_python.context.key import ContextKey
from eve_python.context.keys import SandboxKey
from eve_python.context.logging import create_logger
from eve_python.shared.missing import MISSING
from eve_python.shared.tool_output_serialization import (
    normalize_tool_json_output,
    with_tool_output_serialization_error,
)
from eve_python.tools.model_output import (
    ToolModelOutputContext,
    default_tool_model_output,
)

__all__ = [
    "ToolModelOutputValue",
    "normalize_tool_json_output",
    "normalize_tool_model_output",
    "tool_model_output_context",
]

type ToolModelOutputValue = dict[str, Any]

_log = create_logger("harness.tool-model-output")

_WarnedKey: ContextKey[list[str]] = ContextKey("eve.toolModelOutput.warned")

_CONTENT_FILE_WARN_BYTES = 3 * 1024 * 1024

_UNSUPPORTED_FILE_DATA_TAGS = {"reference", "text"}


def tool_model_output_context(
    ctx: Any, tool_name: str, call_id: str, *, sandbox_outlives_call: bool = True
) -> ToolModelOutputContext:
    async def get_active_sandbox() -> Any:
        access = ctx.get(SandboxKey)
        return None if access is None else (await access.get()) or None

    async def get_sandbox() -> Any:
        return await get_active_sandbox() if sandbox_outlives_call else None

    def warn_once(id: str, message: str, fields: dict[str, Any] | None = None) -> None:
        seen = ctx.get(_WarnedKey) or []
        if id in seen:
            return
        ctx.set(_WarnedKey, [*seen, id])
        _log.warn(message, {"toolName": tool_name, **(fields or {})})

    return ToolModelOutputContext(
        call_id=call_id,
        tool_name=tool_name,
        get_sandbox=get_sandbox,
        default_model_output=default_tool_model_output,
        warn_once=warn_once,
        call_sandbox=get_active_sandbox,
    )


def normalize_tool_model_output(
    *, output: Any, tool_name: str, tool_call_id: str | None = None
) -> ToolModelOutputValue:
    def run() -> ToolModelOutputValue:
        _assert_supported_file_part_data(output)
        issues: list[tuple[str, list[Any]]] = []
        _parse_model_output(output, issues)
        if issues:
            raise TypeError(_format_issues(issues))
        parsed: Mapping[str, Any] = output
        type = parsed["type"]
        if type == "json":
            return {
                "type": "json",
                "value": normalize_tool_json_output(
                    parsed.get("value", MISSING),
                    boundary="toModelOutput",
                    tool_call_id=tool_call_id,
                    tool_name=tool_name,
                ),
            }
        if type == "content":
            return {
                "type": "content",
                "value": [_normalize_content_part(part, tool_name) for part in parsed["value"]],
            }
        return {"type": type, "value": parsed["value"]}

    return with_tool_output_serialization_error(
        run, boundary="toModelOutput", tool_call_id=tool_call_id, tool_name=tool_name
    )


def _normalize_content_part(part: Mapping[str, Any], tool_name: str) -> dict[str, Any]:
    if part["type"] == "text":
        return {"type": "text", "text": part["text"]}
    data = part["data"]
    out: dict[str, Any] = {"type": "file"}
    if data["type"] == "data":
        _warn_oversized_file_payload(data["data"], part["mediaType"], tool_name)
        out["data"] = {"type": "data", "data": data["data"]}
    else:
        out["data"] = {"type": "url", "url": _parse_file_url(data["url"])}
    out["mediaType"] = part["mediaType"]
    if "filename" in part and part["filename"] is not MISSING:
        out["filename"] = part["filename"]
    return out


def _parse_file_url(value: str) -> str:
    parsed = urllib.parse.urlsplit(value) if _can_parse_url(value) else None
    if parsed is None or parsed.scheme.lower() != "https":
        received = (
            "a value that is not a URL" if parsed is None else f"a {parsed.scheme.lower()}: URL"
        )
        raise TypeError(
            f"Expected file content part url to be an https: URL, received {received}."
        )
    return value


def _can_parse_url(value: str) -> bool:
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError:
        return False
    return parsed.scheme != "" and parsed.scheme[0].isalpha()


def _assert_supported_file_part_data(output: Any) -> None:
    if not isinstance(output, Mapping):
        return
    if output.get("type") != "content" or not isinstance(output.get("value"), list):
        return
    for part in output["value"]:
        if not isinstance(part, Mapping) or part.get("type") != "file":
            continue
        data = part.get("data")
        tagged = data.get("data") if isinstance(data, Mapping) else None
        if _is_binary_payload(data) or _is_binary_payload(tagged):
            raise TypeError(
                "Expected file content part data to be a base64 string, received raw bytes. "
                "Base64-encode binary payloads before returning them from toModelOutput."
            )
        tag = data.get("type") if isinstance(data, Mapping) else None
        if isinstance(tag, str) and tag in _UNSUPPORTED_FILE_DATA_TAGS:
            raise TypeError(
                f'File content part data tag "{tag}" is not supported yet; '
                'use { type: "data" } with a base64 string or { type: "url" } with an https: URL.'
            )


def _warn_oversized_file_payload(payload: str, media_type: str, tool_name: str) -> None:
    estimated_bytes = (len(payload) * 3) // 4
    if estimated_bytes <= _CONTENT_FILE_WARN_BYTES:
        return
    _log.warn(
        "content-part file payload exceeds the inline size guideline — it is persisted in "
        "history and re-sent on every subsequent model call",
        {
            "estimatedBytes": estimated_bytes,
            "mediaType": media_type,
            "toolName": tool_name,
            "warnBytes": _CONTENT_FILE_WARN_BYTES,
        },
    )


def _is_binary_payload(value: Any) -> bool:
    return isinstance(value, (bytes, bytearray, memoryview))


# --- the zod schema, by hand ------------------------------------------------------------------


def _received(value: Any) -> str:
    if value is MISSING:
        return "undefined"
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, (list, tuple)):
        return "array"
    if isinstance(value, Mapping):
        return "object"
    return "object"


def _expect(kind: str, value: Any, path: list[Any], issues: list[tuple[str, list[Any]]]) -> bool:
    if _received(value) == kind:
        return True
    issues.append((f"Invalid input: expected {kind}, received {_received(value)}", path))
    return False


def _discriminator(
    value: Any, options: tuple[str, ...], path: list[Any], issues: list[tuple[str, list[Any]]]
) -> str | None:
    if not _expect("object", value, path, issues):
        return None
    type = value.get("type", MISSING)
    if type not in options:
        expected = " | ".join(f"'{option}'" for option in options)
        issues.append((f"Invalid discriminator value. Expected {expected}", [*path, "type"]))
        return None
    return str(type)


def _field(value: Mapping[str, Any], key: str) -> Any:
    return value.get(key, MISSING)


def _parse_model_output(output: Any, issues: list[tuple[str, list[Any]]]) -> None:
    type = _discriminator(output, ("text", "error-text", "json", "content"), [], issues)
    if type is None:
        return
    value = _field(output, "value")
    if type in ("text", "error-text"):
        _expect("string", value, ["value"], issues)
    elif type == "json":
        if value is MISSING:
            issues.append(("Invalid input: expected nonoptional, received undefined", ["value"]))
    elif _expect("array", value, ["value"], issues):
        if len(value) < 1:
            issues.append(("Too small: expected array to have >=1 items", ["value"]))
        for index, part in enumerate(value):
            _parse_part(part, ["value", index], issues)


def _parse_part(part: Any, path: list[Any], issues: list[tuple[str, list[Any]]]) -> None:
    type = _discriminator(part, ("text", "file"), path, issues)
    if type is None:
        return
    if type == "text":
        _expect("string", _field(part, "text"), [*path, "text"], issues)
        return
    data = _field(part, "data")
    data_type = _discriminator(data, ("data", "url"), [*path, "data"], issues)
    if data_type is not None:
        _expect("string", _field(data, data_type), [*path, "data", data_type], issues)
    media_type = _field(part, "mediaType")
    if _expect("string", media_type, [*path, "mediaType"], issues) and len(media_type) < 1:
        issues.append(("Too small: expected string to have >=1 characters", [*path, "mediaType"]))
    filename = _field(part, "filename")
    if filename is not MISSING:
        _expect("string", filename, [*path, "filename"], issues)


def _format_path(path: list[Any]) -> str:
    out = ""
    for segment in path:
        if isinstance(segment, int):
            out += f"[{segment}]"
        else:
            out += segment if out == "" else f".{segment}"
    return out


def _format_issues(issues: list[tuple[str, list[Any]]]) -> str:
    return "; ".join(
        message if len(path) == 0 else f'{message} at "{_format_path(path)}"'
        for message, path in issues
    )

