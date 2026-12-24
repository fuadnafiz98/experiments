import random
import re
import time

import pytest

from reef.config import index_settings
from reef.highlight import _fragment_ranges, _sentence_ranges
from reef.source import IndexedSource

_OLD_SENTENCE = re.compile(r".+?(?:[.!?]+[\"'’”»\])]*(?=\s|$)|[。！？]+|$)", re.MULTILINE)
_ALPHABET = "abcXYZ 019.!?。！？\"'’”»])([«“ \t\r\n\x0b\x0c\x1c\x85\u00a0\u2028\u3000éßİﬁ東京日本語한국어😀👍🏽\u0301-_,;:…"


def _old_ranges(text):
    return [match.span() for match in _OLD_SENTENCE.finditer(text)]


def _corpus():
    rng = random.Random(20261214)
    samples = [
        "",
        "\n",
        "\n\n",
        ".",
        "a",
        "a.",
        ".a",
        "Hello world. Next one! And? Done",
        'He said "stop." Then left.',
        "Quote ends.” Next «one».» End",
        "(Aside.) More text (nested.)) here.",
        "東京は大きい。大阪も！本当？はい",
        "混合 text。English part. 日本語！！？続き",
        "Wait... what?! Really?!?! Yes.",
        "dotted leader ........ 42",
        "v1.2.3 and example.com/a.b?c=d!e",
        "line one.\nline two\r\nline three.\r\n\nend",
        "trailing whitespace.   \t ",
        "nbsp. next. ideographic space.　next",
        "unicode sep. next.\x85more.\x1cend",
        "no terminators at all just words",
        "?!" * 50 + "x",
        "." * 300,
        "." * 300 + " tail",
        "!" * 200 + "\n" + "?" * 200,
        " " * 100 + "a. b",
        "。" * 100 + "x",
        "a" + '"' * 50 + ". b",
        "a." + '"' * 50 + "x. y",
        "a." + ")" * 50,
        "\t\t.\t.\t",
    ]
    while len(samples) < 300:
        size = rng.choice([1, 2, 5, 20, 80, 300])
        weights = rng.choice(["uniform", "punct", "space", "cjk"])
        pool = {
            "uniform": _ALPHABET,
            "punct": ".!?\"')]» a\n",
            "space": " \t\n\r　.a",
            "cjk": "東京。！？日本 .a",
        }[weights]
        samples.append("".join(rng.choice(pool) for _ in range(size)))
    return samples


@pytest.mark.parametrize("text", _corpus())
def test_sentence_ranges_match_former_regex(text):
    assert list(_sentence_ranges(text)) == _old_ranges(text)


def test_sentence_ranges_match_former_regex_on_whitespace_and_terminator_neighbors():
    neighbors = [chr(c) for c in range(0x3100)] + [" ", " ", " ", "﻿", "\U0001f600"]
    for char in neighbors:
        text = f"a.{char}b?{char}。{char}"
        assert list(_sentence_ranges(text)) == _old_ranges(text), repr(char)


def test_sentence_fragments_unchanged():
    text = 'One. Two!" three?\n东京。 ok... no.x end'
    assert [text[a:b] for a, b in _fragment_ranges(text, "sentence")] == [
        "One.",
        'Two!"',
        "three?",
        "东京。",
        "ok...",
        "no.x end",
    ]


@pytest.mark.parametrize(
    "text",
    [
        "fox " + "." * 200_000 + "x",
        "fox " + "?!" * 100_000 + "x",
        "a" + "." * 100_000 + ")" * 100_000 + "x",
        "a." * 100_000,
        ("a" * 50 + "." * 50) * 2_000,
    ],
)
def test_sentence_ranges_linear_on_pathological_input(text):
    started = time.perf_counter()
    ranges = list(_fragment_ranges(text, "sentence"))
    assert time.perf_counter() - started < 0.5
    assert ranges


