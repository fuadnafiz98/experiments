"""Counts, grouped counts, word conditions and filtered sorts from the index equal reading everything."""

import itertools
import json
import random
import re

import pytest
from conftest import verified, write

from reef import attributes, counts, predicate, walk
from reef.config import index_settings
from reef.filters import compile_filter
from reef.models import search
from reef.source import IndexedSource
from reef.store import Store
from tests.test_r9_ordered import COUNT, compare

LONG = "x" * 300
SCHEMA = {
    "cat": "string",
    "long": "string",
    "flag": "bool",
    "n": "int",
    "u": "uint",
    "f": "float",
    "at": "datetime",
    "tags": "[]string",
    "nums": "[]int",
    "text": {"type": "string", "full_text_search": True},
    "texts": {"type": "[]string", "full_text_search": True},
    "words": {"type": "[]string", "full_text_search": {"tokenizer": "pre_tokenized_array"}},
    "vec": {"type": "[2]f32", "ann": True},
}
WORDS = "red reef coral corals tide ab abc the".split()


def document(rng, key):
    """A document with many ties, nulls, missing attributes and values without a posting."""
    row = {
        "cat": rng.choice("aab"),
        "long": rng.choice(["s", "é", LONG, LONG + "b"]),
        "flag": rng.random() < 0.5,
        "n": rng.choice([0, 1, 1, 2, -5]),
        "u": rng.choice([0, 1, 2**63 - 1, 2**63, 2**64 - 1]),
        "f": rng.choice([0.0, -0.0, 0.1, 0.30000000000000004]),
        "at": rng.choice(["2024-02-29", "1969-12-31T23:59:59.999Z", "2024-02-29T00:00:00.001Z"]),
        "tags": rng.choice([[], ["r"], ["r", "r", "g"], [LONG], ["g", LONG]]),
        "nums": [rng.randrange(4) for _ in range(rng.randrange(4))],
        "text": " ".join(rng.choices(WORDS, k=rng.randrange(6))),
        "texts": rng.choices(WORDS, k=rng.randrange(3)),
        "words": rng.choices(["red reef", "red", "10"], k=rng.randrange(3)),
    }
    row = {name: None if rng.random() < 0.1 else value for name, value in row.items()}
    row = {name: value for name, value in row.items() if rng.random() > 0.1}
    return {"id": key, "vec": [rng.random(), 1.0]} | row


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "x.db")


@pytest.fixture(autouse=True)
def wide(monkeypatch):
    """Limits that let a namespace of a few hundred documents use every path."""
    monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", 1)
    monkeypatch.setattr(index_settings, "attribute_cap", 3)


@pytest.fixture(params=[0, 1, 10**6], ids=["keys-first", "mixed", "entries-first"])
def driver(request, monkeypatch):
    """Whether statements start from the matching keys or from the entries of the namespace."""
    monkeypatch.setattr(walk, "SELECTIVE", request.param)


def seed(store, kind="uint", count=200):
    rng = random.Random(count)
    ids = {"uint": range(count), "string": [f"{i}é" for i in range(count)]}.get(kind)
    ids = ids or [f"00000000-0000-0000-0000-{i * 7919:012x}" for i in range(count)]
    rows = [document(rng, key) for key in ids]
    body = {"distance_metric": "cosine_distance", "schema": {"id": kind, **SCHEMA}}
    write(store, "ns", body | {"upsert_rows": rows})
    # The same keys with other values: no statement may read them.
    others = [document(rng, key) | {"cat": "z", "text": "red reef"} for key in ids]
    write(store, "neighbour", body | {"upsert_rows": others})
    assert verified(store, "ns") == []
    return list(ids)


def paths(store, body, name="ns"):
    """(paths that answer, number of documents read)."""
    read = []
    with store.transaction() as db:
        info = store.info(db, name)
        source = IndexedSource(store, db, info)
        body_of = source._body
        source._body = lambda key: read.append(key) or body_of(key)
        search(source, body, info["schema"], info["metric"])
    return [record.path for record in source.plans], len(read)


