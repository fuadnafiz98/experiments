"""Large responses and arguments."""

import json

from conftest import mount


def rows_for(megabytes, sample):
    return int(megabytes * 1024 * 1024 / sample)


def test_large_responses(fapi, sdk, record, finding):
    sample = len(json.dumps({"day": 1000, "orders": 5, "revenue": 1234.5, "region": "apac"})) + 12  # indentation in fastapi-mcp output
    for name, mounted in (("fastapi-mcp", fapi), ("sdk", sdk)):
        for rows in (10_000, 60_000, 200_000):
            result = mounted.run("tools/sales_report", "--rows", str(rows), timeout=60)
            record("limits", f"{name} {rows} rows", {"exit": result.returncode, "bytes": len(result.stdout), "message": result.stdout[:160] if result.returncode else ""})
    finding("limits", "A tool response is limited to 16 MiB. Below that, the whole response is printed and can be piped to jq, head or grep, so only the part the agent needs enters its context.")


def test_pipe_trims_what_reaches_the_agent(sdk, record):
    import subprocess
    full = sdk.run("tools/sales_report", "--rows", "50000").stdout
    script = f"{sdk.path}/tools/sales_report --rows 50000 | jq -r '.structuredContent.result? // .content[0].text' 2>/dev/null | grep -c apac || {sdk.path}/tools/sales_report --rows 50000 | grep -o apac | wc -l"
    trimmed = subprocess.run(["bash", "-c", script], capture_output=True, text=True).stdout.strip()
    record("limits", "sales_report 50000 rows bytes", len(full))
    record("limits", "after filtering bytes", len(trimmed))
    assert len(trimmed) < 20 < len(full)


def first_failure(run, sizes):
    outcome = {}
    for megabytes in sizes:
        result = run("x" * int(megabytes * 1024 * 1024))
        message = (result.stdout + result.stderr).strip()
        outcome[megabytes] = "ok" if result.returncode == 0 else message.split("error: ")[-1].split("\n")[0][:120]
    return outcome


def test_large_arguments(fapi, sdk, record, finding):
    sizes = (1, 3, 4, 5, 7, 9)
    rest = first_failure(lambda text: fapi.run("tools/echo", stdin=json.dumps({"text": text, "code": "1", "count": 1, "ratio": 1, "flag": True}), timeout=60), sizes)
    tool = first_failure(lambda text: sdk.run("tools/create_order", stdin=json.dumps({"customer_id": "cus_00044", "items": [{"sku": "SKU-0001", "qty": 1}], "note": text}), timeout=60), sizes)
    record("limits", "fastapi-mcp argument sizes (MiB)", rest)
    record("limits", "sdk argument sizes (MiB)", tool)
    assert "8 MiB" in rest[9] and "8 MiB" in tool[9]
    largest = {name: max([size for size, status in outcome.items() if status == "ok"], default=0) for name, outcome in (("fastapi-mcp", rest), ("sdk", tool))}
    finding("limits", f"mcpfs refuses tool arguments over 8 MiB before sending them. The servers' own limits are lower: the largest argument accepted was {largest['fastapi-mcp']} MiB through fastapi-mcp (MCP SDK 1.x) and {largest['sdk']} MiB through MCP SDK 2.x; larger ones came back as HTTP 413. Both MCP SDK versions cap request bodies at 4 MiB (DEFAULT_MAX_REQUEST_BODY_SIZE), so large inputs should go to a FastAPI upload endpoint and be passed to tools by reference.")


def test_response_limit_counts_the_encoded_message(sdk, record, finding):
    rows = 200_000
    result = sdk.run("tools/sales_report", "--rows", str(rows), timeout=60)
    import orders
    raw = sum(len(json.dumps(row)) + 1 for row in orders.Store().report(rows))
    record("limits", "200000-row report", {"raw MiB": round(raw / 1048576, 1), "exit": result.returncode})
    assert result.returncode != 0 and "exceeds 16777216 bytes" in result.stdout
    finding("limits", f"The 16 MiB response limit applies to the whole HTTP body. A {raw / 1048576:.1f} MiB text result failed, because a tool result carries its text twice (content and structuredContent) and JSON escapes every quote.")