MARKED = ["Highlight", "text"]
CORAL = ["text", "BM25", "coral"]
NEAR = ["other", "VectorDist", [1, 0]]
# Requests whose page the index finds, and what they compute for it.
PAGES = [
    {"rank_by": CORAL, "compute_attributes": {"mark": MARKED}},
    {"rank_by": CORAL, "offset": 3, "compute_attributes": {"mark": MARKED, "far": NEAR}},
    {"rank_by": CORAL, "filters": ["cat", "Eq", "a"], "compute_attributes": {"mark": MARKED}},
    {"rank_by": CORAL, "filters": ["cat", "In", ["a", "b"]], "compute_attributes": {"far": NEAR}},
    # The score reads an attribute that neither the projection nor the highlight names.
    {
        "rank_by": ["Sum", [CORAL, ["note", "BM25", "kelp"]]],
        "compute_attributes": {"mark": MARKED},
        "exclude_attributes": ["note", "text"],
    },
    {
        "rank_by": ["n", "desc"],
        "compute_attributes": {"mark": [*MARKED, {"rank_fragments_by": CORAL}], "far": NEAR},
        "exclude_attributes": ["other"],
    },
    {
        "rank_by": ["n", "asc"],
        "filters": ["cat", "Eq", "rare"],
        "compute_attributes": {"far": NEAR},
        "include_attributes": ["cat"],
    },
    {"rank_by": ["v", "ANN", [1, 1]], "compute_attributes": {"far": NEAR}, "include_attributes": ["v"]},
    {"rank_by": ["v", "kNN", [1, 1]], "filters": ["n", "Gt", 9], "compute_attributes": {"far": NEAR}},
    {"rank_by": CORAL, "compute_attributes": {}},
]
# Computed scores need the statistics of every document, and mistakes the messages of the engine.
SCANNED = [
    {"rank_by": CORAL, "compute_attributes": {"mark": MARKED, "score": ["text", "BM25", "kelp"]}},
    {"rank_by": CORAL, "compute_attributes": {"score": ["Product", 2, ["note", "BM25", "kelp"]]}},
    {"rank_by": CORAL, "compute_attributes": {"far": ["other", "VectorDist"]}},
    {"rank_by": CORAL, "compute_attributes": [["Highlight", "text"]]},
    {"rank_by": CORAL, "compute_attributes": {"mark": "Highlight"}},
]


@pytest.fixture
def reefs(client):
    schema = {
        "text": {"type": "string", "full_text_search": True},
        "note": {"type": "string", "full_text_search": True},
        "v": {"type": "[2]f32", "ann": True},
        "other": {"type": "[2]f32", "ann": True},
    }
    rows = [
        {
            "id": key,
            "text": f"Coral number {key}. " + "Kelp and coral. " * (key % 4) + "The end.",
            "note": "kelp" if key % 3 else "coral kelp",
            "cat": "rare" if key == 7 else "ab"[key % 2],
            "n": key % 11,
            "v": [key % 5, 1],
            "other": [key % 7, 2],
        }
        for key in range(80)
    ]
    body = {"schema": schema, "distance_metric": "euclidean_squared", "upsert_rows": rows}
    assert client.post("/v2/namespaces/docs", json=body).is_success
    return client


def _ask(client, monkeypatch, body, **settings):
    """(status, answer without its times, whether it scanned)."""
    scans = []
    scan = IndexedSource.scan

    def spy(source, *args):
        rows = scan(source, *args)
        # _first_ordered answers inside scan() without reading every document.
        scans.append(source.scanned is not None or source.partial is not None)
        return rows

    with monkeypatch.context() as patch:
        patch.setattr(IndexedSource, "scan", spy)
        patch.setenv("REEF_INDEX", settings.get("index", "1"))
        patch.setattr(index_settings, "disabled", settings.get("disabled", set()))
        response = client.post("/v2/namespaces/docs/query", json=body)
    answer = response.json()
    if response.is_success:
        read = answer["performance"]["exhaustive_search_count"]
        answer = answer | {"performance": read}
    return response.status_code, answer, any(scans)


@pytest.mark.parametrize("body", PAGES)
def test_attributes_computed_from_the_page_need_no_scan(reefs, monkeypatch, body):
    body = body | {"limit": 5}
    expected = _ask(reefs, monkeypatch, body, index="0")[:2]
    assert expected[0] == 200, expected
    assert _ask(reefs, monkeypatch, body) == (*expected, False)
    assert _ask(reefs, monkeypatch, body, disabled={"computed-page"}) == (*expected, True)


@pytest.mark.parametrize("body", SCANNED)
def test_other_computed_attributes_still_scan(reefs, monkeypatch, body):
    body = body | {"limit": 5}
    expected = _ask(reefs, monkeypatch, body, index="0")[:2]
    assert _ask(reefs, monkeypatch, body) == (*expected, True)
