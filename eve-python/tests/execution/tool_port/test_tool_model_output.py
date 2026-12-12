"""Port of ``execution/tool-port/tool-model-output.test.ts``."""

import re
from datetime import UTC, datetime

import pytest

from eve_python.execution.tool_port.tool_model_output import (
    normalize_tool_json_output,
    normalize_tool_model_output,
)
from eve_python.shared.missing import MISSING
from eve_python.tools.model_output_builders import tool_output, tool_output_part


def normalize(output: object) -> object:
    return normalize_tool_model_output(output=output, tool_call_id="call_1", tool_name="screenshot")


# describe("normalizeToolJsonOutput")


def test_normalizes_top_level_undefined_to_null() -> None:
    assert normalize_tool_json_output(MISSING, boundary="execute", tool_name="echo") is None


def test_rejects_non_json_serializable_values_with_the_boundary_in_the_error() -> None:
    with pytest.raises(Exception) as caught:
        normalize_tool_json_output(
            {"now": datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)},
            boundary="execute",
            tool_call_id="call_timestamp",
            tool_name="timestamp",
        )
    assert (
        'Tool "timestamp" call "call_timestamp" returned a non-JSON-serializable result. '
        "Expected a JSON-serializable value." in str(caught.value)
    )


# describe("normalizeToolModelOutput")

PIXEL = (
    "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAIAAAAlC+aJAAAAS0lEQVR42u3PQQkAAAgAsetfWiP4FgYrsKZeS0BAQEBAQ"
    "EBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEDgsqnc8OJg6Ln3AAAAAElFTkSuQmCC"
)


def test_normalizes_a_content_output_of_text_and_file_parts_into_the_ai_sdk_shape() -> None:
    output = {
        "type": "content",
        "value": [
            {"type": "text", "text": "Screenshot:"},
            {
                "type": "file",
                "data": {"type": "data", "data": PIXEL},
                "mediaType": "image/png",
                "filename": "pixel.png",
            },
        ],
    }
    assert normalize(output) == output


def test_accepts_outputs_built_with_the_tool_output_builders() -> None:
    assert normalize(tool_output.text("visible")) == {"type": "text", "value": "visible"}
    assert normalize(tool_output.json({"summary": "ok"})) == {
        "type": "json",
        "value": {"summary": "ok"},
    }
    assert normalize(
        tool_output.content(
            [
                tool_output_part.text("Screenshot:"),
                tool_output_part.file("aGVsbG8=", media_type="image/png"),
            ]
        )
    ) == {
        "type": "content",
        "value": [
            {"type": "text", "text": "Screenshot:"},
            {
                "type": "file",
                "data": {"type": "data", "data": "aGVsbG8="},
                "mediaType": "image/png",
            },
        ],
    }


def test_parses_https_file_urls_into_the_ai_sdk_s_url_shape() -> None:
    # Deviation: the URL stays a string (eve returns a URL object).
    url = "https://bucket.example.com/report.pdf?X-Amz-Signature=abc"
    assert normalize(
        tool_output.content(
            [tool_output_part.file_url(url, media_type="application/pdf", filename="report.pdf")]
        )
    ) == {
        "type": "content",
        "value": [
            {
                "type": "file",
                "data": {"type": "url", "url": url},
                "mediaType": "application/pdf",
                "filename": "report.pdf",
            }
        ],
    }


@pytest.mark.parametrize(
    ("label", "url", "expected"),
    [
        ("http URL", "http://minio.internal/a.pdf?X-Amz-Signature=secret", r"received a http: URL"),
        (
            "sandbox ref",
            "eve-sandbox:/workspace/.eve/attachments/a.pdf",
            r"received a eve-sandbox: URL",
        ),
        ("data URL", "data:application/pdf;base64,aGVsbG8=", r"received a data: URL"),
        ("relative path", "/workspace/a.pdf", r"received a value that is not a URL"),
    ],
)
def test_rejects_a_file_url_that_is_a_label_without_echoing_it(
    label: str, url: str, expected: str
) -> None:
    with pytest.raises(Exception) as caught:
        normalize(
            {
                "type": "content",
                "value": [
                    {
                        "type": "file",
                        "data": {"type": "url", "url": url},
                        "mediaType": "application/pdf",
                    }
                ],
            }
        )
    assert re.search(expected, str(caught.value))
    assert url not in str(caught.value)


