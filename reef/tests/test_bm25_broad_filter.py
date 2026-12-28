"""Which way BM25 takes under an Eq or In: along the keys of the filter, or the postings first."""

import random

import pytest

from reef import attributes, text_index
from reef.config import index_settings
from reef.source import IndexedSource
from reef.store import Store

URL = "/v2/namespaces/docs"
SIZE = 600
SCHEMA = {
    "id": "uint",
    "text": {"type": "string", "full_text_search": True},
    "half": "string",
    "tenth": "uint",
    "maybe": "int",
}


def rows_of():
    """Return documents that nearly all have the word `every`, and few the words `some` and `rare`."""
    rng = random.Random(4)
    rows = []
    for number in range(SIZE):
        words = ["every"] * rng.choice([0, 1, 1, 1, 2, 2, 3])
        words += ["some"] * (rng.random() < 0.2) + ["rare"] * (rng.random() < 0.05) + ["other"]
        row = {"id": number, "text": " ".join(words), "half": "ab"[rng.random() < 0.5]}
        rows.append(row | {"tenth": rng.randrange(10), "maybe": rng.choice([1, None])})
    return rows


@pytest.fixture
def docs(client, monkeypatch):
    assert client.post(URL, json={"schema": SCHEMA, "upsert_rows": rows_of()}).is_success
    monkeypatch.setattr(index_settings, "attribute_cap", 1)
    monkeypatch.setattr(index_settings, "posting_budget", 5)
    monkeypatch.setattr(text_index, "MAX_FILTER_POSTINGS", 5)
    return client


@pytest.fixture
def looked_up(monkeypatch):
    """Collect the terms whose postings are looked up by the keys of a filter."""
    seen = []
    original = text_index._postings_by_key

    def spy(source, field, term, keys):
        seen.append(term)
        return original(source, field, term, keys)

    monkeypatch.setattr(text_index, "_postings_by_key", spy)
    return seen


def ask(client, words, filters, **page):
    """Return the rows and the number of documents that a filtered ranking reports as examined."""
    body = {"rank_by": ["text", "BM25", words], "filters": filters, "limit": 10} | page
    answer = client.post(f"{URL}/query", json=body)
    assert answer.status_code == 200, answer.text
    examined = answer.json()["performance"]["exhaustive_search_count"]
    return answer.json()["rows"], examined, answer.headers["x-reef-plan"]


HALF, TENTH = ["half", "Eq", "a"], ["tenth", "Eq", 3]
TWO, THREE = ["half", "In", ["a", "none"]], ["tenth", "In", [3, 77]]
CASES = [
    ("some rare", HALF, False),
    ("some rare", TWO, False),
    ("rare", TENTH, False),
    ("every", TENTH, True),
    ("every", THREE, True),
    ("every other", TENTH, True),
    ("every other some", THREE, True),
]


@pytest.mark.parametrize(("words", "filters", "along"), CASES, ids=str)
def test_the_cheaper_way_is_taken_and_equals_the_scan(
    docs, monkeypatch, looked_up, words, filters, along
):
    for page in ({"limit": 1}, {"limit": 10, "offset": 7}, {"limit": 1000}):
        looked_up.clear()
        rows, examined, plan = ask(docs, words, filters, **page)
        assert (bool(looked_up), plan) == (along, "bm25-filtered")
        assert len(rows) <= examined <= page["limit"] + page.get("offset", 0)
        with monkeypatch.context() as patch:
            patch.setenv("REEF_INDEX", "0")
            assert ask(docs, words, filters, **page)[0] == rows


def test_more_postings_than_a_query_may_hold_are_not_scored_first(docs, monkeypatch, looked_up):
    monkeypatch.setattr(text_index, "MAX_UNION_POSTINGS", 20)
    expected = ask(docs, "some rare", HALF)
    assert looked_up and expected[2] == "bm25-filtered"


def test_a_filter_for_missing_values_is_still_answered(docs, monkeypatch):
    rows, _, plan = ask(docs, "some rare", ["maybe", "Eq", None])
    assert plan == "bm25-filtered"
    monkeypatch.setenv("REEF_INDEX", "0")
    assert ask(docs, "some rare", ["maybe", "Eq", None])[0] == rows


def test_the_keys_of_an_in_are_searched_by_value(tmp_path):
    """Reading every entry of the attribute would cost more than scoring the postings first."""
    store = Store(tmp_path / "x.db")
    rows = [{"id": number, "group": number % 50} for number in range(3000)]
    store.submit("ns", {"schema": {"id": "uint", "group": "int"}, "upsert_rows": rows})
    ran = []
    with store.transaction() as db:
        info = store.info(db, "ns")
        source = IndexedSource(store, db, info)
        db.set_trace_callback(ran.append)
        keys = [*attributes.scalar_equality_keys(source, ["group", "In", [2, 1]], info["schema"])]
        db.set_trace_callback(None)
        assert keys == sorted(str(row["id"]) for row in rows if row["group"] in (1, 2))
        statement = next(sql for sql in ran if " IN (" in sql)
        steps = [step["detail"] for step in db.execute(f"EXPLAIN QUERY PLAN {statement}")]
    assert any("value=?" in step for step in steps), steps
