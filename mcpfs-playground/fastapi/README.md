# FastAPI deep dive

Pytest checks that mount real FastAPI apps with mcpfs over HTTP and record how they behave. Results are in [REPORT.md](REPORT.md).

## The servers

Both serve the same order store from `orders.py`: customers, products with stock, orders, refunds, a sales report of any size, a slow endpoint, and an echo endpoint for argument tests.

| Server | Built with | MCP URL |
| --- | --- | --- |
| `serve_fastapi_mcp.py` | fastapi-mcp 0.4.0, which turns every route into a tool. It needs MCP SDK 1.x, so it has its own environment | `/mcp` |
| `serve_sdk.py` | MCP Python SDK 2.x `MCPServer` with typed tools, resources and a resource template, mounted in FastAPI | `/mcp/` |

`serve_fastapi_mcp.py --extra-routes N` adds N more routes for scale tests. `serve_sdk.py --token T` requires a bearer token, and `--resource-ttl-ms` sets the cache hint sent with resource reads.

## Run

You need Linux with FUSE 3, [uv](https://docs.astral.sh/uv/) and Node. Build mcpfs first with `../scripts/setup.sh`.

```sh
./setup.sh
.venv/bin/python -m pytest tests -v
.venv/bin/python report.py
```

The tests take about two minutes; most of it is the timeout and cache-expiry checks. Each run writes `results/deep-dive.json`, and `report.py` turns it into `REPORT.md`.

To explore by hand:

```sh
.venv/bin/python serve_sdk.py --port 8802 &
mkdir -p /tmp/orders && ../mcpfs/target/release/mcpfs-fusefs mount http://127.0.0.1:8802/mcp/ /tmp/orders &
/tmp/orders/tools/get_order --order_id ord_00001
cat /tmp/orders/resources/orders/catalog/products
```

## Tests

| File | What it checks |
| --- | --- |
| `test_discovery.py` | Tools and resources each server exposes, `--help` text, input schemas, search |
| `test_arguments.py` | Option types, JSON and stdin input, nested bodies, list query parameters, invalid and misspelled options |
| `test_errors.py` | 404, 409 and validation errors, exit codes, and how SDK 2.x reports exceptions |
| `test_resources.py` | Resource files, cache hints, cache clearing after tool calls, template resources |
| `test_timeouts.py` | The 5-second call limit, what happens to the handler, parallel calls |
| `test_auth.py` | Missing, wrong, shared and per-server bearer tokens |
| `test_limits.py` | Large responses and arguments, filtering output before it reaches the agent |
| `test_multi.py` | fastapi-mcp, SDK and stdio servers in one mount, name collisions, redirects, an unreachable server |
| `test_scale.py` | 11 to 6,011 routes: tokens an all-tools gateway would send, mount time, search and call time |
| `test_latency.py` | One call through REST, an MCP client, and an mcpfs script |
