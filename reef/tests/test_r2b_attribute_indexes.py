"""Ranges of texts and arrays, float equality and glob prefixes from the index equal the scan."""

import json
import random
from uuid import UUID

import pytest
from conftest import add_doubled_postings, settle, verified, write

from reef import attributes, builder, index, ordered
from reef import source as source_module
from reef.config import index_settings
from reef.filters import compile_filter
from reef.index_meta import NUMERIC_FORMAT
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store

LIMIT = attributes.MAX_POSTING_BYTES
TEXTS = [
    *(
        "",
        " ",
        "a",
        "A",
        "ab",
        "ab ",
        'ab"',
        "ab!",
        "abc",
        "ABC",
        "aBd",
        "ab\\c",
        "ab\x00",
        "ab\x01c",
        "b",
    ),
    *(
        "turbo",
        "Turbo",
        "TURBO-1",
        "turbo-12",
        "turbp",
        "kelp",
        "Kelp",
        "\u212aelp",
        "\u212a",
        "ς",
        "Σ",
        "σ",
    ),
    *("ſ", "s", "S", "İ", "i", "\ud7ff", "\ue000", "a\ud7ff", "a\ue000", "\uffff", "𝄞", "\U0010ffff"),
    *(
        "\U0010ffff\U0010ffff",
        "x" * (LIMIT - 1),
        "x" * LIMIT,
        "x" * (LIMIT + 1),
        "x" * 900,
        "x" * 899 + "y",
    ),
    *(
        "x" * (LIMIT - 1) + "é",
        "x" * (LIMIT - 2) + "𝄞z",
        "x" * (LIMIT - 2) + "𝄞y",
        "é" * 200,
        "é" * 199 + "z",
    ),
]
FLOATS = [0.0, -0.0, 5e-324, -5e-324, 0.1, 0.30000000000000004, 0.3, 1.5, -2.5, 2.0**53, 1e16]
FLOATS += [1.7976931348623157e308, -1.7976931348623157e308, 3, 0, 2**53 + 1, 10**300]
VALUES = {
    "string": TEXTS,
    "uuid": [str(UUID(int=i * 0x0123456789ABCDEF0123456789)) for i in range(9)],
    "float": FLOATS,
    "int": [0, 1, -1, 7, 2**53 + 1, -(2**63), 2**63 - 1],
    "uint": [0, 1, 9, 10, 2**63 - 1, 2**63, 2**64 - 1],
    "bool": [True, False],
    "datetime": [
        "2024-01-31",
        "2024-01-31T23:59:59.123Z",
        "0001-01-01",
        "9999-12-31T23:59:59Z",
        "1970-01-01",
    ],
}
OPERANDS = VALUES | {
    "uuid": [
        *VALUES["uuid"],
        VALUES["uuid"][3].upper(),
        "{" + VALUES["uuid"][5] + "}",
        str(UUID(int=77)),
    ],
    "datetime": [*VALUES["datetime"], 0, -1, 10**30, -(10**30)],
}
SCALARS = {"s": "string", "t": "string", "g": "uuid", "f": "float", "d": "datetime", "n": "int"}
ARRAYS = {f"{kind}s": f"[]{kind}" for kind in VALUES}
KINDS = SCALARS | ARRAYS
RANGES = ("Lt", "Lte", "Gt", "Gte")
PATTERNS = [
    "a*",
    "ab*",
    "ab?",
    "ab?c*",
    "abc",
    "turbo*",
    "Turbo*",
    "turbo-[0-9]*",
    "k*",
    "K*p",
    "\u212a*",
    "σ*",
]
PATTERNS += [
    "ς",
    "s*",
    "ſ*",
    "i*",
    "İ*",
    "\ud7ff*",
    "\U0010ffff*",
    "a\\b*",
    "ab{c,d}",
    "x" * (LIMIT + 9) + "*",
]
PATTERNS += [
    "x" * 900,
    "x" * (LIMIT - 1) + "é*",
    "é" * 130 + "*",
    "ab\\\\*",
    "*b",
    "?",
    "",
    "ab\x00*",
    "ab]",
    "{a,b}*",
]


def texts(rng, name):
    """Pick a text; those of `t` begin alike, so that prefixes and long texts matter."""
    return (
        rng.choice(["ab", "Ab", "x" * LIMIT]) + rng.choice(TEXTS) if name == "t" else rng.choice(TEXTS)
    )


