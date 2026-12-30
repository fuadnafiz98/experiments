"""A FastAPI app with thousands of routes, exposed through fastapi-mcp."""

import asyncio
import json
import os
import subprocess
import tempfile
import time

import pytest
from conftest import HERE, MountFailed, mount, start_server
from mcp import Client


def tool_list_tokens(url: str) -> tuple[int, int]:
    """Tokens a gateway would send for these tools, as OpenAI-style function definitions."""
    async def listed():
        async with Client(url) as client:
            return (await client.list_tools()).tools
    tools = asyncio.run(listed())
    functions = [{"type": "function", "function": {"name": t.name, "description": t.description or "", "parameters": t.input_schema}} for t in tools]
    with tempfile.NamedTemporaryFile("w", suffix=".json") as handle:
        json.dump(functions, handle)
        handle.flush()
        tokens = subprocess.run(["node", HERE / "count_tokens.mjs", handle.name], capture_output=True, text=True, check=True, cwd=HERE)
    return len(tools), int(tokens.stdout)

SIZES = [0, 1_000, 3_000, 6_000]


@pytest.mark.parametrize("routes", SIZES)
def test_many_routes(routes, record, finding):
    started = time.monotonic()
    with start_server("fastapi-mcp", "--extra-routes", str(routes), timeout=600) as server:
        startup = time.monotonic() - started
        entry = {"server start seconds": round(startup, 1)}
        entry["tools listed"], entry["all-tools tokens"] = tool_list_tokens(server.url)
        try:
            with mount(server.url, timeout=300) as mounted:
                entry["mount seconds"] = round(mounted.seconds, 2)
                entry["tools"] = len(os.listdir(mounted.path / "tools"))
                begun = time.monotonic()
                hits = mounted.run("search", "--tools", "partition 123").stdout.split()
                entry["search seconds"] = round(time.monotonic() - begun, 3)
                begun = time.monotonic()
                result = mounted.json("tools/get_order", "--order_id", "ord_00001")
                entry["call seconds"] = round(time.monotonic() - begun, 3)
                assert result["id"] == "ord_00001"
                assert entry["tools"] == routes + 11
                assert bool(hits) == (routes > 123)
        except MountFailed as failed:
            entry["mount error"] = str(failed)[-200:]
            entry["mount seconds"] = round(failed.seconds, 2)
    record("scale", f"{routes} extra routes", entry)
    if "mount error" in entry:
        finding("scale", f"A fastapi-mcp app with {routes + 11} routes did not mount: {entry['mount error'][-120:]}")
