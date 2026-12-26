"""Resources from the MCP SDK server: reads, caching, templates."""

import json
import os
import time

import pytest
from conftest import mount, start_server


def read(path):
    return json.loads(path.read_text())


def test_listed_resource_is_a_json_file(sdk):
    products = read(sdk.path / "resources/orders/catalog/products")
    assert [p["sku"] for p in products] == ["SKU-0001", "SKU-0002", "SKU-0003"]
    assert os.getxattr(sdk.path / "resources/orders/catalog/products", "user.mcp.mime_type") == b"application/json"


def test_sdk_default_turns_off_caching(sdk, record, finding):
    live = sdk.path / "resources/orders/stats/live"
    counts = [read(live)["reads"] for _ in range(10)]
    record("resources", "server reads for 10 file reads, default server", len(set(counts)))
    assert len(set(counts)) == 10
    finding("resources", "MCP SDK 2.x sends ttlMs 0 with every resource read unless the server sets a cache hint, and mcpfs honours it: every file read goes to the FastAPI app. Pass cache_hints={'resources/read': CacheHint(ttl_ms=...)} to MCPServer to let mcpfs cache.")


@pytest.fixture(scope="module")
def cached():
    with start_server("sdk", "--resource-ttl-ms", "60000") as server, mount(server.url) as mounted:
        yield mounted


def test_cache_hint_is_honoured_until_a_tool_call(cached, record, finding):
    live = cached.path / "resources/orders/stats/live"
    counts = [read(live)["reads"] for _ in range(20)]
    record("resources", "server reads for 20 file reads, 60 s cache hint", len(set(counts)))
    assert len(set(counts)) == 1
    cached.json("tools/get_stats")
    assert read(live)["reads"] > counts[0]
    finding("resources", "With a cache hint, repeated reads come from the mount until any tool call on that server clears its cache. mcpfs caps the hint at 30 seconds.")


def test_cache_hint_is_capped_at_thirty_seconds(cached, record):
    live = cached.path / "resources/orders/stats/live"
    first = read(live)["reads"]
    time.sleep(31)
    fresh = read(live)["reads"] > first
    record("resources", "fresh read after 31 seconds with a 60 s hint", fresh)
    assert fresh


def test_resources_see_changes_made_by_tools(sdk):
    before = {p["sku"]: p["stock"] for p in read(sdk.path / "resources/orders/catalog/products")}
    sdk.json("tools/create_order", "--customer_id", "cus_00044", "--items", '[{"sku":"SKU-0001","qty":3}]')
    after = {p["sku"]: p["stock"] for p in read(sdk.path / "resources/orders/catalog/products")}
    assert after["SKU-0001"] == before["SKU-0001"] - 3


def test_template_resource_needs_a_concrete_uri(sdk_server, record):
    with mount(sdk_server.url, "--resource", "orders://customers/cus_00042") as mounted:
        files = sorted(str(p.relative_to(mounted.path / "resources")) for p in (mounted.path / "resources").rglob("*") if p.is_file())
        record("resources", "files with --resource", files)
        assert "orders/customers/cus_00042" in files
        assert read(mounted.path / "resources/orders/customers/cus_00042")["id"] == "cus_00042"
