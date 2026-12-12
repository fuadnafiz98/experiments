"""Serve the Orders API's store with hand-written tools and resources from the MCP Python SDK 2.x.

    .venv/bin/python serve_sdk.py --port 8802 [--token SECRET]

The MCP endpoint is http://127.0.0.1:PORT/mcp/ (note the trailing slash: Starlette
redirects /mcp to /mcp/, and mcpfs does not follow redirects). With --token, requests
need "Authorization: Bearer SECRET".
"""

from __future__ import annotations

import argparse
import contextlib
import json
from decimal import Decimal

import uvicorn
from fastapi import FastAPI, HTTPException
from mcp.server.caching import CacheHint
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel
from starlette.responses import JSONResponse

from orders import Customer, Order, OrderCreate, OrderItem, RefundReason, RefundRequest, Store


class Report(BaseModel):
    rows: int
    bytes: int


def build(token: str | None = None, resource_ttl_ms: int | None = None) -> FastAPI:
    store = Store()
    # The SDK marks every resource read as immediately stale (ttlMs 0) unless a cache hint says otherwise.
    hints = {"resources/read": CacheHint(ttl_ms=resource_ttl_ms)} if resource_ttl_ms else None
    mcp = MCPServer("orders-sdk", instructions="Customers, products, orders, and refunds.", cache_hints=hints)
    reads = {"stats": 0}

    def unwrap(call):
        try:
            return call()
        except HTTPException as problem:  # ToolError keeps the message; any other exception reaches the client as "Error executing tool <name>".
            raise ToolError(problem.detail) from None

    @mcp.tool()
    def find_customers(query: str = "", country: str | None = None, limit: int = 20) -> list[Customer]:
        """Find customers whose name contains the query, optionally in one country."""
        found = [c for c in store.customers.values() if query.lower() in c.name.lower() and (country is None or c.country == country)]
        return found[:limit]

    @mcp.tool()
    def get_order(order_id: str) -> Order:
        """Get one order by ID, with its line items."""
        return unwrap(lambda: store.get_order(order_id))

    @mcp.tool()
    def create_order(customer_id: str, items: list[OrderItem], express: bool = False, tags: list[str] | None = None, note: str | None = None) -> Order:
        """Place an order. Fails when a product is out of stock."""
        request = OrderCreate(customer_id=customer_id, items=items, express=express, tags=tags or [], note=note)
        return unwrap(lambda: store.place(request))

    @mcp.tool()
    def refund_order(order_id: str, amount: Decimal, reason: RefundReason) -> Order:
        """Refund an order, fully or in part."""
        return unwrap(lambda: store.refund(order_id, RefundRequest(amount=amount, reason=reason)))

    @mcp.tool()
    async def slow_operation(seconds: float = 1.0) -> dict:
        """Wait, then record that the operation finished."""
        return await store.slow(seconds)

    @mcp.tool()
    def sales_report(rows: int = 100) -> str:
        """Daily sales rows as JSON lines. Use rows to control the size of the output."""
        return "\n".join(json.dumps(row) for row in store.report(rows)) + "\n"

    @mcp.tool()
    def get_stats() -> dict:
        """Finished slow operations, orders, and resource reads."""
        return {"slow_completed": store.slow_completed, "orders": len(store.orders), "stats_reads": reads["stats"]}

    @mcp.resource("orders://catalog/products", mime_type="application/json")
    def products() -> str:
        """Every product with its price and stock."""
        return json.dumps([p.model_dump(mode="json") for p in store.products.values()], indent=2) + "\n"

    @mcp.resource("orders://stats/live", mime_type="application/json")
    def live_stats() -> str:
        """Live counters. Every read returns a new number."""
        reads["stats"] += 1
        return json.dumps({"reads": reads["stats"], "orders": len(store.orders)}) + "\n"

    @mcp.resource("orders://customers/{customer_id}", mime_type="application/json")
    def customer(customer_id: str) -> str:
        """One customer, by ID."""
        if customer_id not in store.customers:
            raise ToolError(f"No customer has ID {customer_id}.")
        return store.customers[customer_id].model_dump_json() + "\n"

    @contextlib.asynccontextmanager
    async def lifespan(app):
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Orders SDK server", lifespan=lifespan)

    if token:
        @app.middleware("http")
        async def require_token(request, call_next):
            if request.url.path.startswith("/mcp") and request.headers.get("authorization") != f"Bearer {token}":
                return JSONResponse({"error": "missing or wrong bearer token"}, status_code=401)
            return await call_next(request)

    @app.get("/health")
    def health():
        return {"ok": True}

    app.mount("/mcp", mcp.streamable_http_app(streamable_http_path="/"))
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8802)
    parser.add_argument("--token")
    parser.add_argument("--resource-ttl-ms", type=int, help="How long clients may cache resource reads.")
    args = parser.parse_args()
    uvicorn.run(build(args.token, args.resource_ttl_ms), host="127.0.0.1", port=args.port, log_level="warning")