# Each is answered by a predicate without a residual, and none by few candidates.
FILTERS = [
    ["n", "Gte", 0],
    ["cat", "NotEq", "b"],
    ["Not", ["cat", "In", ["b", "c"]]],
    ["nums", "NotContains", 2],
    ["And", [["n", "Lt", 2], ["cat", "Eq", "a"]]],
    ["Or", [["n", "Gt", 1], ["text", "ContainsAnyToken", "tide"]]],
    ["text", "ContainsAllTokens", "red reef red"],
    ["text", "ContainsAnyToken", "coral tide"],
    ["Not", ["text", "ContainsAllTokens", "reef"]],
    ["And", [["cat", "Eq", "a"], ["text", "ContainsAllTokens", "red cor", {"last_as_prefix": True}]]],
    ["text", "ContainsAllTokens", "ab", {"last_as_prefix": True}],
    ["text", "ContainsAnyToken", ""],
    ["Not", ["text", "ContainsAnyToken", "!"]],
    ["text", "ContainsAllTokens", "x" * 200],
    ["texts", "ContainsAllTokens", "red reef"],
    ["words", "ContainsAnyToken", ["red reef"]],
    ["And", []],
    ["Not", ["And", []]],
]


@pytest.mark.parametrize("kind", ["uint", "string", "uuid"])
def test_filtered_sorts_read_only_their_page(store, driver, kind):
    seed(store, kind)
    sorts = [[name, way] for name in ("n", "u", "f", "at", "id") for way in ("asc", "desc")]
    sorts += [[["n", way], ["id", "asc"]] for way in ("asc", "desc")]
    bodies = [
        {"rank_by": sort, "limit": limit, "offset": offset, "filters": expr}
        for sort, expr in itertools.product(sorts, FILTERS)
        for limit, offset in ((3, 0), (7, 30), (150, 0))
    ]
    compare(store, bodies)
    for body in bodies[::7]:
        taken, read = paths(store, body)
        assert taken == ["ordered-walk"], body
        assert read <= body["limit"] + body["offset"], body


@pytest.mark.parametrize("kind", ["uint", "string"])
def test_two_sorts(store, driver, kind):
    seed(store, kind)
    names = ["n", "u", "f", "at", *(["id"] if kind == "uint" else [])]
    sorts = [
        [[first, one], [second, two], *last]
        for first, second in itertools.permutations(names, 2)
        for one, two in itertools.product(("asc", "desc"), repeat=2)
        for last in ([], [["id", "asc"]])
    ]
    filters = [None, *FILTERS[:3], FILTERS[6], ["And", []], ["Not", ["And", []]]]
    bodies = [
        {"rank_by": sort, "limit": limit} | ({"filters": expr} if expr else {})
        for sort in sorts
        for expr in filters
        for limit in (4, 60)
    ]
    compare(store, bodies)
    for body in bodies[::11]:
        taken, read = paths(store, body)
        assert taken == ["ordered-walk"] and read <= body["limit"], body
    for rest in ([["cat", "asc"], ["n", "asc"]], [["n", "asc"], ["u", "asc"], ["f", "asc"]]):
        body = {"rank_by": rest, "limit": 4}
        compare(store, [body])
        assert paths(store, body)[0] == ["scan"]


def test_a_value_that_does_not_sort_is_left_to_the_documents(store, driver):
    """A document written past the API holds an integer as its float."""
    from reef import index
    from reef.layout import Codec, read_layout
    from reef.store import encode

    seed(store)
    with store.transaction(write=True) as db:
        codec = Codec(read_layout(db, "ns"), store.keys)
        store.insert(db, "ns", codec, 1000, encode({"id": 1000, "f": 2, "n": 1}))
        index.rebuild(store, db, "ns")
    bodies = [
        {"rank_by": [["f", "asc"], ["n", "desc"]], "limit": 5},
        {"rank_by": [["n", "asc"], ["f", "desc"]], "limit": 5},
        {"rank_by": ["f", "asc"], "limit": 5, "filters": FILTERS[1]},
        {"aggregate_by": {"d": ["CountDistinct", "f"]}, "filters": FILTERS[1]},
    ]
    compare(store, bodies)
    for body in bodies:
        assert paths(store, body)[0] == ["scan"], body


