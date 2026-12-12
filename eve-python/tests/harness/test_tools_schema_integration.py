"""Port of ``harness/tools-schema.integration.test.ts``.

eve sends the tool set through a model provider with a recording ``fetch``; the
provider round trip belongs to the model port (``execution/model_port``), so this port checks
what ``build_tool_set`` hands the provider: the declared parameters, ``strict: false``, and that
the lowered schema still rejects invalid inputs.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import BaseModel, Field

from eve_python.harness.execute_tool import HarnessToolDefinition
from eve_python.harness.tools import build_tool_set
from eve_python.testing.matchers import match_object
from eve_python.tools.schema import to_input_schema, to_model_schema

input_schema: dict[str, Any] = {
    "type": "object",
    "properties": {
        "query": {"type": "string"},
        "customView": {"type": "string", "minLength": 1},
        "filters": {
            "type": "object",
            "properties": {"team": {"type": "string"}, "state": {"type": "string"}},
            "required": ["team"],
            "additionalProperties": False,
        },
    },
    "required": ["query"],
    "additionalProperties": False,
}


class Filters(BaseModel):
    team: str
    state: str = Field(default=None)  # type: ignore[assignment]


class ListIssues(BaseModel):
    query: str
    customView: str = Field(default=None, min_length=1)  # type: ignore[assignment]
    filters: Filters = Field(default=None)  # type: ignore[assignment]


async def _issues(*_args: Any) -> dict[str, Any]:
    return {"issues": []}


@pytest.mark.parametrize(
    ("name", "schema"),
    [
        ("MCP JSON Schema", lambda: to_input_schema(input_schema)),
        ("authored pydantic schema", lambda: ListIssues),
    ],
)
async def test_preserves_optional_fields_through_the_model_provider_boundary(
    name: str, schema: Any
) -> None:
    definition = HarnessToolDefinition(
        name="linear__list_issues",
        description="Search issues by query or saved custom view.",
        input_schema=schema(),
        execute=_issues,
    )
    tools = build_tool_set(
        describe=lambda d: d.description, tools={"linear__list_issues": definition}
    )
    declared = tools["linear__list_issues"]
    assert declared.name == "linear__list_issues"
    assert declared.spec.strict is False
    if name == "MCP JSON Schema":
        assert declared.spec.params == input_schema
    else:
        match_object(
            declared.spec.params,
            {"type": "object", "required": ["query"], "additionalProperties": False},
        )
        assert set(declared.spec.params["properties"]) == {"query", "customView", "filters"}

    validation = to_model_schema(definition.input_schema, "input").validate
    for input in [
        {},
        {"query": "sandbox error", "customView": ""},
        {"query": "error", "filters": {}},
    ]:
        match_object(await validation(input), {"success": False})
