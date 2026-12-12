"""What each FastAPI integration looks like once mounted."""

import json
import os

import pytest
from mcp import Client

FAPI_TOOLS = {"list_customers", "get_customer", "list_products", "list_orders", "get_order", "create_order",
              "refund_order", "sales_report", "slow_operation", "get_stats", "echo"}
SDK_TOOLS = {"find_customers", "get_order", "create_order", "refund_order", "slow_operation", "sales_report", "get_stats"}


def test_fastapi_mcp_turns_every_route_into_a_tool(fapi, finding):
    assert set(os.listdir(fapi.path / "tools")) == FAPI_TOOLS
    assert not (fapi.path / "resources").exists()
    finding("discovery", "fastapi-mcp exposes each route as a tool named by its operation_id. It publishes no resources, so the mount has only tools/ and search.")


def test_sdk_server_has_tools_and_listed_resources(sdk, finding):
    assert set(os.listdir(sdk.path / "tools")) == SDK_TOOLS
    resources = sorted(str(p.relative_to(sdk.path / "resources")) for p in (sdk.path / "resources").rglob("*") if p.is_file())
    assert resources == ["orders/catalog/products", "orders/stats/live"]
    finding("discovery", "The SDK server's resource template orders://customers/{customer_id} does not appear in the mount. Templates need a concrete --resource URI at mount time.")


def test_help_shows_pydantic_constraints(fapi, sdk, record):
    fapi_help = fapi.run("tools/list_customers", "--help").stdout
    assert '"free", "pro", "enterprise"' in fapi_help and "maximum  100" in fapi_help and "default  20" in fapi_help
    create = fapi.run("tools/create_order", "--help").stdout
    sdk_create = sdk.run("tools/create_order", "--help").stdout
    record("discovery", "fastapi-mcp create_order help lines", len(create.splitlines()))
    record("discovery", "sdk create_order help lines", len(sdk_create.splitlines()))
    assert "--customer_id (required)" in create and "--items (required)" in create
    assert "--customer_id (required)" in sdk_create and "--items (required)" in sdk_create


def test_fastapi_mcp_puts_response_docs_in_the_description(fapi, finding, record):
    description = fapi.run("tools/get_order", "--help").stdout.split("SYNOPSIS")[0]
    assert "### Responses" in description
    record("discovery", "fastapi-mcp get_order description characters", len(description))
    finding("discovery", "fastapi-mcp appends a Responses section, with example and schema text, to every tool description. A gateway would send that text with every request; mcpfs shows it only when a tool's --help is read.")


def test_sdk_tools_declare_output_schemas(sdk, fapi, finding):
    assert "No output schema supplied." not in sdk.run("tools/get_order", "--help").stdout
    assert "No output schema supplied." in fapi.run("tools/get_order", "--help").stdout
    finding("results", "MCP SDK tools with return type annotations declare an output schema and return structuredContent, so mcpfs prints compact JSON. fastapi-mcp returns the REST body as indented text, which mcpfs prints verbatim.")


def test_input_schema_xattr_matches_tools_list(sdk_server, sdk):
    import asyncio

    async def listed():
        async with Client(sdk_server.url) as client:
            return {tool.name: tool.input_schema for tool in (await client.list_tools()).tools}

    tools = asyncio.run(listed())
    for name in SDK_TOOLS:
        mounted = json.loads(os.getxattr(sdk.path / "tools" / name, "user.mcp.input_schema"))
        assert mounted == tools[name], name


def test_search_is_local_and_matches_descriptions(fapi, record):
    import time
    started = time.monotonic()
    result = fapi.run("search", "--tools", "refund")
    record("discovery", "search seconds", round(time.monotonic() - started, 4))
    assert result.stdout.split() == ["tools/refund_order"]
    assert fapi.run("search", "out of stock").stdout.split() == ["tools/create_order"]
