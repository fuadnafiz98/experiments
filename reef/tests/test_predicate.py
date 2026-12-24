"""The SQL form of a filter selects exactly the documents that the engine's filter accepts.

REEF_DIFF_QUERIES times ten filters are generated over the worlds of tests/differential.py.
"""

import base64
import json
import os
import random
from collections import Counter

import pytest
from conftest import write

from reef import attributes, bulk, ordered, predicate
from reef.config import index_settings
from reef.filters import compile_filter
from reef.source import IndexedSource
from reef.store import Plan, Store
from tests import differential

SEED = int(os.getenv("REEF_DIFF_SEED", "1"))
FILTERS = 10 * int(os.getenv("REEF_DIFF_QUERIES", "300"))
FILTERS_PER_WORLD = 100
PERMISSIONS = {"channel": "string", "author": "string", "when": "datetime", "people": "[]string"}


def selected(db, name, found):
    """The keys that `members` selects, after checking that `probe` accepts exactly those."""
    members, params = found.members()
    keys = [row[0] for row in db.execute(members, params)]
    assert len(keys) == len(set(keys)), "a key selected twice"
    test, params = found.probe("docs.key")
    probed = db.execute(f"SELECT key FROM docs WHERE name=? AND {test}", (name, *params))
    assert {row[0] for row in probed} == set(keys), "the two forms differ"
    return set(keys)


def agree(source, rows, expr, schema):
    """Compile a filter and compare it with the engine; 'invalid', 'refused', 'exact' or 'residual'."""
    try:
        accepts = compile_filter(expr, schema, allow_ref_new=False)
    except ValueError as error:
        with pytest.raises(type(error)) as raised:
            predicate.compile(source, expr, schema)
        assert str(raised.value) == str(error)
        return "invalid"
    if source.covered and source._exact_matches(expr, schema) is None:
        # A source declines a filter before reading postings only where no key is lost by it.
        assert not attributes.matching_keys(source, expr, schema, source.ranges)
    if (found := predicate.compile(source, expr, schema)) is None:
        return "refused"
    keys = selected(source.db, source.name, found)
    matches = {str(row["id"]) for row in rows if accepts(row)}
    if found.estimate <= index_settings.filter_budget:
        assert len(keys) <= found.estimate, "more members than the most selective condition matches"
    if found.residual is None:
        assert keys == matches
        return "exact"
    assert keys >= matches
    passes = compile_filter(found.residual, schema, allow_ref_new=False)
    assert {str(row["id"]) for row in rows if str(row["id"]) in keys and passes(row)} == matches
    return "residual"


@pytest.fixture(scope="module")
def harness(tmp_path_factory):
    path = tmp_path_factory.mktemp("predicate")
    keys = path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    with differential.environment(REEF_KEYS_FILE=str(keys)):
        shared = differential.Harness(path, SEED)
        yield shared
        shared.close()


