"""Port of ``execution/model-port/request-envelope.test.ts``.

eve's tools carry Zod or ``jsonSchema()`` input schemas; here a tool's ``inputSchema`` is a JSON
Schema dict, a schema object with ``json_schema``, or a callable returning one.
"""

from typing import Any

from eve_python.execution.model_port.request_envelope import estimate_request_envelope

history: list[Any] = [{"role": "user", "content": "Continue."}]


async def estimate(tools: dict[str, Any], instructions: str = "System policy.") -> int:
    return await estimate_request_envelope(
        history=history, instructions=instructions, messages=history, tools=tools
    )


def query_schema(description: str | None = None) -> dict[str, Any]:
    query: dict[str, Any] = {"type": "string"}
    if description is not None:
        query["description"] = description
    return {"type": "object", "properties": {"query": query}, "required": ["query"]}


async def test_includes_authored_schema_descriptions() -> None:
    small = await estimate({"search": {"inputSchema": query_schema()}})
    large = await estimate({"search": {"inputSchema": query_schema("catalog policy " * 1_000)}})
    assert large - small > 3_000


async def test_resolves_lazy_json_schemas_before_estimating() -> None:
    schema = {"type": "object", "description": "catalog policy " * 1_000}
    resolutions = 0
    eager = await estimate({"search": {"inputSchema": schema}})

    def lazy() -> dict[str, Any]:
        nonlocal resolutions
        resolutions += 1
        return schema

    deferred = await estimate({"search": {"inputSchema": lazy}})
    assert deferred == eager
    assert deferred > 3_000
    assert resolutions == 1


async def test_includes_provider_identifiers_and_configured_arguments() -> None:
    def provider(domain: str) -> dict[str, Any]:
        return {
            "search": {
                "type": "provider",
                "isProviderExecuted": True,
                "id": "test.search",
                "args": {"domain": domain},
                "inputSchema": {"type": "object", "properties": {}},
            }
        }

    small = await estimate(provider("example.com"))
    large = await estimate(provider("example.com " * 1_000))
    assert large - small > 2_000


async def test_counts_only_request_only_additions_beyond_the_projected_history() -> None:
    base = await estimate_request_envelope(
        history=history, messages=history, tools={}, instructions="System policy."
    )
    repeated_history = [*history, {"role": "user", "content": "history " * 1_000}]
    stable = await estimate_request_envelope(
        history=repeated_history, messages=repeated_history, tools={}, instructions="System policy."
    )
    assert stable == base
    with_retry = await estimate_request_envelope(
        history=history,
        messages=[*history, {"role": "user", "content": "Retry note " * 1_000}],
        tools={},
        instructions="System policy.",
    )
    assert with_retry - base > 2_000
