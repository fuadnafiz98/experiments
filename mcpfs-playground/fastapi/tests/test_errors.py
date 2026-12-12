"""HTTP and Pydantic errors from FastAPI, as mcpfs reports them."""

import json


def test_not_found(fapi, sdk, record):
    rest = fapi.run("tools/get_order", "--order_id", "ord_99999")
    tool = sdk.run("tools/get_order", "--order_id", "ord_99999")
    for name, result in (("fastapi-mcp", rest), ("sdk", tool)):
        assert result.returncode != 0
        assert "ord_99999" in result.stdout
        record("errors", f"{name} 404 exit", result.returncode)
        record("errors", f"{name} 404 output", result.stdout.strip()[:300])


def test_conflicts_carry_the_server_message(fapi, sdk):
    out_of_stock = fapi.run("tools/create_order", "--customer_id", "cus_00042", "--items", '[{"sku":"SKU-0003","qty":1}]')
    too_much = sdk.run("tools/refund_order", "--order_id", "ord_00001", "--amount", "100000", "--reason", "late")
    assert out_of_stock.returncode != 0 and "in stock" in out_of_stock.stdout
    assert too_much.returncode != 0 and "more than the order total" in too_much.stdout


def test_error_output_is_json(sdk, fapi, finding):
    result = sdk.run("tools/get_order", "--order_id", "nope")
    parsed = json.loads(result.stdout)
    assert parsed.get("isError") is True
    rest = fapi.run("tools/get_order", "--order_id", "nope")
    json.loads(rest.stdout)
    finding("errors", "A failed call prints the tool result as JSON with isError: true and exits nonzero, so scripts can branch on the exit code and still read the server's message.")


def test_sdk_hides_messages_from_unexpected_exceptions(finding):
    """MCP SDK 2.x reports anything but ToolError as a bare crash message."""
    import asyncio

    from mcp import Client
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    server = MCPServer("errors")

    @server.tool()
    def plain(order_id: str) -> str:
        raise ValueError(f"Order {order_id} was not found.")

    @server.tool()
    def anticipated(order_id: str) -> str:
        raise ToolError(f"Order {order_id} was not found.")

    async def texts():
        async with Client(server) as client:
            return [(await client.call_tool(name, {"order_id": "ord_1"})).content[0].text for name in ("plain", "anticipated")]

    plain_text, anticipated_text = asyncio.run(texts())
    assert plain_text == "Error executing tool plain"
    assert "Order ord_1 was not found." in anticipated_text
    finding("errors", "When porting FastAPI handlers to MCP SDK 2.x tools, raise ToolError for HTTPException. A ValueError or any other exception reaches the agent only as 'Error executing tool <name>', so a 404 looks the same as a crash.")
