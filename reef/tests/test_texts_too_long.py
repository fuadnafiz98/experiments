"""Texts of more tokens than a model reads are cut, not refused; other texts are left as they are."""

import json

import pytest

from compatibility import model_endpoint
from reef import models, provider

CONTEXT = 100
CROWDED = {"error": {"code": 500, "message": "Context size has been exceeded.", "type": "server_error"}}


def llama(count, context):
    message = f"request ({count} tokens) exceeds the available context size ({context} tokens)"
    return 400, {"error": {"code": 400, "message": message, "type": "exceed_context_size_error"}}


def vllm(count, context):
    message = (
        f"You passed {count} input tokens and requested 0 output tokens. However, the model's context "
        f"length is only {context} tokens, resulting in a maximum input length of {context} tokens."
    )
    return 400, {"error": {"message": message}}


def text_embeddings_inference(count, context):
    message = f"Input validation error: `inputs` must have less than {context} tokens. Given: {count}"
    return 413, {"error": message, "error_type": "Validation"}


def ollama(count, context):
    return 500, {"error": "the input length exceeds the context length"}


def voyage(count, context):
    message = (
        "The example at index 0 in your batch has too many tokens and does not fit into the model's "
        f"context window of {context} tokens."
    )
    return 400, {"detail": message}


def without_text(count, context):
    return 413, {}


REFUSALS = [
    model_endpoint.too_long,
    llama,
    vllm,
    text_embeddings_inference,
    ollama,
    voyage,
    without_text,
]


@pytest.fixture
def received(monkeypatch):
    """Serve the models `m`, `prompted` and `r`, which read CONTEXT tokens; the requests they get."""
    shape = {"default_dims": 4}
    entries = {"m": shape, "prompted": shape | {"document_template": {"prefix": "about : "}}}
    monkeypatch.setenv("REEF_EMBED_MODELS", json.dumps(entries))
    monkeypatch.setenv("REEF_RERANK_MODEL", "r")
    monkeypatch.setattr(provider, "FIRST_PAUSE", 0.01)
    monkeypatch.setattr(models, "MEMORY", provider.VectorMemory())
    with model_endpoint.running(context=CONTEXT) as (address, requests):
        monkeypatch.setenv("REEF_EMBED_URL", address)
        monkeypatch.setenv("REEF_RERANK_URL", address)
        yield requests


def kept(*texts, model="m"):
    """How many characters of each text the vectors stand for, and how many bytes."""
    return [tuple(v[:2]) for v in models.embed(list(texts), model, 4, {}, document=True)]


def whole(text):
    return len(text), len(text.encode())


@pytest.mark.parametrize("refusal", REFUSALS)
def test_only_the_texts_that_are_too_long_are_cut(received, monkeypatch, refusal):
    monkeypatch.setattr(model_endpoint, "too_long", refusal)
    short = [f"whale number {i}" for i in range(20)]
    fitting = "7" * CONTEXT
    texts = [*short[:9], "1" * 1000, fitting, "whale " * 5000, *short[9:]]
    found = kept(*texts)
    for text, size in zip(texts, found, strict=True):
        if model_endpoint.tokens(text) <= CONTEXT:
            assert size == whole(text)
    assert CONTEXT // 2 < found[9][0] <= CONTEXT
    assert CONTEXT // 4 * len("whale ") < found[11][0] <= CONTEXT * len("whale ")
    assert len(received) < 40


def test_the_cut_does_not_depend_on_the_other_texts(received, monkeypatch):
    long = "whale 12345 " * 300
    (alone,) = kept(long)
    for others in (["a"], ["9" * 700, "b"], [f"{i} " * 200 for i in range(7)]):
        monkeypatch.setattr(models, "MEMORY", provider.VectorMemory())
        assert kept(*others, long)[-1] == alone
    received.clear()
    assert kept(long) == [alone] and received == []


def test_no_character_is_split_and_the_prompt_stays(received):
    ((characters, size),) = kept("。" * 900, model="prompted")
    prompt = "about : "
    assert size - len(prompt) == 3 * (characters - len(prompt)) > 0
    assert all(sent["input"][0].startswith(prompt + "。") for sent in received)


