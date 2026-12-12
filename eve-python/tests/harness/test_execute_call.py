"""Port of ``harness/execute-call.test.ts``."""

from __future__ import annotations

from eve_python.harness.execute_call import extract_top_level_string_field


def test_extracts_a_top_level_string_field_from_an_incomplete_json_prefix() -> None:
    assert (
        extract_top_level_string_field('{"name":"notion__search","input":{"query":"he', "name")
        == "notion__search"
    )


def test_returns_undefined_while_the_string_value_is_still_incomplete() -> None:
    assert extract_top_level_string_field('{"name":"notion__sea', "name") is None


def test_ignores_nested_fields_with_the_same_key_inside_child_objects_or_arrays() -> None:
    assert (
        extract_top_level_string_field(
            '{"input":{"name":"nested_value","items":[{"name":"deep"}]},"name":"linear__list_issues"}',
            "name",
        )
        == "linear__list_issues"
    )
    assert (
        extract_top_level_string_field('{"input":{"name":"nested_value"},"other":1', "name") is None
    )


def test_decodes_json_escape_sequences_cleanly() -> None:
    assert extract_top_level_string_field('{"name":"tool_\\u0061\\"b","input":{}}', "name") == (
        'tool_a"b'
    )
