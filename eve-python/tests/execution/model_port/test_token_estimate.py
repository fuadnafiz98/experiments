"""Port of ``execution/model-port/token-estimate.test.ts``."""

import json
import math
from typing import Any

import pytest

from eve_python.execution.model_port.token_estimate import estimate_tokens
from eve_python.shared.missing import MISSING


def _js(value: Any, in_array: bool = False) -> Any:
    """``JSON.stringify``'s view of a value: undefined and functions are null in arrays and
    dropped from objects."""
    if isinstance(value, dict):
        return {
            key: _js(item)
            for key, item in value.items()
            if item is not MISSING and not callable(item)
        }
    if isinstance(value, (list, tuple)):
        return [None if item is MISSING or callable(item) else _js(item, True) for item in value]
    return value


def serialized_tokens(value: Any) -> int:
    text = json.dumps(_js(value), separators=(",", ":"), ensure_ascii=False)
    return math.ceil(len(text.encode("utf-8")) / 4)


def text(role: str, value: str) -> dict[str, Any]:
    return {"role": role, "content": [{"type": "text", "text": value}]}


history: list[Any] = [
    text("user", "héllo wörld ✓ " * 40),
    text("assistant", "a" * 1001),
    {
        "role": "tool",
        "content": [
            {"type": "tool-result", "toolCallId": "c1", "output": {"rows": [1, 2, {"x": None}]}}
        ],
    },
    {"role": "user", "content": 'mutable "quoted" \\ text\n'},
]


def test_measures_arrays_exactly_as_one_json_document() -> None:
    for value in [history, [], [MISSING, None, 3, "s"], [[1, [2]], {"a": []}]]:
        assert estimate_tokens(value) == serialized_tokens(value)


def test_measures_records_with_array_fields_exactly_as_one_json_document() -> None:
    envelope = {
        "instructions": "Be brief.",
        "messages": history,
        "skipped": MISSING,
        "tools": [{"name": "fetch", "description": "Fetch.", "inputSchema": {"type": "object"}}],
    }
    assert estimate_tokens(envelope) == serialized_tokens(envelope)
    assert estimate_tokens({"messages": []}) == serialized_tokens({"messages": []})
    dictionary: dict[str, Any] = {"__proto__": [1, 2, 3], "messages": history}
    assert estimate_tokens(dictionary) == serialized_tokens(dictionary)


def test_returns_the_same_estimate_when_messages_are_measured_again() -> None:
    first = estimate_tokens(history)
    assert estimate_tokens(history) == first
    assert estimate_tokens(history[1:]) == serialized_tokens(history[1:])


def test_sees_changes_to_messages() -> None:
    message = {"role": "user", "content": "short"}
    before = estimate_tokens([message])
    message["content"] = "much longer content " * 20
    assert estimate_tokens([message]) > before
    assert estimate_tokens([message]) == serialized_tokens([message])


def test_measures_a_message_again_when_a_nested_part_changes() -> None:
    content: list[Any] = [{"type": "tool-result", "toolCallId": "c1", "output": "short"}]
    message = {"role": "tool", "content": content}
    before = estimate_tokens([message])
    content.append({"type": "tool-result", "toolCallId": "c2", "output": "x" * 40_000})
    assert estimate_tokens([message]) == serialized_tokens([message])
    assert estimate_tokens([message]) > before + 9_000


def test_measures_a_frozen_message_holding_a_url_or_bytes_again_when_they_change() -> None:
    pytest.skip("JavaScript URL objects and frozen-object caching have no Python counterpart.")


def test_respects_to_json_functions_and_getters_without_caching_dynamic_output() -> None:
    pytest.skip("toJSON and property getters are JavaScript serialization hooks.")


def test_drops_encrypted_provider_content_and_counts_file_parts_as_media() -> None:
    opaque = {
        "type": "custom",
        "providerOptions": {"openai": {"encryptedContent": "x" * 5000, "itemId": "i"}},
    }
    assert estimate_tokens([opaque]) < 100
    file = {"type": "file", "mediaType": "application/pdf", "data": "QUJD" * 4000}
    media = estimate_tokens([file]) - estimate_tokens([])
    assert (
        abs(estimate_tokens({"messages": [file]}) - estimate_tokens({"messages": []}) - media) <= 1
    )
