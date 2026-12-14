import random
import re
import time

import pytest

from reef.highlight import _fragment_ranges, _sentence_ranges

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
