"""Serve the Orders API with fastapi-mcp, which turns each route into an MCP tool.

Run with the .venv-fastapi-mcp environment (fastapi-mcp 0.4 needs the MCP SDK 1.x):
    .venv-fastapi-mcp/bin/python serve_fastapi_mcp.py --port 8801 [--extra-routes 2000]

The MCP endpoint is http://127.0.0.1:PORT/mcp and the REST API stays at its usual paths.
"""

from __future__ import annotations

import argparse

import httpx
import uvicorn
from fastapi_mcp import FastApiMCP

from orders import Store, create_app


def build(extra_routes: int = 0):
    store = Store()
    app = create_app(store, extra_routes=extra_routes)
    # fastapi-mcp calls the app in-process; its default 10-second timeout would hide mcpfs's own 5-second limit.
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://orders", timeout=60)
    FastApiMCP(app, name="orders-fastapi-mcp", http_client=client, describe_full_response_schema=False).mount_http(mount_path="/mcp")
    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8801)
    parser.add_argument("--extra-routes", type=int, default=0)
    args = parser.parse_args()
    uvicorn.run(build(args.extra_routes), host="127.0.0.1", port=args.port, log_level="warning")
