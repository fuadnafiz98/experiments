"""Bearer tokens for a protected FastAPI MCP endpoint."""

import os

import pytest
from conftest import MountFailed, mount, start_server

TOKEN = "deep-dive-test-token"


@pytest.fixture(scope="module")
def protected():
    with start_server("sdk", token=TOKEN) as server:
        yield server


def env_without_token():
    return {k: v for k, v in os.environ.items() if k != "MCPFS_BEARER_TOKEN"}


def test_no_token_fails_to_mount(protected, record, monkeypatch):
    monkeypatch.delenv("MCPFS_BEARER_TOKEN", raising=False)
    with pytest.raises(MountFailed) as failed:
        with mount(protected.url, timeout=30):
            pass
    record("auth", "no token error", str(failed.value)[:300])
    record("auth", "no token seconds", round(failed.value.seconds, 2))


def test_wrong_token_fails_to_mount(protected, record):
    with pytest.raises(MountFailed) as failed:
        with mount(protected.url, env={"MCPFS_BEARER_TOKEN": "wrong"}, timeout=30):
            pass
    record("auth", "wrong token error", str(failed.value)[:300])


def test_single_server_form_reads_mcpfs_bearer_token(protected):
    with mount(protected.url, env={"MCPFS_BEARER_TOKEN": TOKEN}) as mounted:
        assert mounted.json("tools/get_order", "--order_id", "ord_00001")["id"] == "ord_00001"


def test_named_form_reads_a_variable_per_server(protected, sdk_server, finding):
    arguments = ("--server", "secure", protected.url, "--bearer-token-env", "ORDERS_TOKEN", "--server", "open", sdk_server.url)
    with mount(*arguments, env={"ORDERS_TOKEN": TOKEN}) as mounted:
        assert mounted.json("secure/tools/get_order", "--order_id", "ord_00001")["id"] == "ord_00001"
        assert mounted.json("open/tools/get_order", "--order_id", "ord_00001")["id"] == "ord_00001"
    finding("auth", "Each named server can read its bearer token from its own environment variable (--bearer-token-env), and the token never appears in the mounted files. A token is read once at mount time; mcpfs has no interactive OAuth or token refresh, so a rotated or expired token needs a remount.")


def test_token_is_not_visible_in_the_mount(protected):
    with mount(protected.url, env={"MCPFS_BEARER_TOKEN": TOKEN}) as mounted:
        for path in mounted.path.rglob("*"):
            if path.is_file():
                assert TOKEN not in path.read_text(errors="ignore")
            for name in os.listxattr(path):
                assert TOKEN.encode() not in os.getxattr(path, name)
