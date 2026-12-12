"""Builders for the model-facing output ``to_model_output`` returns.

Port of ``tools/model-output-builders.ts`` (upstream-eve/packages/eve/src).
"""

from __future__ import annotations

from typing import Any

from eve_python.tools.model_output import ToolModelOutput, ToolModelOutputPart


class _ToolOutput:
    @staticmethod
    def text(value: str) -> ToolModelOutput:
        return {"type": "text", "value": value}

    @staticmethod
    def error_text(value: str) -> ToolModelOutput:
        return {"type": "error-text", "value": value}

    @staticmethod
    def json(value: Any) -> ToolModelOutput:
        return {"type": "json", "value": value}

    @staticmethod
    def content(value: list[ToolModelOutputPart]) -> ToolModelOutput:
        return {"type": "content", "value": value}


class _ToolOutputPart:
    @staticmethod
    def text(text: str) -> ToolModelOutputPart:
        return {"type": "text", "text": text}

    @staticmethod
    def file(base64: str, *, media_type: str, filename: str | None = None) -> ToolModelOutputPart:
        return _file_part({"type": "data", "data": base64}, media_type, filename)

    @staticmethod
    def file_url(url: str, *, media_type: str, filename: str | None = None) -> ToolModelOutputPart:
        return _file_part({"type": "url", "url": url}, media_type, filename)


def _file_part(data: dict[str, Any], media_type: str, filename: str | None) -> ToolModelOutputPart:
    if filename is None:
        return {"type": "file", "data": data, "mediaType": media_type}
    return {"type": "file", "data": data, "mediaType": media_type, "filename": filename}


tool_output = _ToolOutput()
tool_output_part = _ToolOutputPart()