@pytest.mark.parametrize(
    ("label", "data", "expected"),
    [
        (
            "raw Uint8Array payload",
            {"type": "data", "data": bytes([1, 2, 3])},
            r"base64 string, received raw bytes",
        ),
        ("raw untagged bytes", bytes([1, 2, 3]), r"base64 string, received raw bytes"),
        (
            "reference file-data tag",
            {"type": "reference", "reference": "file_abc"},
            r'"reference" is not supported yet',
        ),
        ("text file-data tag", {"type": "text", "text": "inline"}, r'"text" is not supported yet'),
        (
            "untagged string data",
            "aGVsbG8=",
            r'expected object, received string at "value\[0\]\.data"',
        ),
    ],
)
def test_rejects_content_file_parts_with_label(label: str, data: object, expected: str) -> None:
    with pytest.raises(Exception, match=expected):
        normalize(
            {"type": "content", "value": [{"type": "file", "data": data, "mediaType": "image/png"}]}
        )


def test_rejects_empty_content_part_arrays_with_the_to_model_output_error_identity() -> None:
    with pytest.raises(Exception) as caught:
        normalize({"type": "content", "value": []})
    assert (
        'Tool "screenshot" call "call_1" returned a non-JSON-serializable model output. '
        'Too small: expected array to have >=1 items at "value"' in str(caught.value)
    )


def test_rejects_unknown_content_part_types() -> None:
    with pytest.raises(
        Exception,
        match=r"Invalid discriminator value. Expected 'text' \| 'file' at \"value\[0\]\.type\"",
    ):
        normalize(
            {
                "type": "content",
                "value": [{"type": "media", "data": "aGVsbG8=", "mediaType": "image/png"}],
            }
        )


def test_rejects_unknown_output_types() -> None:
    with pytest.raises(
        Exception,
        match=r"Invalid discriminator value. Expected 'text' \| 'error-text' \| 'json' \| 'content' at \"type\"",  # noqa: E501
    ):
        normalize({"type": "markdown", "value": "# nope"})


# eve-python: the issue messages probed from eve's zod schema.


@pytest.mark.parametrize(
    ("output", "message"),
    [
        (
            {"type": "text", "value": 1},
            'Invalid input: expected string, received number at "value"',
        ),
        ({"type": "json"}, 'Invalid input: expected nonoptional, received undefined at "value"'),
        ("x", "Invalid input: expected object, received string"),
        (None, "Invalid input: expected object, received null"),
        ([], "Invalid input: expected object, received array"),
        (
            {"type": "content", "value": "x"},
            'Invalid input: expected array, received string at "value"',
        ),
        (
            {"type": "content", "value": [{"type": "text"}]},
            'Invalid input: expected string, received undefined at "value[0].text"',
        ),
        (
            {
                "type": "content",
                "value": [{"type": "file", "data": {"type": "data", "data": 1}, "mediaType": "a"}],
            },
            'Invalid input: expected string, received number at "value[0].data.data"',
        ),
        (
            {
                "type": "content",
                "value": [{"type": "file", "data": {"type": "data", "data": "x"}, "mediaType": ""}],
            },
            'Too small: expected string to have >=1 characters at "value[0].mediaType"',
        ),
        (
            {
                "type": "content",
                "value": [{"type": "file", "data": {"type": "x"}, "mediaType": "a"}],
            },
            "Invalid discriminator value. Expected 'data' | 'url' at \"value[0].data.type\"",
        ),
        (
            {
                "type": "content",
                "value": [
                    {
                        "type": "file",
                        "data": {"type": "url", "url": 1},
                        "mediaType": "a",
                        "filename": 2,
                    }
                ],
            },
            'Invalid input: expected string, received number at "value[0].data.url"; '
            'Invalid input: expected string, received number at "value[0].filename"',
        ),
    ],
)
def test_reports_zod_issue_messages(output: object, message: str) -> None:
    with pytest.raises(Exception) as caught:
        normalize(output)
    assert str(caught.value).endswith(message)
