"""Patterns whose syntax or cost the planners must not misjudge."""

import random
import string
import time

import pytest
from conftest import settle, write

from reef import attributes, ordered
from reef.filters import compile_filter
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store

OPTED = {"type": "string", "regex": True, "glob": True, "fuzzy": True}
URL = "/v2/namespaces/ns"


def fill(client, matching):
    rows = [{"id": key, "s": f"reef {key}"} for key in range(1000)]
    rows += [{"id": 1000 + key, "s": text} for key, text in enumerate(matching)]
    body = {"schema": {"id": "uint", "s": OPTED}, "upsert_rows": rows}
    assert client.post(URL, json=body).is_success
    settle(client)


def found(client, expr):
    body = {"rank_by": ["id", "asc"], "limit": 1000, "filters": expr}
    answer = client.post(f"{URL}/query", json=body)
    assert answer.status_code == 200, answer.text
    return [row["id"] for row in answer.json()["rows"]]


@pytest.mark.parametrize(
    "text",
    [
        "abc{02}def",
        "abc{2,01}def",
        "abc{\u0662}def",
        "abc{2,\u0663}def",
        "abc{1000000000}def",
    ],
)
def test_braces_that_re2_reads_as_plain_text_are_found(client, monkeypatch, text):
    fill(client, [text])
    expr = ["s", "Regex", text]
    with monkeypatch.context() as patch:
        patch.setenv("REEF_INDEX", "0")
        assert found(client, expr) == [1000]
    assert found(client, expr) == [1000]


@pytest.mark.parametrize("code", ["D800", "DFFF"])
def test_a_regex_with_a_surrogate_escape_is_answered_as_by_the_scan(client, monkeypatch, code):
    fill(client, ["zzz"])
    expr = ["s", "Regex", f"zzz|abc\\x{{{code}}}"]
    with monkeypatch.context() as patch:
        patch.setenv("REEF_INDEX", "0")
        assert found(client, expr) == [1000]
    assert found(client, expr) == [1000]


def test_planning_patterns_of_common_trigrams_costs_no_more_than_a_few_scans(client, monkeypatch):
    rng = random.Random(1)
    template = "".join(rng.choices(string.ascii_lowercase + string.digits, k=900))
    rows = [{"id": key, "s": template * (key % 5 < 3) + f" x{key}"} for key in range(4000)]
    body = {"schema": {"id": "uint", "s": OPTED}, "upsert_rows": rows}
    assert client.post(URL, json=body).is_success
    settle(client)

    def pattern():
        starts = rng.choices(range(870), k=190)
        return ["s", "Regex", "|".join(template[start : start + 26] for start in starts)]

    expr = ["And", [pattern() for _ in range(40)]]

    def seconds():
        started = time.perf_counter()
        found(client, expr)
        return time.perf_counter() - started

    indexed = min(seconds() for _ in range(2))
    monkeypatch.setenv("REEF_INDEX", "0")
    assert indexed < 5 * min(seconds() for _ in range(2))


@pytest.mark.parametrize("how", ["And", "Or"])
def test_patterns_with_one_common_prefix_do_not_read_every_entry_for_each(tmp_path, monkeypatch, how):
    store = Store(tmp_path / "x.db")
    rows = [{"id": i, "s": f"Prefix {i}"} for i in range(400)]
    write(store, "ns", {"upsert_rows": rows})
    read = []
    keys = ordered.Reader.keys

    def counted(reader, found, cap):
        selected = keys(reader, found, cap)
        read.append(cap if selected is None else len(selected))
        return selected

    monkeypatch.setattr(ordered.Reader, "keys", counted)
    expr = [how, [["s", "Glob", f"Prefix *{i}*"] for i in range(100)]]
    body = {"filters": expr, "aggregate_by": {"c": ["Count"]}}
    with store.transaction() as db:
        info = store.info(db, "ns")
        answers = [
            search(source, body, info["schema"], info["metric"])[0]
            for source in (IndexedSource(store, db, info), ListSource(rows))
        ]
    assert answers[0] == answers[1]
    assert sum(read) <= 10 * len(rows)


def wide_class(number):
    ranges = (f"{chr(200 + number + at)}-{chr(2900 + number + at)}" for at in range(340))
    return f"[{''.join(ranges)}]"


@pytest.mark.parametrize(
    ("operator", "pattern"),
    [("IGlob", wide_class), ("Regex", lambda number: f"(?i)\\pL{{300}}{number}")],
    ids=["IGlob", "Regex"],
)
def test_translating_patterns_stops_at_the_query_timeout(client, monkeypatch, operator, pattern):
    schema = {"s": {"type": "string", "regex": operator == "Regex", "filterable": True}}
    assert client.post(URL, json={"schema": schema, "upsert_rows": [{"id": 1, "s": "x"}]}).is_success
    monkeypatch.setenv("REEF_QUERY_TIMEOUT_SECONDS", "1")
    filters = ["Or", [["s", operator, pattern(number)] for number in range(60)]]
    body = {"rank_by": ["id", "asc"], "limit": 1, "filters": filters}
    started = time.perf_counter()
    status = client.post(f"{URL}/query", json=body).status_code
    assert time.perf_counter() - started < 2.5
    assert status in (200, 503)


@pytest.mark.parametrize("operator", ["Glob", "IGlob"])
@pytest.mark.parametrize("pattern", ["**/", "**/**/"])
def test_a_pattern_of_only_a_directory_prefix_matches_everything(operator, pattern):
    test = compile_filter(["s", operator, pattern])
    texts = ("a", "a/b", "/a", "a/", "", "a\nb")
    assert [text for text in texts if not test({"s": text})] == []
    assert compile_filter(["s", operator, pattern + "b"])({"s": "a/b"})
    assert not compile_filter(["s", operator, pattern + "b"])({"s": "a/ab"})


def test_a_pattern_has_no_candidates_in_an_empty_namespace(tmp_path):
    store = Store(tmp_path / "x.db")
    write(store, "ns", {"upsert_rows": [{"id": 1, "s": "ab"}]})
    write(store, "ns", {"deletes": [1]})
    with store.transaction() as db:
        info = store.info(db, "ns")
        source = IndexedSource(store, db, info)
        part = {"filters": ["s", "Glob", "a*"]}
        assert attributes.candidates(source, part, info["schema"], 1, source.ranges) == set()