GROUPS = ["cat", "flag", "n", "u", "at", "long", "id", {"each": ["ForEachUnique", "nums"]}]
AGGREGATES = [
    {"count": ["Count"]},
    {"z": ["Count"], "a": ["Count"]},
    {"count": ["Count"], "d": ["CountDistinct", "flag"], "e": ["CountDistinct", "u"]},
    {"d": ["CountDistinct", "f"]},
    {"d": ["CountDistinct", "long"], "count": ["Count"]},
]


@pytest.mark.parametrize("kind", ["uint", "string"])
def test_groups(store, driver, kind):
    seed(store, kind)
    groups = [[one] for one in GROUPS]
    groups += [list(pair) for pair in itertools.permutations(GROUPS, 2)]
    groups += [["cat", "flag", "n"]]
    bodies = [
        {"aggregate_by": aggregates, "group_by": by} | ({"filters": expr} if expr else {})
        for by in groups
        for aggregates in AGGREGATES
        for expr in (None, *FILTERS[:3], FILTERS[6], FILTERS[-1])
    ]
    pages = [{}, {"limit": 3}, {"limit": 2, "offset": 2}, {"limit": 5, "offset": 500}]
    compare(store, [body | pages[i % 4] for i, body in enumerate(bodies)])
    for body in bodies[::13]:
        # A long string counts in one group more, and only its document tells in which.
        if ["CountDistinct", "long"] not in body["aggregate_by"].values():
            assert paths(store, body)[0] == ["group-index"], body


def test_groups_of_scalars_that_are_always_posted_read_nothing(store, driver):
    seed(store)
    for by in (["flag"], ["n"], ["u"], ["at"], ["id"]):
        for expr in FILTERS:
            body = COUNT | {"group_by": by if by != ["n"] else [{"k": "n"}], "filters": expr}
            assert paths(store, body) == (["group-index"], 0), body


def test_distinct_counts_without_groups(store, driver):
    seed(store)
    fields = ["cat", "long", "flag", "n", "u", "f", "at", "id"]
    bodies = [
        {"aggregate_by": aggregates} | ({"filters": expr} if expr else {})
        for expr in (None, *FILTERS)
        for aggregates in (
            *({"d": ["CountDistinct", field]} for field in fields),
            {f"d{i}": ["CountDistinct", field] for i, field in enumerate(fields)},
            {"d": ["CountDistinct", "long"], "count": ["Count"], "e": ["CountDistinct", "u"]},
        )
    ]
    compare(store, bodies)
    assert all(paths(store, body)[0] == ["count-index"] for body in bodies)


def test_a_short_posting_limit_leaves_out_other_types_too(store, monkeypatch):
    """REEF_ATTRIBUTE_POSTING_MAX_BYTES also applies to numbers and UUIDs, but not in `ordered`."""
    monkeypatch.setattr(attributes, "MAX_POSTING_BYTES", 6)
    seed(store)
    fields = ["long", "u", "at", "cat"]
    distinct = {field: ["CountDistinct", field] for field in fields}
    bodies = [{"aggregate_by": distinct}, {"aggregate_by": distinct, "filters": FILTERS[0]}]
    bodies += [COUNT | {"group_by": [field, "flag"], "filters": FILTERS[0]} for field in fields]
    bodies += [COUNT | {"group_by": [{"each": ["ForEachUnique", "nums"]}], "filters": FILTERS[0]}]
    compare(store, bodies)
    assert paths(store, bodies[1])[0] == ["count-index"]


def test_counts_read_no_document(store, driver):
    seed(store)
    for expr in FILTERS:
        body = COUNT | {"filters": expr}
        compare(store, [body])
        assert paths(store, body) == (["count-index"], 0), body


def test_without_the_paths_a_count_is_answered_as_before(store, monkeypatch):
    """The empty range settles the count, although the index cannot answer the other condition."""
    monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", 4)
    seed(store)
    names = {"walk-predicate", "walk-two-keys", "count-predicate", "group-predicate"}
    body = COUNT | {"filters": ["And", [["n", "Gte", 5000], ["cat", "Glob", "a*"]]]}
    for disabled in (set(), names | {"matching-predicate"}):
        monkeypatch.setattr(index_settings, "disabled", disabled)
        compare(store, [body])
        assert paths(store, body) == (["count-index"], 0)