def document(rng, key):
    row = {}
    for name, kind in KINDS.items():
        if kind == "string":
            row[name] = texts(rng, name)
        elif kind.startswith("[]"):
            row[name] = rng.choices(VALUES[kind[2:]], k=rng.randrange(5))
        else:
            row[name] = rng.choice(VALUES[kind])
    row = {name: None if rng.random() < 0.08 else value for name, value in row.items()}
    row = {name: value for name, value in row.items() if rng.random() > 0.08}
    return {"id": key, "full": rng.randrange(20), "vec": [rng.random(), 1.0]} | row


def identifiers(rng, kind):
    if kind == "string":
        found = [text for text in TEXTS if text and len(text.encode()) <= 64]
        return found + [f"k{i}" for i in range(200)]
    return [str(UUID(int=rng.getrandbits(128))) if kind == "uuid" else i * 7 for i in range(200)]


def seed(store, rng, kind="uint"):
    keys = identifiers(rng, kind)
    schema = {"id": kind, "full": "int", "vec": {"type": "[2]f32", "ann": True}, **KINDS}
    rows = [document(rng, key) for key in keys]
    write(store, "ns", {"schema": schema, "distance_metric": "cosine_distance", "upsert_rows": rows})
    changed = rng.sample(keys, 40)
    write(store, "ns", {"upsert_rows": [document(rng, key) for key in changed[:20]]})
    patches = [{"id": key, "t": texts(rng, "t"), "floats": [-0.0, 0.0, 1], "s": None} for key in changed]
    write(store, "ns", {"patch_rows": patches[20:35]})
    write(store, "ns", {"deletes": changed[35:]})
    return keys


def text_range(rng, keys):
    name, value = rng.choice([("s", None), ("t", None), ("g", None), ("id", rng.choice(keys))])
    if name != "id":
        value = texts(rng, name) if name == "t" else rng.choice(OPERANDS[KINDS[name]])
    return [name, rng.choice(RANGES), value]


def float_equality(rng, keys):
    name = rng.choice(["f", "f", "d", "floats", "datetimes"])
    values = OPERANDS[KINDS[name].removeprefix("[]")]
    if name in ARRAYS:
        op = rng.choice(["Contains", "ContainsAny", "NotContains", "NotContainsAny", "In", "NotIn"])
    else:
        op = rng.choice(["Eq", "NotEq", "In", "NotIn"])
    if op.endswith(("Eq", "Contains")):
        return [name, op, None if rng.random() < 0.1 else rng.choice(values)]
    return [
        name,
        op,
        [None if rng.random() < 0.1 else rng.choice(values) for _ in range(rng.randrange(5))],
    ]


def array_range(rng, keys):
    name = rng.choice([*ARRAYS])
    operand = rng.choice(OPERANDS[ARRAYS[name][2:]])
    return [name, "Any" + rng.choice(RANGES), None if rng.random() < 0.05 else operand]


def pattern(rng, keys):
    name = rng.choice(["s", "t", "strings"])
    return [name, rng.choice(["Glob", "Glob", "IGlob", "NotGlob", "NotIGlob"]), rng.choice(PATTERNS)]


ITEMS = {
    "text-ranges": text_range,
    "float-equality": float_equality,
    "array-ranges": array_range,
    "glob-prefix": pattern,
}


def make_filter(rng, leaf, keys, depth=0):
    """Return a filter whose conditions are mostly of one item, some of them on the same attribute."""
    roll = rng.random()
    if depth < 3 and roll < 0.4:
        children = [make_filter(rng, leaf, keys, depth + 1) for _ in range(rng.choice([1, 2, 2, 3]))]
        return [rng.choice(["And", "And", "Or"]), children]
    if depth < 3 and roll < 0.47:
        return ["Not", make_filter(rng, leaf, keys, depth + 1)]
    if roll < 0.55:
        return rng.choice(
            [["n", "Gt", 0], ["s", "Eq", "ab"], ["full", "In", [1, 2, 3]], ["n", "Eq", None]]
        )
    return (rng.choice([*ITEMS.values()]) if roll < 0.6 else leaf)(rng, keys)


