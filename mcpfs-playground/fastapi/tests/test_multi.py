"""fastapi-mcp, the MCP SDK server and a stdio catalog server in one mount."""

import os

from conftest import ROOT, MountFailed, mount


def test_one_mount_for_three_kinds_of_server(fapi_server, sdk_server, record, finding):
    arguments = (
        "--server", "rest", fapi_server.url,
        "--server", "orders", sdk_server.url,
        "--server", "payments", "stdio://", "--command", "python3", "-I", str(ROOT / "catalog" / "server.py"), "--service", "payments",
    )
    with mount(*arguments) as mounted:
        record("multi", "mount seconds", round(mounted.seconds, 3))
        tools = sorted(os.listdir(mounted.path / "tools"))
        record("multi", "merged tools", len(tools))
        assert {"orders", "payments", "rest", "search", "tools"} <= set(os.listdir(mounted.path))
        # Names both FastAPI servers share get a server prefix in the merged view.
        for shared in ("get_order", "create_order", "refund_order", "slow_operation", "sales_report", "get_stats"):
            assert f"rest:{shared}" in tools and f"orders:{shared}" in tools and shared not in tools
        assert "find_customers" in tools and "list_products" in tools
        assert {"rest:list_customers", "payments:list_customers"} <= set(tools)
        record("multi", "renamed in merged view", sorted(t for t in tools if ":" in t))
        rest = mounted.json("tools/rest:get_order", "--order_id", "ord_00001")
        sdk = mounted.json("orders/tools/get_order", "--order_id", "ord_00001")
        assert float(rest["total"]) == float(sdk["total"]) == 978.0
        assert "tools/rest:refund_order" in mounted.run("search", "--tools", "refund").stdout.split()
    finding("multi", "Servers written with different FastAPI tooling, plus stdio servers, share one mount. Tools that exist on more than one server become tools/<server>:<name> in the merged view, and search returns those merged paths. Every tool is also at <server>/tools/<name>, which does not change when another server is added, so scripts should use that path.")


def test_trailing_slash_redirect(sdk_server, record, finding):
    without_slash = sdk_server.url.rstrip("/")
    try:
        with mount(without_slash, timeout=30):
            followed = True
    except MountFailed as failed:
        followed = False
        record("multi", "mount without trailing slash", str(failed)[-200:])
    record("multi", "redirect followed", followed)
    if not followed:
        finding("multi", "app.mount('/mcp', ...) in FastAPI answers /mcp with a 307 redirect to /mcp/. mcpfs does not follow redirects, so the server URL must end with the slash.")


def test_one_server_failing_stops_the_whole_mount(fapi_server, record, finding):
    try:
        with mount("--server", "rest", fapi_server.url, "--server", "missing", "http://127.0.0.1:9/mcp", timeout=30):
            mounted = True
    except MountFailed as failed:
        mounted = False
        record("multi", "mount with an unreachable server", str(failed)[-200:])
    record("multi", "mounts when one server is down", mounted)
    if not mounted:
        finding("multi", "If any server in a named mount cannot be reached, the whole mount fails. One unavailable FastAPI service takes away every other tool until it is removed from the command.")
