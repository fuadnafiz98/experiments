"""The length of the text sent to an embedding model; see https://turbopuffer.com/docs/embedding."""

import json

import pytest

from reef import models


@pytest.fixture
def sent(monkeypatch):
    """Register models at a stand-in provider and return the list of texts it receives."""
    registered = {name: {} for name in models.HOSTED_DIMS}
    registered["own"] = {"default_dims": 2}
    registered["small"] = {"default_dims": 2, "max_input_bytes": 8}
    registered["prompted"] = registered["small"] | {"document_template": {"prefix": "d: "}}
    monkeypatch.setenv("REEF_EMBED_URL", "http://127.0.0.1:1/v1/embeddings")
    monkeypatch.setenv("REEF_EMBED_MODELS", json.dumps(registered))
    monkeypatch.setenv("REEF_EMBED_CACHE_BYTES", "0")
    texts = []

    def answer(task, data):
        texts.extend(data["input"])
        vector = [1.0] * data["dimensions"]
        return {"data": [{"index": i, "embedding": vector} for i, _ in enumerate(data["input"])]}

    monkeypatch.setattr(models, "_post", answer)
    return texts


def embed(text, model):
    models.embed([text], model, models.model_dims(model), {}, dtype="f16", document=True)


@pytest.mark.parametrize(
    ("model", "tokens"),
    [
        ("google/text-embedding-005", 2_048),
        ("openai/text-embedding-3-small", 8_191),
        ("baai/bge-m3", 8_192),
        ("voyage/voyage-4", 32_000),
        ("qwen/qwen3-embedding-8b", 32_768),
        ("cohere/embed-v4.0", 128_000),
        ("own", 32_768),
    ],
)
def test_a_long_text_is_cut_at_the_context_length_of_its_model(sent, model, tokens):
    """Check the cut at four bytes to a token, the rule of thumb of the page."""
    fitting = "wave" * tokens
    embed(fitting, model)
    embed(fitting + "tail", model)
    assert [len(text) for text in sent] == [4 * tokens] * 2
    assert sent == [fitting] * 2


def test_every_documented_model_has_a_context_length():
    assert models.CONTEXT_TOKENS.keys() == models.HOSTED_DIMS.keys()


@pytest.mark.parametrize("letter", ["a", "\u00e9", "\u6d77", "\U0001f42c"])
@pytest.mark.parametrize("shift", range(4))
def test_no_character_is_split(sent, letter, shift):
    text = "x" * shift + letter * 9
    embed(text, "small")
    (cut,) = sent
    assert text.startswith(cut) and "\ufffd" not in cut
    assert 8 - len(letter.encode()) < len(cut.encode()) <= 8


def test_the_prompt_prefix_counts_towards_the_limit(sent):
    embed("coral reef", "prompted")
    assert sent == ["d: coral"]