@pytest.mark.parametrize(
    "message",
    [
        "batch size 64 > maximum allowed batch size 32",
        "Unsupported parameter: max_tokens; use max_completion_tokens instead",
        "dimensions must not exceed 1024",
        "Unknown model m",
    ],
)
def test_a_refusal_for_another_reason_is_not_answered_with_shorter_texts(received, monkeypatch, message):
    monkeypatch.setattr(model_endpoint, "too_long", lambda *_: (400, {"error": message}))
    with pytest.raises(provider.ModelUnavailable, match="answered 400"):
        kept("1" * 1000, "short")
    assert len(received) == 1


def test_a_server_without_room_gets_fewer_texts_at_once_and_none_is_cut(received, monkeypatch):
    monkeypatch.setattr(model_endpoint, "too_long", lambda *_: (500, CROWDED))
    monkeypatch.setattr(
        model_endpoint, "longest", lambda sent: sum(map(model_endpoint.tokens, sent["input"]))
    )
    texts = [digit * 60 for digit in "1234"]
    assert kept(*texts) == [(60, 60)] * 4
    received.clear()
    with pytest.raises(provider.ModelUnavailable, match="answered 500"):
        kept("5" * 101)
    assert [len(sent["input"][0]) for sent in received] == [101] * 3


def test_a_model_that_refuses_every_length_ends_the_request(received, monkeypatch):
    monkeypatch.setattr(model_endpoint, "longest", lambda sent: CONTEXT + 1)
    monkeypatch.setattr(model_endpoint, "too_long", ollama)
    with pytest.raises(provider.ModelUnavailable):
        kept("1" * 100_000)
    assert len(received) == models.MAX_CUTS + 1
    received.clear()
    with pytest.raises(provider.ModelUnavailable):
        models._scores("r", "whale", ["1" * 100_000])
    assert len(received) <= 2 * models.MAX_CUTS


@pytest.mark.parametrize("refusal", REFUSALS)
def test_long_passages_are_ranked(received, monkeypatch, refusal):
    monkeypatch.setattr(model_endpoint, "too_long", refusal)
    passages = ["blue " + "1" * (CONTEXT * times) for times in (1, 2, 5)]
    passages += ["whale", "blue whale", ""]
    scores, _ = models._scores("r", "blue whale", passages)
    assert scores == [0.5, 0.5, 0.5, 0.5, 1, 0]
    assert all(sent["query"] == "blue whale" for sent in received)
    assert len(received) < 30


@pytest.mark.parametrize("refusal", REFUSALS)
def test_a_long_question_is_cut_equally_for_all_passages(received, monkeypatch, refusal):
    monkeypatch.setattr(model_endpoint, "too_long", refusal)
    question = "blue " + "1 " * 500
    passages = [f"blue {i}" for i in range(30)] + ["2" * 1000]
    scores, _ = models._scores("r", question, passages)
    assert min(scores[:30]) > scores[30] == 0
    used = received[-1]["query"]
    scored = {text for sent in received if sent["query"] == used for text in sent["documents"]}
    assert question.startswith(used) and len(used) > CONTEXT // 4
    assert set(passages[:30]) <= scored
    assert len(received) < 30


def test_the_limit_of_a_reranker_is_a_setting(received, monkeypatch):
    monkeypatch.setenv("REEF_RERANK_MODELS", json.dumps({"r": {"max_input_bytes": 60}}))
    models._scores("r", "blue whale", ["。" * 90, "whale"])
    models._scores("r", "é" * 40, ["whale"])
    models._scores("r", "é" * 40, ["whale", "x" * 90])
    pairs = [(sent["query"], sent["documents"]) for sent in received]
    assert pairs == [
        ("blue whale", ["。" * 16, "whale"]),
        ("é" * 27, ["whale"]),
        ("é" * 15, ["whale", "x" * 30]),
    ]


def test_a_passage_is_cut_at_once_to_the_counts_in_the_refusal(received, monkeypatch):
    monkeypatch.setattr(model_endpoint, "too_long", llama)
    models._scores("r", "blue whale", ["1" * CONTEXT * 20])
    assert len(received) == 2


def test_a_text_over_the_limit_of_its_attribute_reaches_no_model(received):
    schema = {"text": {"type": "string", "embed": {"model": "m", "attribute": "v", "dims": 4}}}
    with pytest.raises(ValueError, match="Invalid value for text: String exceeds attribute size limit"):
        models.auto_embed([{"id": 1, "text": "x" * 5000}], schema, {})
    assert not received