@pytest.mark.parametrize("profile", differential.PROFILES)
def test_generated_filters_select_what_the_engine_accepts(harness, profile):
    outcomes = Counter()
    worlds = max(1, FILTERS // 2 // FILTERS_PER_WORLD)
    for number in range(worlds):
        world = harness.run(harness.world(profile, number))
        rng = random.Random(f"{SEED}/{profile}/predicate/{number}")
        with differential.replaced(harness.memory, *world.thresholds), harness.store.transaction() as db:
            sources = {}
            for name in world.names:
                source = IndexedSource(harness.store, db, harness.store.info(db, name))
                sources[name] = source, list(harness.store.documents(db, name))
            for index in range(FILTERS_PER_WORLD):
                name = world.pick(rng)
                expr = json.loads(json.dumps(differential.make_filter(rng, world, words=0.3)))
                source, rows = sources[name]
                try:
                    outcome = agree(source, rows, expr, source.info["schema"])
                except AssertionError as error:
                    place = f"seed={SEED} profile={profile} world={number} index={index} {name}"
                    raise AssertionError(f"{place}: {json.dumps(expr)}") from error
                assert name != world.sealed or outcome in ("invalid", "refused")
                outcomes[outcome] += 1
    print(profile, dict(outcomes))
    assert outcomes["exact"] > outcomes.total() * (0.4 if profile == "default" else 0.2), outcomes
    assert outcomes["residual"], outcomes


# --------------------------------------------------------------------------------------------------
# Chosen values.

LIMIT = attributes.MAX_POSTING_BYTES - 2  # The quotes of the encoded value count.
TEXT = {"type": "string", "full_text_search": {"tokenizer": "whitespace", "case_sensitive": True}}
SCHEMA = {
    "id": "string",
    "s": "string",
    "tags": "[]string",
    "big": "uint",
    "n": "int",
    "f": "float",
    "b": "bool",
    "at": "datetime",
    "g": "uuid",
    "plain": {"type": "string", "filterable": False},
    "text": TEXT,
    "words": {"type": "[]string", "full_text_search": {"tokenizer": "pre_tokenized_array"}},
    "globbed": {"type": "string", "glob": True, "regex": True},
}
UUID = "00000000-0000-0000-0000-00000000000a"
ROWS = [
    {"id": "a", "s": "x" * LIMIT, "tags": ["p", "q"], "big": 2**63, "n": 1, "f": 0.0, "b": True},
    {"id": "b", "s": "x" * (LIMIT + 1), "tags": [], "big": 2**63 - 1, "n": -1, "f": -0.0, "b": False},
    {"id": "nul\0", "s": "w", "tags": ["x" * 300], "big": 2**64 - 1, "f": 0.30000000000000004},
    {"id": "nul", "s": "", "at": "1970-01-01T00:00:01Z", "g": UUID, "text": "red coral red"},
    {"id": "c", "at": "1969-12-31T23:59:59.999Z", "text": "coral red", "words": ["a\ud7ffz", "a"]},
    {"id": "d", "text": "corals", "words": ["a\ue000", "", "\U0010ffff\U0010ffffz"], "globbed": "ab"},
    {"id": "e", "text": "", "words": [], "n": 5, "globbed": None},
    {"id": "f", "s": None, "text": "a\ud7ff b", "words": ["a\U0010ffff", "b"], "n": 5},
]


@pytest.fixture
def source(tmp_path):
    """The rows in a namespace, beside one with the same keys and other values."""
    store = Store(tmp_path / "predicate.db")
    write(store, "main", {"schema": SCHEMA, "upsert_rows": ROWS})
    other = [{"id": row["id"], "s": "w", "tags": ["p"], "n": 1, "text": "red coral"} for row in ROWS]
    write(store, "other", {"schema": SCHEMA, "upsert_rows": other})
    with store.transaction() as db:
        yield IndexedSource(store, db, store.info(db, "main"))


def prefix(field, op, query):
    return [field, op, query, {"last_as_prefix": True}]


EXACT = [
    ["s", "Eq", "x" * LIMIT],
    ["s", "NotEq", "w"],
    ["s", "In", ["w", "", "w"]],
    ["s", "In", []],
    ["s", "NotIn", []],
    ["tags", "ContainsAny", []],
    ["tags", "NotContainsAny", []],
    ["tags", "Contains", "p"],
    ["tags", "ContainsAny", ["p", "q"]],
    ["tags", "In", ["p", "q"]],
    ["tags", "NotContains", "p"],
    ["nope", "In", []],
    ["big", "Eq", 2**63],
    ["big", "Gt", 2**63 - 1],
    ["big", "Lt", 2**63],
    ["n", "Lt", 5],
    ["n", "Lte", -1],
    ["n", "Eq", None],
    ["n", "NotEq", None],
    ["b", "Eq", True],
    ["b", "Eq", None],
    ["g", "Eq", UUID.upper()],
    ["g", "Eq", None],
    ["f", "Gte", 0.0],
    ["f", "Lt", -0.0],
    ["f", "Gt", 0.3],
    ["at", "Gte", 1000],
    ["at", "Lt", 0],
    ["at", "Gt", -(2**70)],
    ["at", "Gt", "1969-12-31T23:59:59.998Z"],
    ["id", "In", ["nul\0", "c"]],
    ["id", "Eq", "nul"],
    ["And", []],
    ["Or", []],
    ["Not", ["And", []]],
    ["Not", ["Or", []]],
    ["And", [["Or", []], ["n", "Eq", 1]]],
    ["And", [["n", "Gt", -5], ["n", "Lt", 5], ["n", "NotEq", 1]]],
    ["Or", [["And", [["n", "Gt", 1], ["n", "Lte", 5]]], ["Not", ["s", "Eq", "w"]]]],
    ["text", "ContainsAllTokens", "red coral"],
    ["text", "ContainsAllTokens", "red red"],
    ["text", "ContainsAnyToken", "coral corals"],
    ["text", "ContainsAllTokens", ""],
    ["text", "ContainsAnyToken", " "],
    ["Not", ["text", "ContainsAllTokens", ""]],
    ["Not", ["text", "ContainsAllTokens", "red"]],
    prefix("text", "ContainsAllTokens", "red cor"),
    prefix("text", "ContainsAnyToken", "red cor"),
    prefix("text", "ContainsAnyToken", "cor"),
    ["Not", prefix("text", "ContainsAllTokens", "cor")],
    prefix("words", "ContainsAllTokens", ["a\ud7ff"]),
    prefix("words", "ContainsAllTokens", ["a\U0010ffff"]),
    prefix("words", "ContainsAllTokens", ["\U0010ffff"]),
    prefix("words", "ContainsAllTokens", [""]),
    prefix("words", "ContainsAnyToken", ["b", "a"]),
]
RESIDUAL = [
    (["text", "ContainsTokenSequence", "red coral"], 1),
    (["And", [["n", "Eq", 5], ["globbed", "Glob", "a*"]]], 1),
    (["And", [["n", "Eq", 5], ["s", "Eq", "x" * (LIMIT + 1)], ["tags", "Eq", ["p"]]]], 2),
    (["And", [["n", "Eq", 5], ["s", "Eq", None], ["s", "In", ["w", None]]]], 2),
    (["And", [["n", "Eq", 5], ["Not", ["text", "ContainsTokenSequence", "red coral"]]]], 1),
    (["And", [["n", "Eq", 5], ["f", "Eq", 0.0], ["at", "Eq", None], ["n", "Lt", None]]], 3),
    (["And", [["n", "Eq", 5], ["nope", "Eq", 1]]], 1),
]
REFUSED = [
    ["globbed", "Glob", "a*"],
    ["Not", ["globbed", "Regex", "a"]],
    ["Or", [["n", "Eq", 5], ["globbed", "Glob", "a*"]]],
    ["And", [["globbed", "Glob", "a*"], ["s", "Eq", None]]],
    ["tags", "Gt", ["a", None]],
    ["And", [["n", "Eq", 5], ["tags", "Gt", ["a", None]]]],
    ["And", [["n", "NotEq", i] for i in range(predicate.MAX_NODES + 1)]],
    ["text", "ContainsAllTokens", " ".join(map(str, range(predicate.MAX_NODES + 1)))],
    ["n", "In", list(range(predicate.MAX_PARAMETERS))],
]


def outcome(source, expr):
    rows = list(source.store.documents(source.db, source.name))
    return agree(source, rows, expr, source.info["schema"])


@pytest.mark.parametrize("expr", EXACT, ids=json.dumps)
def test_a_filter_the_index_answers_exactly(source, expr):
    assert outcome(source, expr) == "exact"


@pytest.mark.parametrize(("expr", "left"), RESIDUAL, ids=json.dumps)
def test_other_conditions_stay_in_the_residual(source, expr, left):
    assert outcome(source, expr) == "residual"
    op, conditions = predicate.compile(source, expr, SCHEMA).residual
    assert (op, len(conditions)) == ("And", left)


@pytest.mark.parametrize("expr", REFUSED, ids=lambda expr: json.dumps(expr)[:60])
def test_a_filter_the_index_cannot_bound_is_refused(source, expr):
    assert outcome(source, expr) == "refused"


def test_an_unsortable_entry_keeps_ranges_of_its_attribute_in_the_residual(tmp_path):
    store = Store(tmp_path / "unsortable.db")
    write(store, "main", {"schema": SCHEMA, "upsert_rows": ROWS})
    with store.transaction(write=True) as db:
        info = store.info(db, "main")
        layout, row = (info["schema"], info["metric"]), {"id": "b", "n": 5, "f": -12345}
        values = (layout, *layout, {"b": row}, [], {}, True)
        # Attributes added to the plan of a write later on mean nothing special here.
        store._persist(db, "main", {}, Plan(*values, *[None] * (len(Plan._fields) - len(values))))
        unsortable = "SELECT count(*) FROM ordered WHERE field='f' AND value=?"
        assert db.execute(unsortable, (ordered.UNSORTABLE,)).fetchone()[0] == 1
        source = IndexedSource(store, db, info)
        assert outcome(source, ["f", "Lt", 0]) == "refused"
        assert outcome(source, ["And", [["n", "Eq", 5], ["f", "Lt", 0]]]) == "residual"
        assert outcome(source, ["n", "Lt", 6]) == "exact"


def test_the_largest_filters_are_within_the_limits_of_sqlite(source):
    """The deepest and the longest filter that is compiled run; a little more is refused."""

    def nested(depth, negate):
        expr = ["n", "Eq", 5]
        for _ in range(depth):
            # The nested part comes last: then every level needs room on the stack of SQLite's parser.
            expr = ["Not", expr] if negate else [
                "Or", [["n", "Eq", -1], ["And", [["n", "NotEq", 7], expr]]]
            ]  # fmt: skip
        return expr

    assert outcome(source, nested(predicate.MAX_DEPTH // 2, False)) == "exact"
    assert outcome(source, nested(predicate.MAX_DEPTH, True)) == "exact"
    assert outcome(source, nested(predicate.MAX_DEPTH, False)) == "refused"
    assert outcome(source, nested(predicate.MAX_DEPTH + 1, True)) == "refused"
    most = predicate.MAX_NODES
    either = [["n", "Lt", i] for i in range((most - 1) // 2)]
    assert outcome(source, ["Or", either]) == "exact"
    assert outcome(source, ["Not", ["Or", [["n", "Eq", i] for i in range(most - 2)]]]) == "exact"
    assert outcome(source, ["text", "ContainsAllTokens", " ".join(map(str, range(most)))]) == "exact"
    assert outcome(source, ["n", "In", list(range(predicate.MAX_PARAMETERS - 10))]) == "exact"


def test_the_most_selective_condition_supplies_the_rows(source):
    expr = ["And", [["s", "NotEq", "q"], ["text", "ContainsAnyToken", "red corals"], ["b", "Eq", True]]]
    found = predicate.compile(source, expr, SCHEMA)
    assert found.estimate == 1
    assert found.members()[0].startswith(
        "SELECT found.key AS key FROM (SELECT leaf.key AS key FROM attrs"
    )
    many = index_settings.filter_budget + 1
    for expr in (["s", "NotEq", "q"], ["Or", [["b", "Eq", True]] * 2], ["n", "Lt", 5]):
        assert predicate.compile(source, expr, SCHEMA).estimate == many


def test_members_can_be_read_in_bulk(source, monkeypatch):
    monkeypatch.setattr(bulk, "PAGE", 2)
    expr = ["words", "ContainsAnyToken", ["a", "b", "a\ue000"]]
    members, params = predicate.compile(source, expr, SCHEMA).members()
    assert bulk.keys(source.db, f"({members}) WHERE 1", params) == ["c", "d", "f"]


# --------------------------------------------------------------------------------------------------
# Statements.

BY_KEY = "_keys (name=? AND key=? AND field=?"
PLANS = {
    "equal": (["s", "Eq", "w"], " AND value=?)"),
    "among": (["s", "In", ["w", "x"]], ")"),
    "any element": (["tags", "ContainsAny", ["p", "q"]], ")"),
    "null": (["n", "Eq", None], ")"),
    "above": (["n", "Gt", 1], " AND value>?)"),
    "below or missing": (["n", "Lt", 1], ""),
    "word": (["text", "ContainsAllTokens", "red"], " AND term=?)"),
    "any word": (["text", "ContainsAnyToken", "red coral"], " AND term=?)"),
    "prefix": (prefix("text", "ContainsAllTokens", "re"), " AND term>? AND term<?)"),
}


@pytest.mark.parametrize("form", PLANS)
def test_every_lookup_seeks_the_intended_index(source, form):
    """A lookup that reads all entries of a namespace, or of a key, would cost thousands of times more."""
    expr, end = PLANS[form]
    found = predicate.compile(source, expr, SCHEMA)

    def steps(sql, params):
        return [row[3] for row in source.db.execute(f"EXPLAIN QUERY PLAN {sql}", params)]

    test, params = found.probe("o.key")
    walk = f"SELECT o.key FROM ordered o WHERE o.name=? AND o.field=? AND {test} ORDER BY o.value DESC"
    seeks = [step for step in steps(walk, ["main", "n", *params]) if " leaf " in step]
    assert seeks and all(BY_KEY + end in step for step in seeks), seeks
    if form not in ("null", "below or missing"):
        reads = [step for step in steps(*found.members()) if " leaf " in step]
        assert len(reads) == 1 and "PRIMARY KEY (name=? AND field=? AND " in reads[0], reads


# --------------------------------------------------------------------------------------------------
# Permission filters.


def permission_filter(rng):
    """What an application adds to a search: the channels of the reader and a few choices of theirs.

    The choices are the filters of CHAT_SHAPES in benchmarks/read_perf/shapes.py and near relatives.
    """
    channels = [f"c{i}" for i in range(rng.randint(1, 40))]
    conditions = [["channel", "In", channels]]
    choices = [
        ["author", "Eq", "p1"],
        ["author", "NotIn", ["p2", "p3"]],
        ["when", "Gte", "2026-01-01T00:00:00Z"],
        ["when", "Lt", "2026-02-01T00:00:00Z"],
        ["people", "Contains", "p4"],
        ["Not", ["people", "ContainsAny", ["p5"]]],
        ["Or", [["author", "Eq", "p1"], ["people", "Contains", "p1"]]],
        ["text", "ContainsAllTokens", "harbor survey"],
        ["text", "ContainsAllTokens", "harb", {"last_as_prefix": True}],
        ["text", "ContainsTokenSequence", "relay mast"],
        ["text", "Fuzzy", "barometar", {"max_edit_distance": [{"min_query_chars": 6, "distance": 1}]}],
    ]
    return ["And", conditions + rng.sample(choices, rng.randint(0, 3))]


def test_most_permission_filters_have_no_residual(tmp_path):
    """Above a third with a residual, the design of the paths that use predicates would not hold."""
    store = Store(tmp_path / "permissions.db")
    schema = PERMISSIONS | {"text": {"type": "string", "full_text_search": True, "fuzzy": True}}
    write(store, "main", {"schema": schema, "upsert_rows": [{"id": 1, "channel": "c1"}]})
    rng = random.Random(SEED)
    with store.transaction() as db:
        source = IndexedSource(store, db, store.info(db, "main"))
        found = [
            predicate.compile(source, permission_filter(rng), source.info["schema"]) for _ in range(500)
        ]
    assert None not in found
    left = sum(item.residual is not None for item in found)
    print(f"{left} of {len(found)} have a residual")
    assert left <= len(found) / 3


def test_an_index_that_cannot_stand_in_for_the_documents_is_not_used(source, monkeypatch):
    expr = ["n", "Eq", 5]
    assert predicate.compile(source, expr, SCHEMA) is not None
    monkeypatch.setattr(source, "current", False)
    assert predicate.compile(source, expr, SCHEMA) is None
    with pytest.raises(ValueError):
        predicate.compile(source, ["plain", "Eq", "x"], SCHEMA)


def test_a_list_that_no_statement_holds_is_refused_before_it_is_encoded(tmp_path, monkeypatch):
    store, encoded = Store(tmp_path / "reef.sqlite"), []
    write(store, "n", {"upsert_rows": [{"id": 1, "n": 1}]})
    with store.transaction() as db:
        info = store.info(db, "n")
        source = IndexedSource(store, db, info)
        monkeypatch.setattr(attributes, "_value", lambda value: encoded.append(value) or str(value))
        many = list(range(predicate.MAX_PARAMETERS + 1))
        assert predicate.compile(source, ["n", "In", many], info["schema"]) is None
        assert encoded == []
        repeated = [1] * len(many)
        assert predicate.compile(source, ["n", "In", repeated], info["schema"]) is not None