def request(rng, expr):
    """Return a query for rows in some order, a vector search, a count, groups or other aggregations."""
    sorts = [
        ["full", "asc"],
        ["f", "desc"],
        ["id", "asc"],
        ["id", "desc"],
        [["d", "asc"], ["n", "desc"]],
    ]
    body = rng.choice(
        [
            *({"rank_by": sort, "limit": rng.choice([1, 5, 1000])} for sort in rng.sample(sorts, 3)),
            {"rank_by": ["vec", "kNN", [0.3, 1.0]], "limit": 7},
            {"aggregate_by": {"n": ["Count"]}},
            {"aggregate_by": {"n": ["Count"], "d": ["CountDistinct", "t"], "e": ["CountDistinct", "f"]}},
            {"aggregate_by": {"n": ["Count"], "s": ["Sum", "f"]}, "group_by": ["full"], "limit": 50},
            {"aggregate_by": {"n": ["Count"]}, "group_by": ["g"], "limit": 50},
        ]
    )
    if "rank_by" in body and rng.random() < 0.5:
        body = body | {"include_attributes": True}
    return body | {"filters": expr}


def outcome(source, body, info):
    try:
        return json.dumps(search(source, body, info["schema"], info["metric"])[0])
    except ValueError as error:
        return type(error), str(error)


def compare(store, bodies):
    """Check that each answer is the scan's, down to its order, and count the plans."""
    paths = {}
    with store.transaction() as db:
        info = store.info(db, "ns")
        rows = [row for row, _ in store.scan(db, "ns")]
        for body in bodies:
            source = IndexedSource(store, db, info)
            assert outcome(source, body, info) == outcome(ListSource(rows), body, info), body
            for record in source.plans:
                paths[record.path] = paths.get(record.path, 0) + 1
    return paths


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "x.db")


@pytest.mark.parametrize("kind", ["uint", "string", "uuid"])
@pytest.mark.parametrize("item", ITEMS)
def test_random_filters_answer_as_the_scan_does(store, monkeypatch, item, kind):
    monkeypatch.setattr(source_module, "WALKED_PER_READ", 10**9)
    rng = random.Random(f"{item}/{kind}")
    keys = seed(store, rng, kind)
    assert verified(store, "ns") == []
    bodies = [request(rng, make_filter(rng, ITEMS[item], keys)) for _ in range(350)]
    compare(store, bodies)
    monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", 1)
    indexed = compare(store, bodies)
    monkeypatch.setattr(index_settings, "disabled", frozenset({item}))
    assert indexed.get("scan", 0) < compare(store, bodies)["scan"]


@pytest.mark.parametrize("item", ITEMS)
def test_every_condition_alone_answers_as_the_scan_does(store, monkeypatch, item):
    """Check each operator with each operand, read as rows and counted."""
    monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", 1)
    rng = random.Random(item)
    keys = seed(store, rng, "string")
    leaves = {json.dumps(ITEMS[item](rng, keys)) for _ in range(900)}
    bodies = [
        body | {"filters": json.loads(leaf)}
        for leaf in sorted(leaves)
        for body in ({"rank_by": ["id", "desc"], "limit": 1000}, {"aggregate_by": {"n": ["Count"]}})
    ]
    compare(store, bodies)


def big_rows():
    return [
        {
            "id": i,
            "s": f"{'turbo' if i % 100 == 0 else 'reef'}-{i:04}",
            "g": str(UUID(int=i << 100)),
            "f": i / 2,
            "ints": [i, i + 1],
            "n": i,
        }
        for i in range(2000)
    ]


PLANNED = {
    "text-ranges": [["s", "Gte", "turbo-1900"], ["g", "Lt", str(UUID(int=3 << 100))]],
    "float-equality": [["f", "Eq", 7.5], ["f", "In", [1, 2.5]]],
    "array-ranges": [["ints", "AnyGt", 1990], ["ints", "AnyLte", 5]],
    "glob-prefix": [["s", "Glob", "turbo-1?0*"], ["s", "IGlob", "TURBO-1?0*"]],
}


