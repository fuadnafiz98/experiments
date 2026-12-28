"""What a provider sends back never shows a configured secret, in the log or to a client."""

import logging
from base64 import b64encode
from urllib.parse import quote

import pytest

from reef import provider

TOKEN = 'tok/en+1"é'
KEY = "url-key/2=="
USER, PASSWORD = "operator", "pass word/3"


@pytest.fixture
def client(monkeypatch):
    user = f"{USER}:{quote(PASSWORD, safe='')}"
    monkeypatch.setenv("REEF_EMBED_TOKEN", TOKEN)
    monkeypatch.setenv(
        "REEF_EMBED_URL", f"https://{user}@models.example/v1/embed?key={quote(KEY, safe='')}&v=1"
    )
    monkeypatch.setenv("REEF_MODEL_PROXY", "http://proxy-user:proxy-secret@proxy.example:3128")
    monkeypatch.setenv("REEF_MODEL_ERROR_DETAIL", "1")
    return provider.Client("EMBED", "embedding")


def shown(client, caplog, text):
    """Return the refusal's text for the client; the log line must have the same."""
    with caplog.at_level(logging.WARNING, "reef.provider"):
        error = client._refusal(401, None, text.encode())
    message = str(error).partition("answered 401: ")[2]
    assert caplog.messages[-1].endswith(message)
    return message


@pytest.mark.parametrize(
    "secret",
    [
        *(TOKEN, quote(TOKEN), quote(TOKEN, safe=""), 'tok/en+1\\"\\u00e9', 'tok\\/en+1\\"é'),
        *(KEY, quote(KEY, safe=""), PASSWORD, quote(PASSWORD, safe=""), "pass+word%2F3"),
        *("proxy-secret", b64encode(b"proxy-user:proxy-secret").decode()),
        b64encode(f"{USER}:{PASSWORD}".encode()).decode(),
    ],
)
def test_configured_secrets_are_hidden_in_every_form(client, caplog, secret):
    message = shown(client, caplog, f"no access with <{secret}> today")
    assert message in ("no access with <[token]> today", "no access with <[secret]> today")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Authorization: Bearer abc.def", "Authorization: Bearer [secret]"),
        ('{"authorization": "Basic dXNlcg=="}', '{"authorization": "Basic [secret]"}'),
        ('{\\"Authorization\\": \\"Bearer abc\\"}', '{\\"Authorization\\": \\"Bearer [secret]\\"}'),
        ("Proxy-Authorization: abc", "Proxy-Authorization: [secret]"),
        ("x-api-key: abc, x-request-id: 7", "x-api-key: [secret], x-request-id: 7"),
        ("got bearer sk-12345678", "got bearer [secret]"),
        ("POST https://me:pw@host/v1 failed", "POST https://[secret]@host/v1 failed"),
        ("POST https:\\/\\/me:pw@host\\/v1", "POST https:\\/\\/[secret]@host\\/v1"),
        ("POST /v1?key=abc&sig=d%20e failed", "POST /v1?key=[secret]&sig=[secret] failed"),
    ],
)
def test_secrets_are_hidden_by_their_place(client, caplog, text, expected):
    assert shown(client, caplog, text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "model m1 has 1 of 5 inputs, mail help@example.com or see https://example.com/docs?",
        "bearer authentication is required; the token is missing",
        "what? a=b & c=d",
    ],
)
def test_other_text_is_unchanged(client, caplog, text):
    assert shown(client, caplog, text) == text


def test_an_address_that_cannot_be_requested_is_logged_without_its_key(client, monkeypatch, caplog):
    monkeypatch.setenv("REEF_EMBED_TOKEN", "t")
    monkeypatch.setenv("REEF_EMBED_URL", "http://127.0.0.1:9/v1 x?key=url-secret")
    monkeypatch.delenv("REEF_MODEL_PROXY")
    monkeypatch.setenv("REEF_MODEL_RETRIES", "0")
    with caplog.at_level(logging.WARNING, "reef.provider"), pytest.raises(provider.ModelUnavailable):
        client.post({})
    assert "InvalidURL" in caplog.text and "url-secret" not in caplog.text


def test_a_long_hostile_text_is_scrubbed_quickly(client):
    for unit in ("x-", "a.", "?a=", "authorization ", "bearer ", "a://"):
        client._shown((unit * 4096)[: provider.MAX_ERROR_BYTES])
