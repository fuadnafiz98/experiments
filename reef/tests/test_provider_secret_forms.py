"""Further forms in which a provider's text can repeat a credential."""

from base64 import b64encode
from html import escape
from urllib.parse import quote

import pytest

from reef import provider

TOKEN = "tok/en<Ab12&"
PATH_KEY = "k3yInThePath0123456"
USER_KEY = "user-is/the-key"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("REEF_EMBED_TOKEN", TOKEN)
    address = f"https://{quote(USER_KEY, safe='')}@models.example/deployments/{PATH_KEY}/embeddings"
    monkeypatch.setenv("REEF_EMBED_URL", address)
    monkeypatch.delenv("REEF_MODEL_PROXY", raising=False)
    return provider.Client("EMBED", "embedding")


@pytest.mark.parametrize(
    "secret",
    [
        quote(TOKEN, safe="").lower().replace("ab12", "Ab12"),
        quote(quote(TOKEN, safe=""), safe=""),
        escape(TOKEN),
        *(b64encode(form.encode()).decode() for form in (TOKEN, f"{TOKEN}:", f":{TOKEN}")),
        b64encode(TOKEN.encode() + b":").decode().rstrip("="),
        *(PATH_KEY, USER_KEY, quote(USER_KEY, safe="")),
    ],
)
def test_configured_secrets_are_hidden_in_further_forms(client, secret):
    message = client._shown(f"no access with <{secret}> today")
    assert message in ("no access with <[token]> today", "no access with <[secret]> today")


@pytest.mark.parametrize("kept", range(4, len(TOKEN)))
def test_a_secret_cut_at_the_end_of_the_text_is_hidden(client, kept):
    assert client._shown(f"refused: {TOKEN[:kept]}") == "refused: [secret]"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('{"access_token": "abc", "n": 1}', '{"access_token": "[secret]", "n": 1}'),
        ('{"client_secret": "a b, c"}', '{"client_secret": "[secret]"}'),
        ('{\\"password\\": \\"a b\\", \\"n\\": 1}', '{\\"password\\": \\"[secret]\\", \\"n\\": 1}'),
        ('{"token": "abc"}', '{"token": "[secret]"}'),
        ("&quot;password&quot;:&quot;abc&quot;", "&quot;password&quot;:&quot;[secret]&quot;"),
        ("Set-Cookie: sid=abc; Path=/", "Set-Cookie: [secret]"),
        ("key sk-proj-abcdefghij0123456789 is revoked", "key [secret] is revoked"),
        ("jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.c2ln expired", "jwt [secret] expired"),
    ],
)
def test_secrets_nobody_configured_are_hidden(client, text, expected):
    assert client._shown(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        '{"error": {"message": "max tokens: 512, got 700", "type": "invalid_request_error"}}',
        "POST /deployments/text-embedding/embeddings failed for risk-assessment-of-large-models",
        "the password is wrong and the cookie has expired",
    ],
)
def test_other_text_is_unchanged(client, text):
    assert client._shown(text) == text


def test_a_long_hostile_text_is_scrubbed_quickly(client):
    for unit in (
        '"token":"',
        "password=",
        'secret="a',
        "\\",
        "&quot;",
        "cookie",
        "eyJaaaaaaaaaa.",
        "sk-",
    ):
        client._shown((unit * 4096)[: provider.MAX_ERROR_BYTES])
