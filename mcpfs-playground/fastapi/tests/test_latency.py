"""How much time mcpfs adds to a FastAPI call."""

import asyncio
import statistics
import time

import httpx
from conftest import percentile
from mcp import Client

RUNS = 100


def summary(samples):
    milliseconds = [s * 1000 for s in samples]
    return {"p50 ms": round(percentile(milliseconds, 0.5), 2), "p95 ms": round(percentile(milliseconds, 0.95), 2), "mean ms": round(statistics.mean(milliseconds), 2)}


def timed(call, runs=RUNS):
    call()
    samples = []
    for _ in range(runs):
        started = time.perf_counter()
        call()
        samples.append(time.perf_counter() - started)
    return samples


def test_latency(fapi_server, sdk_server, fapi, sdk, record, finding):
    with httpx.Client(base_url=fapi_server.base) as client:
        rest = timed(lambda: client.get("/orders/ord_00001").raise_for_status())

    async def sdk_calls():
        async with Client(sdk_server.url) as client:
            await client.call_tool("get_order", {"order_id": "ord_00001"})
            samples = []
            for _ in range(RUNS):
                started = time.perf_counter()
                await client.call_tool("get_order", {"order_id": "ord_00001"})
                samples.append(time.perf_counter() - started)
            return samples

    async def fresh_session():
        async with Client(sdk_server.url) as client:
            await client.call_tool("get_order", {"order_id": "ord_00001"})

    results = {
        "REST over HTTP": summary(rest),
        "MCP SDK client, open session": summary(asyncio.run(sdk_calls())),
        "MCP SDK client, new session per call": summary(timed(lambda: asyncio.run(fresh_session()), runs=30)),
        "mcpfs script, fastapi-mcp": summary(timed(lambda: fapi.json("tools/get_order", "--order_id", "ord_00001"))),
        "mcpfs script, sdk server": summary(timed(lambda: sdk.json("tools/get_order", "--order_id", "ord_00001"))),
        "mcpfs --help, no server call": summary(timed(lambda: fapi.run("tools/get_order", "--help"))),
    }
    for name, values in results.items():
        record("latency", name, values)
    added = results["mcpfs script, sdk server"]["p50 ms"] - results["MCP SDK client, open session"]["p50 ms"]
    record("latency", "mcpfs added p50 ms", round(added, 2))
    finding("latency", f"A tool call through an mcpfs script took {results['mcpfs script, sdk server']['p50 ms']} ms at the median, against {results['MCP SDK client, open session']['p50 ms']} ms from an MCP client that keeps its session open. Most of the difference is starting the script; compared with a model turn it is small.")
