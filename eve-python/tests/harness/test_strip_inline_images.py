"""Port of ``harness/strip-inline-images.test.ts``."""

from typing import Any

import pytest

from eve_python.harness.strip_inline_images import strip_inline_images


def test_replaces_user_assistant_and_tool_result_images_with_text_and_keeps_other_parts() -> None:
    pytest.skip(
        "Its first image is a sandbox ref (encodeSandboxRef); sandbox attachments are roadmap "
        "3.x in docs/plan.md. The rest of the case runs in the test below."
    )


def test_replaces_images_with_text_and_keeps_other_parts_without_sandbox_refs() -> None:
    messages: list[dict[str, Any]] = [
        {
            "content": [
                {"text": "Compare these.", "type": "text"},
                {
                    "data": bytes([1]),
                    "filename": "thumb.png",
                    "mediaType": "image/png",
                    "type": "file",
                },
                {"image": "https://example.com/a.jpg", "type": "image"},
                {
                    "data": bytes([1]),
                    "filename": "report.pdf",
                    "mediaType": "application/pdf",
                    "type": "file",
                },
            ],
            "role": "user",
        },
        {
            "content": [
                {
                    "output": {
                        "type": "content",
                        "value": [
                            {"text": "Screenshot taken.", "type": "text"},
                            {"data": "AAAA", "mediaType": "image/png", "type": "image-data"},
                        ],
                    },
                    "toolCallId": "call-1",
                    "toolName": "screenshot",
                    "type": "tool-result",
                }
            ],
            "role": "tool",
        },
    ]
    assert strip_inline_images(messages) == [
        {
            "content": [
                {"text": "Compare these.", "type": "text"},
                {
                    "text": "Omitted image thumb.png (image/png): rejected by the model provider.",
                    "type": "text",
                },
                {
                    "text": "Omitted image file (image): rejected by the model provider.",
                    "type": "text",
                },
                messages[0]["content"][3],
            ],
            "role": "user",
        },
        {
            "content": [
                {
                    "output": {
                        "type": "content",
                        "value": [
                            {"text": "Screenshot taken.", "type": "text"},
                            {
                                "text": "Omitted image file (image/png): rejected by the model provider.",  # noqa: E501
                                "type": "text",
                            },
                        ],
                    },
                    "toolCallId": "call-1",
                    "toolName": "screenshot",
                    "type": "tool-result",
                }
            ],
            "role": "tool",
        },
    ]


def test_returns_messages_without_images_unchanged() -> None:
    messages: list[dict[str, Any]] = [
        {"content": "Hello.", "role": "user"},
        {"content": [{"text": "Hi.", "type": "text"}], "role": "assistant"},
    ]
    stripped = strip_inline_images(messages)
    assert stripped[0] is messages[0]
    assert stripped[1] is messages[1]