def test_the_deepest_filter_of_a_predicate_fits_into_every_statement(store, driver):
    """Releases of SQLite before 3.46 limit how deep the parentheses of a statement nest."""
    seed(store)
    for deepest in (FILTERS[8], FILTERS[9]):
        expr = deepest
        with store.transaction() as db:
            info = store.info(db, "ns")
            for level in range(predicate.MAX_DEPTH + 9):
                deeper = [["Or", "And"][level % 2], [["n", "Eq", -5 + level], ["Not", expr]]]
                if predicate.compile(IndexedSource(store, db, info), deeper, info["schema"]) is None:
                    break
                expr = deeper
        assert level > predicate.MAX_DEPTH / 2 - 2
        parts = [COUNT, COUNT | {"group_by": ["flag", "long"]}, COUNT | {"group_by": ["id"]}]
        parts += [{"aggregate_by": {"d": ["CountDistinct", "long"]}}, {"rank_by": ["id", "asc"]}]
        parts += [{"rank_by": ["n", "asc"]}, {"rank_by": [["n", "asc"], ["u", "asc"]]}]
        ranked = {"limit": 150}
        for one in (expr, ["And", [expr, ["n", "Lt", 2]]]):
            compare(
                store,
                [part | {"filters": one} | (ranked if "rank_by" in part else {}) for part in parts],
            )


@pytest.mark.parametrize("most", [predicate.MAX_NODES, predicate.MAX_NODES + 1])
def test_the_widest_filter_of_a_predicate_fits_into_every_statement(store, driver, most):
    """SQLite limits the depth of an expression, to which every condition of an And or Or adds."""
    seed(store, count=60)
    parts = [COUNT, COUNT | {"group_by": ["flag", "long", "u"]}, {"rank_by": ["id", "asc"], "limit": 9}]
    parts += [{"aggregate_by": {"d": ["CountDistinct", "long"], "e": ["CountDistinct", "n"]}}]
    parts += [
        {"rank_by": ["n", "asc"], "limit": 9},
        {"rank_by": [["n", "asc"], ["u", "asc"]], "limit": 9},
    ]
    deep = ["cat", "Eq", "a"]
    for level in range(6):
        deep = [["Or", "And"][level % 2], [["n", "Eq", -5 + level], ["Not", deep]]]
    room = most - 30
    filters = [
        ["And", [["cat", "NotEq", f"v{i}"] for i in range(most)]],
        ["Or", [["cat", "Eq", "ab"[i] if i < 2 else f"v{i}"] for i in range(most)]],
        ["Or", [["n", "Lt", i - 3] for i in range(most)]],
        ["And", [deep, *(["cat", "NotEq", f"v{i}"] for i in range(room))]],
        ["Not", ["Or", [deep, *(["cat", "Eq", f"v{i}"] for i in range(room))]]],
    ]
    compare(store, [part | {"filters": expr} for expr in filters for part in parts])


# An Or, or a comparison that a missing value satisfies, which few documents match.
FEW = [
    ["Or", [["n", "Lt", -9], ["u", "Eq", 77]]],
    ["Or", [["n", "Gt", 1], ["nums", "ContainsAny", [2, 3]]]],
    ["Or", [["n", "Gt", 1], ["And", [["cat", "Eq", "b"], ["n", "Lt", 1]]]]],
    ["n", "Lt", 0],
    ["And", [["n", "Lt", 1], ["cat", "NotEq", "b"]]],
    ["And", [["u", "Gte", 0], ["Or", [["n", "Eq", 2], ["n", "Eq", -5]]]]],
    ["And", [["Or", [["n", "Eq", 2], ["n", "Eq", -5]]], ["Or", [["cat", "Eq", "b"], ["n", "Eq", 2]]]]],
    ["And", [["n", "Lt", 1], ["n", "Lt", 9], ["nums", "NotContains", 1]]],
]


@pytest.mark.parametrize("kind", ["uint", "string"])
def test_filters_without_a_lookup_start_from_their_keys(store, driver, kind):
    """Otherwise the first page tests every document of the namespace."""
    seed(store, kind)
    parts = [COUNT, COUNT | {"group_by": ["cat"]}, {"aggregate_by": {"d": ["CountDistinct", "u"]}}]
    parts += [{"rank_by": [field, way]} for field in ("n", "u", "id") for way in ("asc", "desc")]
    parts += [{"rank_by": [["n", "desc"], ["u", "asc"]]}, {"rank_by": [["u", "asc"], ["n", "desc"]]}]
    compare(store, [part | {"filters": expr, "limit": 9} for part in parts for expr in FEW])
    with store.transaction() as db:
        info = store.info(db, "ns")
        for expr in FEW:
            source = IndexedSource(store, db, info)
            found = source._exact_predicate(expr, info["schema"])
            assert found.estimate < 200 and "json_each" in found.members()[0], expr


