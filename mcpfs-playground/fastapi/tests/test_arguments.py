"""How command-line options become JSON for FastAPI and Pydantic."""

import json

ECHO = {"text": "hello", "code": "007", "count": 7, "ratio": 0.5, "flag": True, "tags": ["a", "b"], "meta": {"k": [1, 2]}}


def body(result):
    return json.loads(result.stdout)


def test_named_options_keep_types(fapi):
    result = fapi.run("tools/echo", "--text", "hello", "--code", "007", "--count", "7", "--ratio", "0.5", "--flag", "true",
                      "--tags", '["a","b"]', "--meta", '{"k":[1,2]}')
    assert result.returncode == 0, result.stdout
    assert body(result) == ECHO


def test_json_argument_and_stdin_match_named_options(fapi):
    assert body(fapi.run("tools/echo", json.dumps(ECHO))) == ECHO
    assert body(fapi.run("tools/echo", stdin=json.dumps(ECHO))) == ECHO


def test_values_that_look_like_options(fapi):
    result = fapi.run("tools/echo", "--text=--literal", "--code", "-1", "--count", "-3", "--ratio", "1e3", "--flag", "false")
    assert body(result) | {} == {"text": "--literal", "code": "-1", "count": -3, "ratio": 1000.0, "flag": False, "tags": [], "meta": {}}


def test_unicode_and_newlines_survive(fapi, sdk):
    text = "naïve café ✓\nsecond line"
    assert body(fapi.run("tools/echo", "--text", text, "--code", "1", "--count", "1", "--ratio", "1", "--flag", "true"))["text"] == text
    order = sdk.json("tools/create_order", "--customer_id", "cus_00044", "--items", '[{"sku":"SKU-0001","qty":1}]', "--note", text)
    assert order["note"] == text


def test_nested_bodies_on_both_servers(fapi, sdk):
    items = '[{"sku":"SKU-0001","qty":2}]'
    rest = body(fapi.run("tools/create_order", "--customer_id", "cus_00045", "--items", items, "--express", "true", "--tags", '["gift"]'))
    sdk_order = sdk.json("tools/create_order", "--customer_id", "cus_00045", "--items", items, "--express", "true", "--tags", '["gift"]')
    for order in (rest, sdk_order):
        assert order["customer_id"] == "cus_00045" and order["express"] is True and order["tags"] == ["gift"]
        assert float(order["total"]) == 79.8


def test_query_array_parameter(fapi):
    tagged = body(fapi.run("tools/create_order", "--customer_id", "cus_00043", "--items", '[{"sku":"SKU-0001","qty":1}]', "--tags", '["vip","q4"]'))
    found = body(fapi.run("tools/list_orders", "--tag", '["vip","q4"]'))
    assert tagged["id"] in [order["id"] for order in found]


def test_wrong_types_fail_before_or_at_the_server(fapi, sdk, finding, record):
    cases = {
        "fastapi-mcp count=abc": fapi.run("tools/echo", "--text", "x", "--code", "1", "--count", "abc", "--ratio", "1", "--flag", "true"),
        "fastapi-mcp missing required": fapi.run("tools/get_order"),
        "sdk qty=0": sdk.run("tools/create_order", "--customer_id", "cus_00042", "--items", '[{"sku":"SKU-0001","qty":0}]'),
        "sdk unknown enum": sdk.run("tools/refund_order", "--order_id", "ord_00001", "--amount", "1", "--reason", "bored"),
    }
    for name, result in cases.items():
        assert result.returncode != 0, f"{name}: {result.stdout}"
        record("arguments", f"{name} exit", result.returncode)
    finding("arguments", "Invalid input exits nonzero in every case tried: a non-numeric integer, a missing required field, a Pydantic range violation, and an unknown enum value.")


def test_misspelled_optional_option_is_ignored(fapi, sdk, record, finding):
    items = '[{"sku":"SKU-0001","qty":1}]'
    rest = body(fapi.run("tools/create_order", "--customer_id", "cus_00043", "--items", items, "--expres", "true"))
    tool = sdk.json("tools/create_order", "--customer_id", "cus_00043", "--items", items, "--expres", "true")
    record("arguments", "--expres true gives express", {"fastapi-mcp": rest["express"], "sdk": tool["express"]})
    assert rest["express"] is False and tool["express"] is False
    missing = sdk.run("tools/get_order", "--order-id", "ord_00001")
    assert missing.returncode != 0 and "order-id" in missing.stdout
    finding("arguments", "mcpfs passes unknown options to the server unchanged, and both FastAPI integrations ignore unexpected keys. A misspelled optional option such as --expres true is dropped without an error, and the order is created without express shipping. A misspelled required option does fail, because the required field is missing.")