@pytest.mark.parametrize("item", ITEMS)
def test_the_plan_header_shows_the_index(client, monkeypatch, item):
    schema = {"s": "string", "g": "uuid", "f": "float", "ints": "[]int", "n": "int"}
    url = "/v2/namespaces/ns"
    assert client.post(url, json={"schema": schema, "upsert_rows": big_rows()}).is_success
    settle(client)

    def ask(body):
        answer = client.post(f"{url}/query", json=body)
        assert answer.status_code == 200, answer.text
        found = answer.json()
        return answer.headers["x-reef-plan"], found.get("rows") or found.get("aggregations")

    for expr in PLANNED[item]:
        rows = {"rank_by": ["n", "desc"], "limit": 100, "filters": expr}
        count = {"aggregate_by": {"n": ["Count"]}, "filters": expr}
        for body in rows, count:
            plan, found = ask(body)
            assert plan == ("candidates" if item == "glob-prefix" else plan) != "scan", body
            explained = client.post(f"{url}/explain_query", json=body).json()["plan_text"]
            assert explained.startswith(plan + " ")
            with monkeypatch.context() as patch:
                patch.setattr(index_settings, "disabled", frozenset({item}))
                switched_off = ask(body)
                assert switched_off[0] == "scan" or "aggregate_by" in body
            with monkeypatch.context() as patch:
                patch.setenv("REEF_INDEX", "0")
                scanned = ask(body)
            assert found and scanned == ("scan", found) and switched_off[1] == found


@pytest.mark.parametrize("limit", [1, 2, 3, 5, 8, 256])
def test_a_cut_text_compares_like_the_whole_one(monkeypatch, limit):
    monkeypatch.setattr(attributes, "MAX_POSTING_BYTES", limit)
    rng = random.Random(limit)
    texts = [
        *TEXTS,
        *("".join(rng.choices("ab\x00é\ud7ff\ue000𝄞", k=rng.randrange(9))) for _ in range(300)),
    ]
    operands = [text for text in texts if ordered.fits(text)]
    assert len(operands) > 3
    for text in texts:
        cut = ordered.sortable(text, "string").encode()
        assert len(cut) <= limit + 4
        for operand in operands:
            other = operand.encode()
            assert (cut < other, cut == other) == (text < operand, text == operand), (text, operand)
            assert cut.startswith(other) == text.startswith(operand), (text, operand)


@pytest.mark.parametrize("op", ["Glob", "IGlob"])
def test_the_spans_of_a_pattern_have_every_match(op):
    """Check patterns made of literal characters, wildcards, classes, groups and escapes."""
    rng = random.Random(op)
    schema = {"s": "string"}
    parts = [
        "a",
        "A",
        "k",
        "\u212a",
        "σ",
        "ς",
        "Σ",
        "*",
        "?",
        "[ak]",
        "{a,Ab}",
        "\\*",
        "\\a",
        "**/",
        "/",
        "-",
    ]
    matched = 0
    for _ in range(4000):
        expr = ["s", op, "".join(rng.choices(parts, k=rng.randrange(1, 6)))]
        test = compile_filter(expr, schema)
        spans = ordered.glob_spans(expr, schema.get)
        if spans is None:
            continue
        for _ in range(40):
            text = "".join(rng.choices("aAkKσςΣ\u212a*/-", k=rng.randrange(1, 6)))
            if test({"s": text}):
                matched += 1
                within = [
                    all(text >= bound if way == ">=" else text < bound for way, bound in one.conditions)
                    for one in spans
                ]
                assert any(within), (expr, text)
    assert matched > 300


def test_an_iglob_of_many_cases_reads_a_bounded_number_of_prefixes():
    spans = ordered.glob_spans(["s", "IGlob", "abcdefghijkl*"], {"s": "string"}.get)
    assert len(spans) == ordered.MAX_CASES == len({one.conditions for one in spans})


def test_conditions_on_an_array_are_not_joined(store):
    """Check that different elements of one array may satisfy two comparisons."""
    rows = [{"id": 1, "ints": [1, 9]}, {"id": 2, "ints": [5]}, {"id": 3, "ints": []}, {"id": 4}]
    write(store, "ns", {"schema": {"ints": "[]int"}, "upsert_rows": rows})
    both = ["And", [["ints", "AnyLt", 3], ["ints", "AnyGt", 7]]]
    with store.transaction() as db:
        reader = ordered.Reader(db, "ns", store.info(db, "ns")["schema"], 4)
        spans, others = reader.spans(both[1])
        assert len(spans) == 2 and others == [] and reader.single(both) is None
        assert reader.count(ordered.Span("ints", ((">", 0),), array=True)) == 2
    compare(store, [{"aggregate_by": {"n": ["Count"]}, "filters": both}])