def test_keys_that_older_json_functions_cut_are_not_passed_as_json(store):
    rows = [{"id": f"a\0{i}", "n": i, "m": i % 3} for i in range(40)]
    write(store, "ns", {"schema": {"id": "string"}, "upsert_rows": rows})
    few = {"filters": ["Or", [["n", "Lt", 3], ["n", "Gt", 38]]]}
    compare(store, [{"rank_by": ["m", "asc"], "limit": 9} | few, COUNT | few | {"group_by": ["m"]}])


def test_a_filtered_sort_reads_only_the_range_of_its_attribute(store, monkeypatch):
    """The newest page before some time must not test every later entry."""
    monkeypatch.setattr(walk, "SELECTIVE", 10**6)
    rows = [{"id": i, "n": None if i % 50 == 0 else i, "cat": "ab"[i % 2]} for i in range(200)]
    write(store, "ns", {"upsert_rows": rows})
    filters = [
        ["And", [["n", "Lt", 20], ["cat", "NotEq", "b"]]],
        ["And", [["n", "Gte", 9], ["n", "Lte", 60], ["cat", "NotEq", "b"]]],
        ["And", [["n", "Gt", 500], ["cat", "NotEq", "b"]]],
    ]
    bodies = [
        {"rank_by": ["n", way], "limit": limit, "filters": expr}
        for way in ("asc", "desc")
        for limit in (4, 100)
        for expr in filters
    ]
    compare(store, bodies)
    with store.transaction() as db:
        info = store.info(db, "ns")
        source = IndexedSource(store, db, info)
        statements = []
        db.set_trace_callback(statements.append)
        search(source, bodies[7], info["schema"], info["metric"])
        db.set_trace_callback(None)
    [walked] = [sql for sql in statements if "ORDER BY value DESC" in sql]
    assert re.search(r"AND field='n' AND value[<>]=\d+ AND value[<>]=\d+ AND ", walked)


def test_what_postings_cannot_group_is_left_to_the_documents(store):
    seed(store)
    declined = [
        # An array can hold a long string beside short ones.
        COUNT | {"group_by": [{"tag": ["ForEachUnique", "tags"]}]},
        COUNT | {"group_by": ["tags"]},
        COUNT | {"group_by": ["f", "cat"]},
        COUNT | {"group_by": ["f"], "filters": FILTERS[0]},
        COUNT | {"group_by": [{"day": ["DateTrunc", "day", "at"]}, "cat"], "filters": FILTERS[6]},
        {"aggregate_by": {"d": ["CountDistinct", ["Add", "n", 1]]}, "filters": FILTERS[6]},
        {"aggregate_by": {"d": ["Count", "nums"]}, "filters": FILTERS[6]},
    ]
    compare(store, declined)
    with store.transaction() as db:
        info = store.info(db, "ns")
        for body in declined:
            source = IndexedSource(store, db, info)
            assert source.count_groups(body, info["schema"]) is None and source.plans == [], body


def test_a_filter_with_few_candidates_keeps_its_billing(store, monkeypatch):
    monkeypatch.setattr(index_settings, "attribute_cap", 1024)
    rows = [{"id": i, "cat": "ab"[i % 10 == 0], "n": i} for i in range(100)]
    write(store, "ns", {"upsert_rows": rows})
    few = {"filters": ["And", [["cat", "Eq", "b"], ["n", "Lt", 50]]]}
    bodies = [COUNT, COUNT | {"group_by": ["cat"]}, {"aggregate_by": {"d": ["CountDistinct", "n"]}}]
    monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", 4)
    for body in (*bodies, {"rank_by": [["n", "asc"], ["id", "asc"]], "limit": 2}):
        with store.transaction() as db:
            info = store.info(db, "ns")
            source = IndexedSource(store, db, info)
            search(source, body | few, info["schema"], info["metric"])
        assert source.examined == 10 and not source.accounted
        assert [record.path for record in source.plans] == ["candidates"]


def test_group_limits_give_the_errors_of_the_engine(store, monkeypatch):
    """The engine limits the groups of one document; the index only knows sums."""
    from reef import query

    numbers = list(range(30))
    rows = [{"id": i, "a": numbers, "b": numbers, "n": i} for i in range(20)]
    write(store, "ns", {"schema": {"a": "[]int", "b": "[]int"}, "upsert_rows": rows})
    pair = [{"a": ["ForEachUnique", "a"]}, {"b": ["ForEachUnique", "b"]}]
    bodies = [COUNT | {"group_by": pair, "limit": 3}]
    bodies += [body | {"filters": ["n", "Gte", 1]} for body in bodies]
    assert paths(store, bodies[1])[0] == ["group-index"]
    compare(store, bodies)
    # 900 groups for each document, and 17,980 memberships beyond one for each document.
    for limits in ({"GROUP_COMBINATIONS": 899}, {"GROUP_MEMBERSHIPS": 17_000}):
        with monkeypatch.context() as patch:
            for name, value in limits.items():
                patch.setattr(query, f"MAX_{name}", value)
                patch.setattr(counts, f"MAX_{name.removeprefix('GROUP_')}", value, raising=False)
                if name == "GROUP_COMBINATIONS":
                    patch.setattr(counts, "MAX_GROUPS", value)
            compare(store, bodies)
            for body in bodies:
                with pytest.raises(ValueError, match="too many groups"):
                    paths(store, body)


def test_too_many_groups_or_unposted_values_are_left_to_the_documents(store, monkeypatch):
    seed(store)
    many = COUNT | {"group_by": ["id"], "filters": FILTERS[0]}
    monkeypatch.setattr(counts, "MAX_GROUPS", 50)
    monkeypatch.setattr(index_settings, "filter_budget", 20)
    unposted = {"filters": FILTERS[0], "aggregate_by": {"d": ["CountDistinct", "long"]}}
    grouped = COUNT | {"group_by": ["long", "cat"], "filters": FILTERS[0]}
    compare(store, [many, unposted, grouped])
    with store.transaction() as db:
        info = store.info(db, "ns")
        for body in (many, unposted, grouped):
            assert IndexedSource(store, db, info).count_groups(body, info["schema"]) is None


# --------------------------------------------------------------------------------------------------
# Words.


def test_a_phrase_reads_only_the_documents_with_its_words(store):
    rows = [{"id": i, "text": "red reef" if i % 20 == 0 else "blue tide"} for i in range(200)]
    rows += [{"id": 200 + i, "text": "reef and red"} for i in range(5)]
    write(store, "ns", {"schema": {"text": SCHEMA["text"]}, "upsert_rows": rows})
    phrase = ["text", "ContainsTokenSequence", "red reef"]
    bodies = [
        {"rank_by": ["id", "desc"], "limit": 3, "filters": phrase},
        {"rank_by": ["id", "desc"], "limit": 3, "filters": ["And", [["id", "Lt", 150], phrase]]},
        COUNT | {"filters": phrase},
        COUNT | {"filters": ["And", [phrase, ["id", "Gt", 9]]]},
    ]
    compare(store, bodies)
    assert [paths(store, body) for body in bodies] == [
        (["candidates"], 15),
        (["candidates"], 8),
        (["candidates"], 15),
        (["candidates"], 14),
    ]
    attributes.CANDIDATE_FRACTION = 20
    compare(store, bodies)
    assert all(paths(store, body)[0] == ["scan"] for body in bodies)


def test_words_of_a_text_that_became_searchable_later(store):
    rows = [{"id": i, "text": "red reef" if i % 3 else "tide", "n": i} for i in range(60)]
    write(store, "ns", {"upsert_rows": rows})
    write(store, "ns", {"schema": {"text": SCHEMA["text"]}})
    write(store, "ns", {"upsert_rows": [{"id": 1, "text": "tide"}], "deletes": [2]})
    word = {"filters": ["text", "ContainsAllTokens", "reef"]}
    bodies = [COUNT | word, {"rank_by": ["n", "desc"], "limit": 5} | word]
    bodies += [COUNT | word | {"group_by": ["n"]} | {"aggregate_by": {"count": ["Count"]}}]
    compare(store, bodies)
    assert [paths(store, body)[0][0] for body in bodies] == [
        "count-index",
        "ordered-walk",
        "group-index",
    ]