def test_long_lists_of_floats_are_left_to_the_scan(store):
    write(store, "ns", {"upsert_rows": [{"id": i, "f": i + 0.5} for i in range(50)]})
    many = [i / 2 for i in range(ordered.MAX_OPERANDS + 1)]
    assert ordered.span(["f", "In", many], {"f": "float"}.get) is None
    assert ordered.span(["f", "In", many[1:]], {"f": "float"}.get) is not None
    halves = ["And", [["f", "In", many[1:]], ["f", "In", many[1:]]]]
    compare(
        store, [{"aggregate_by": {"n": ["Count"]}, "filters": expr} for expr in (halves, halves[1][0])]
    )


def as_format_6(store):
    """Turn an index into what a release wrote whose ordered index had numbers and datetimes only."""
    with store.transaction(write=True) as db:
        add_doubled_postings(store, db, "ns")
        kept = ordered.sorted_fields(store.info(db, "ns")["schema"])
        marks = ",".join("?" for _ in kept)
        removed = db.execute(f"DELETE FROM ordered WHERE field NOT IN ({marks})", (*kept,)).rowcount
        db.execute("UPDATE index_meta SET version=?", (NUMERIC_FORMAT,))
    assert removed > 100


@pytest.mark.parametrize("in_steps", [False, True])
def test_a_format_6_index_stays_in_use_until_it_is_upgraded(store, monkeypatch, in_steps):
    monkeypatch.setattr(index_settings, "drain_pause", 0)
    monkeypatch.setattr(builder, "GROUP_ROWS", 20 if in_steps else 1000)
    monkeypatch.setattr(index, "rebuild", lambda *args: pytest.fail("rebuilt"))
    rng = random.Random(6)
    keys = seed(store, rng)
    as_format_6(store)
    write(
        store, "ns", {"upsert_rows": [document(rng, key) for key in keys[:30]], "deletes": keys[30:35]}
    )
    assert verified(store, "ns") == []
    bodies = [request(rng, make_filter(rng, leaf, keys)) for leaf in ITEMS.values() for _ in range(60)]
    count = {"aggregate_by": {"n": ["Count"]}, "filters": ["n", "Gt", 0]}
    sort = {"rank_by": ["full", "asc"], "limit": 5}
    assert compare(store, [count, sort]) == {"count-index": 1, "ordered-walk": 1}
    text = {"rank_by": ["full", "asc"], "limit": 5, "filters": ["s", "Lt", "ab"]}
    before = compare(store, bodies)["scan"]
    assert compare(store, [text]) == {"scan": 1}
    index.backfill(store)
    assert verified(store, "ns") == []
    with store.transaction() as db:
        assert index.valid(db, store.info(db, "ns"))
    assert compare(store, bodies)["scan"] < before
    assert compare(store, [text]) == {"ordered-walk": 1}


def test_a_set_that_an_older_release_left_unfinished_begins_again(store, monkeypatch):
    """Check that the upgrade does not keep the part of a new filter index that lacks texts."""
    monkeypatch.setattr(index_settings, "drain_pause", 0)
    rng = random.Random(7)
    seed(store, rng)
    write(store, "ns", {"schema": {"s": {"type": "string", "filterable": False}}})
    write(store, "ns", {"schema": {"s": {"type": "string", "filterable": True}}})
    as_format_6(store)
    with store.transaction(write=True) as db:
        builder._record(db, "ns", "filters", "s", "s", "building")
        db.execute("UPDATE field_sets SET cursor='35'")
        db.execute("DELETE FROM attrs WHERE field='s' AND key>'35'")
        described = index.signature(store.info(db, "ns")["schema"], "cosine_distance")
        db.execute("UPDATE index_meta SET signature=?", (described,))
    index.backfill(store)
    builder.run_sets(store, "ns")
    with store.transaction() as db:
        assert not builder.unfinished_sets(db, "ns")
    assert verified(store, "ns") == []
    text = {"rank_by": ["full", "asc"], "limit": 5, "filters": ["s", "Gt", "ab"]}
    assert compare(store, [text]) == {"ordered-walk": 1}