def test_the_recipe_for_the_number_of_text_results(store):
    """BM25 returns exactly the documents that ContainsAnyToken matches."""
    seed(store)
    queries = ["red", "red reef", "the corals", "", "tide tide", "nothing", "ab red coral"]
    with store.transaction() as db:
        info = store.info(db, "ns")
        for query, expr in itertools.product(queries, FILTERS[:5]):
            ranking = {"rank_by": ["text", "BM25", query], "limit": 1000, "filters": expr}
            total = COUNT | {"filters": ["And", [expr, ["text", "ContainsAnyToken", query]]]}
            source = IndexedSource(store, db, info)
            both, _ = search(source, {"queries": [ranking, total]}, info["schema"], info["metric"])
            ranked, counted = both["results"]
            assert counted["aggregations"]["n"] == len(ranked["rows"]), (query, expr)


# --------------------------------------------------------------------------------------------------
# What a predicate promises to the paths above.


def test_the_engine_drops_no_document_that_an_exact_predicate_chose(store, driver):
    seed(store)
    with store.transaction() as db:
        info = store.info(db, "ns")
        for expr, field in itertools.product(FILTERS, ("n", "id")):
            source = IndexedSource(store, db, info)
            part = {"rank_by": [field, "asc"], "limit": 40, "filters": expr}
            rows, _ = source.select(part, info["schema"], info["metric"])
            assert predicate.compile(source, expr, info["schema"]).residual is None
            assert all(map(compile_filter(expr, info["schema"]), rows)), expr


def test_another_condition_never_makes_a_request_read_more(store, driver):
    """Among conditions that the index answers and that leave more than a few candidates."""
    seed(store)
    exact = [expr for expr in FILTERS if expr[0] != "And"]
    parts = [{"rank_by": ["n", "desc"], "limit": 10}, {"rank_by": [["n", "asc"], ["u", "asc"]]}]
    parts[1]["limit"] = 10
    parts += [COUNT, {"aggregate_by": {"d": ["CountDistinct", "n"]}}]
    for part in parts:
        for one, two in itertools.permutations(exact, 2):
            alone = paths(store, part | {"filters": ["And", [one]]})[1]
            assert paths(store, part | {"filters": ["And", [one, two]]})[1] <= alone, (part, one, two)


STATEMENTS = [
    ({"rank_by": ["n", "desc"], "limit": 3}, "SEARCH ordered"),
    ({"rank_by": [["n", "desc"], ["u", "asc"]], "limit": 3}, "SEARCH entry"),
    (COUNT | {"group_by": ["cat"]}, "SEARCH v0"),
    (COUNT | {"group_by": ["cat"], "aggregate_by": {"d": ["CountDistinct", "n"]}}, "SEARCH v0"),
]


@pytest.mark.parametrize(("body", "scanned"), STATEMENTS)
def test_statements_follow_the_order_of_the_entries(store, monkeypatch, body, scanned):
    """Otherwise SQLite sorts every entry before the first one is returned."""
    monkeypatch.setattr(walk, "SELECTIVE", 10**6)
    seed(store)
    statements = []
    with store.transaction() as db:
        info = store.info(db, "ns")
        db.set_trace_callback(statements.append)
        source = IndexedSource(store, db, info)
        search(source, body | {"filters": FILTERS[1]}, info["schema"], info["metric"])
        db.set_trace_callback(None)
        # A trace shows values in place of parameters, which changes nothing in the plan's order.
        plans = [
            json.dumps([row["detail"] for row in db.execute(f"EXPLAIN QUERY PLAN {statement}")])
            for statement in statements
            if statement.lstrip().startswith("SELECT") and "leaf" in statement
        ]
    walked = [plan for plan in plans if f"{scanned} USING" in plan]
    assert walked, plans
    for plan in walked:
        assert f"{scanned} USING PRIMARY KEY (name=? AND field=?)" in plan
        assert "TEMP B-TREE FOR GROUP BY" not in plan and "TEMP B-TREE FOR ORDER BY" not in plan
