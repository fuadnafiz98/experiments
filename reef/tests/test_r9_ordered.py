"""Ranges, attribute sorts and counts answered from the index equal reading every document."""

import json
import random
import sqlite3

import pytest
from conftest import verified, write

from reef import attributes, index, index_meta, ordered
from reef import source as source_module
from reef.config import index_settings
from reef.filters import compile_filter
from reef.layout import Codec, read_layout
from reef.models import search
from reef.schema import _normalize_value
from reef.source import IndexedSource, ListSource
from reef.store import Store, encode

INT64 = 2**63
SCHEMA = {
    "n": "int",
    "u": "uint",
    "f": "float",
    "at": "datetime",
    "full": "int",
    "cat": "string",
    "long": "string",
    "flag": "bool",
    "tags": "[]string",
    "hidden": {"type": "int", "filterable": False},
    "vec": {"type": "[2]f32", "ann": True},
}
VALUES = {
    "n": [-INT64, -INT64 + 1, -1, 0, 1, 7, 2**53, 2**53 + 1, INT64 - 1],
    "u": [0, 1, 9, 10, 2**53 + 1, INT64 - 1, INT64, INT64 + 1, 10**19, 2**64 - 1],
    "f": [-1.7e308, -1.5, -5e-324, -0.0, 0.0, 5e-324, 0.1, 2.0, 2.0**53, 1e16, 1.7e308],
    "at": [
        "0001-01-01T00:00:00Z",
        "1969-12-31T23:59:59.999Z",
        "1970-01-01T00:00:00Z",
        "2024-02-29T00:00:00.001Z",
        "2024-02-29T05:30:00.0015+05:30",
        "2024-02-29",
        "9999-12-31T23:59:59.999999Z",
    ],
}
# Operands of another type than the attribute, or outside what it can hold.
FOREIGN = {
    "n": [None],
    "u": [None],
    "f": [None, 0, 2, 2**53 + 1, 10**16],
    "at": [None, 0, -1, 1709164800001, 10**30, -(10**30)],
}
RANGES = ("Lt", "Lte", "Gt", "Gte")
PATHS = ("_first_ordered", "_aggregate_rows", "count_matches", "count_values", "count_groups")
COUNT = {"aggregate_by": {"n": ["Count"]}}


def document(rng, key):
    """A document with many ties and boundary values, and nulls or missing attributes."""
    row = {name: rng.choice(values) for name, values in VALUES.items()}
    row |= {
        "cat": rng.choice("ab"),
        "long": rng.choice(["s", "é", "L" * 300, "M" * 300]),
        "flag": rng.random() < 0.5,
        "tags": rng.sample("rgb", rng.randrange(3)),
        "hidden": rng.randrange(3),
    }
    row = {name: None if rng.random() < 0.1 else value for name, value in row.items()}
    row = {name: value for name, value in row.items() if rng.random() > 0.1}
    return {"id": key, "full": rng.randrange(9), "vec": [rng.random(), 1.0]} | row


def seed(store, name="ns", kind="uint", count=160):
    rng = random.Random(count)
    ids = [i * 7 if kind == "uint" else f"k{i}é" for i in range(count)]
    rng.shuffle(ids)
    write(
        store,
        name,
        {
            "schema": {"id": kind, **SCHEMA},
            "distance_metric": "cosine_distance",
            "upsert_rows": [document(rng, key) for key in ids],
        },
    )
    return ids


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "x.db")


@pytest.fixture
def taken(monkeypatch):
    """Names of the index-only paths that answered, with limits that let small namespaces use them."""
    monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", 1)
    monkeypatch.setattr(index_settings, "attribute_cap", 5)
    monkeypatch.setattr(source_module, "WALKED_PER_READ", 10**9)
    monkeypatch.setattr(IndexedSource, "_columns_pay_off", lambda *args: True)
    names = []
    for name in PATHS:
        original = getattr(IndexedSource, name)

        def record(self, *args, name=name, original=original):
            if (result := original(self, *args)) is not None:
                names.append(name)
            return result

        monkeypatch.setattr(IndexedSource, name, record)
    return names


def outcome(source, body, info):
    try:
        return json.dumps(search(source, body, info["schema"], info["metric"])[0])
    except ValueError as exc:
        return type(exc), str(exc)


def compare(store, bodies, name="ns", scans=True):
    """Check answers, down to key order, and the accounting of scans against every document."""
    with store.transaction() as db:
        info = store.info(db, name)
        pairs = list(store.scan(db, name))
        rows, size = [row for row, _ in pairs], sum(length for _, length in pairs)
        for body in bodies:
            source = IndexedSource(store, db, info)
            assert outcome(source, body, info) == outcome(ListSource(rows), body, info), body
            if source.accounted:
                assert (source.examined, source.size) == (len(rows), size), body
            else:
                assert not scans, body


@pytest.mark.parametrize("kind", VALUES)
def test_sortable_values_order_and_tie_like_stored_ones(kind):
    declared = SCHEMA[kind]
    stored = [_normalize_value(value, declared) for value in VALUES[kind]]
    rng = random.Random(4)
    if kind == "at":
        stored += [ordered._stored_datetime(rng.randrange(-(10**13), 10**13)) for _ in range(300)]
    db = sqlite3.connect(":memory:")
    for left in stored:
        for right in stored:
            keys = ordered.sortable(left, declared), ordered.sortable(right, declared)
            assert db.execute("SELECT ?<?", keys).fetchone()[0] == (left < right), keys
            assert db.execute("SELECT ?=?", keys).fetchone()[0] == (left == right), keys
    if kind == "at":
        assert [
            ordered._stored_datetime(ordered.sortable(value, declared)) for value in stored
        ] == stored


def test_spans_match_exactly_what_the_filter_matches(store):
    seed(store)
    with store.transaction() as db:
        info = store.info(db, "ns")
        rows = list(store.documents(db, "ns"))
        reader = ordered.Reader(db, "ns", info["schema"], len(rows))
        for field, values in (VALUES | {"id": [0, 7, 8, 7 * 159, INT64, 2**64 - 1]}).items():
            for operand in values + FOREIGN.get(field, []):
                for op in RANGES:
                    leaf = [field, op, operand]
                    other = [field, random.Random(str(leaf)).choice(RANGES), values[3]]
                    for expr in (leaf, ["And", [leaf, other]], ["And", [other, leaf, leaf]]):
                        found = reader.single(expr)
                        if operand is None:
                            assert found is None
                            continue
                        test = compile_filter(expr, info["schema"])
                        wanted = {str(row["id"]) for row in rows if test(row)}
                        assert reader.keys(found, len(rows)) == wanted, expr
                        assert reader.count(found) == len(wanted), expr
                        if wanted:
                            assert reader.keys(found, len(wanted)) == wanted
                            assert reader.keys(found, len(wanted) - 1) is None
        for expr in (["n", "Eq", 1], ["hidden", "Lt", 1], ["cat", "Lt", "b"], ["tags", "Lt", ["r"]]):
            assert reader.single(expr) is None
        for expr in (["Or", [["n", "Lt", 1]]], ["And", []], ["And", [["n", "Lt", 1], ["u", "Gt", 1]]]):
            assert reader.single(expr) is None


def leaves():
    ranges = [[name, op, value] for name, vs in VALUES.items() for op in RANGES for value in vs[2:9:3]]
    return ranges + [
        ["n", "Lte", None],
        ["n", "Gt", None],
        ["at", "Lt", 1709164800001],
        ["full", "Gte", 3],
        ["id", "Gt", 300],
        ["cat", "Eq", "a"],
        ["cat", "Eq", None],
        ["cat", "NotEq", "a"],
        ["cat", "In", ["a", "zz"]],
        ["flag", "Eq", True],
        ["long", "Eq", "L" * 300],
        ["tags", "Contains", "r"],
        ["tags", "Eq", ["r", "g"]],
        ["tags", "ContainsAny", ["r", "b"]],
        ["hidden", "Eq", 1],
        ["tags", "Lt", ["r", None]],
        ["n", "Lt", "x"],
    ]


def filters(rng, depth=0):
    if depth < 2 and rng.random() < 0.5:
        op = rng.choice(["And", "And", "And", "Or", "Not"])
        if op == "Not":
            return [op, filters(rng, depth + 1)]
        return [op, [filters(rng, depth + 1) for _ in range(rng.randrange(1, 4))]]
    return rng.choice(leaves())


SORTS = [
    *([name, way] for name in (*VALUES, "full", "id", "cat") for way in ("asc", "desc")),
    [["n", "desc"], ["id", "asc"]],
    [["at", "asc"], ["id", "asc"]],
    [["full", "asc"], ["id", "desc"]],
    [["full", "asc"], ["n", "desc"]],
    [["full", "asc", "x"]],
    [["full", "down"]],
    ["tags", "asc"],
]
SPECS = [
    {"n": ["Count"]},
    {"n": ["Count"], "again": ["Count"]},
    {"n": ["Count"], "s": ["Sum", "f"]},
    {"c": ["Count", "u"], "low": ["Min", "at"], "high": ["Max", "u"], "d": ["Distinct", "cat"]},
    {"a": ["Avg", "f"], "x": ["CountDistinct", "long"], "p": ["ApproxPercentile", "n", 0.5]},
    {"q": ["Sum", ["Div", "full", "n"]]},
    {"h": ["Sum", "hidden"]},
]
GROUPS = [
    *([name] for name in (*VALUES, "full", "cat", "long", "flag", "id", "hidden", "tags")),
    [{"alias": "cat"}],
    [{"tag": ["ForEachUnique", "tags"]}],
    [{"hour": ["DateTrunc", "hour", "at"]}, "flag"],
    ["cat", "full"],
]


def part(rng, kind=None):
    """A random sort, aggregation or grouped aggregation."""
    kind = kind or rng.choice(["sort", "aggregate", "group"])
    body = {"filters": filters(rng)} if rng.random() < 0.7 else {}
    if kind == "sort":
        body |= {"rank_by": rng.choice(SORTS), "limit": rng.choice([1, 3, 17, 40, 159, 160, 500])}
        body |= rng.choice([{}, {"include_attributes": True}, {"include_attributes": ["vec", "n"]}])
        if rng.random() < 0.1:
            body["limit"] = {"total": 9, "per": {"attributes": ["cat"], "limit": 2}}
        if rng.random() < 0.1:
            body["compute_attributes"] = {"d": ["vec", "VectorDist", [1, 0]]}
    else:
        body["aggregate_by"] = rng.choice(SPECS)
        if kind == "group":
            body["group_by"] = rng.choice(GROUPS)
    if kind != "aggregate" and rng.random() < 0.3:
        body["offset"] = rng.choice([1, 16, 150])
    return body


@pytest.mark.parametrize("kind", ["uint", "string"])
def test_random_queries_equal_a_full_scan(store, taken, kind):
    ids = seed(store, kind=kind)
    rng = random.Random(8)
    compare(store, [part(rng) for _ in range(700)], scans=False)
    write(store, "branch", {"branch_from_namespace": "ns"})
    write(store, "copy", {"copy_from_namespace": "ns"})
    patches = [{"id": key, "n": 5, "f": None, "at": "2020-01-01"} for key in ids[60:80]]
    write(store, "ns", {"deletes": ids[:50], "patch_rows": patches})
    write(store, "branch", {"upsert_rows": [document(rng, key) for key in ids[:30]]})
    for name in ("ns", "branch", "copy"):
        compare(store, [part(rng) for _ in range(250)], name, scans=False)
        assert verified(store, name) == []
    queries = [{"queries": [part(rng) for _ in range(rng.randrange(2, 5))]} for _ in range(150)]
    compare(store, queries, scans=False)
    write(store, "ns", {"deletes": ids})
    compare(store, [part(rng) for _ in range(60)], scans=False)
    for name in PATHS:
        assert taken.count(name) > 25, name


@pytest.mark.parametrize("way", ["asc", "desc"])
def test_a_page_ends_inside_ties_and_nulls(store, taken, way):
    # Text keys sort 10 before 2; IDs do not. Five nulls, then ties of three.
    rows = [{"id": i, "n": None if i % 4 == 0 else i % 3, "m": 1} for i in range(20)]
    write(store, "ns", {"upsert_rows": rows})
    pages = [
        {"rank_by": ["n", way], "limit": k, "offset": o} for o in range(12) for k in range(1, 21 - o)
    ]
    compare(store, pages)
    tied = [{"rank_by": ["m", way], "limit": k, "filters": ["id", "Gt", 2]} for k in range(1, 20)]
    compare(store, tied)
    assert taken.count("_first_ordered") == len(pages) + len(tied)


def test_no_document_is_read_beyond_the_page(store, monkeypatch, taken):
    seed(store)
    read = []
    original = IndexedSource._body
    monkeypatch.setattr(
        IndexedSource, "_body", lambda self, key: read.append(key) or original(self, key)
    )
    monkeypatch.setattr(IndexedSource, "_scan_partial", lambda *args: pytest.fail("scan"))
    wide = ["n", "Gte", 0]
    for body, count in [
        ({"rank_by": ["full", "asc"], "limit": 5, "offset": 2}, 7),
        ({"rank_by": ["full", "desc"], "limit": 5, "filters": wide}, 5),
        ({"rank_by": ["id", "desc"], "limit": 1}, 1),
        (COUNT, 0),
        (COUNT | {"filters": wide}, 0),
        (COUNT | {"filters": ["And", [wide, ["cat", "Eq", "a"]]]}, 0),
        (COUNT | {"group_by": ["full"]}, 0),
        ({"aggregate_by": {"s": ["Sum", "full"], "m": ["Min", "f"]}, "filters": ["full", "Lt", 7]}, 0),
    ]:
        read.clear()
        with store.transaction() as db:
            info = store.info(db, "ns")
            source = IndexedSource(store, db, info)
            search(source, body, info["schema"], info["metric"])
            assert len(read) == count, body
            assert source.examined == 160


def test_computed_scores_still_see_every_document(store, taken):
    """BM25 statistics cover all documents, so a sort that computes a score must not read a page only."""
    text = {"text": {"type": "string", "full_text_search": True}}
    rows = [{"id": i, "n": i, "text": "coral " * (i % 4) + "reef"} for i in range(40)]
    write(store, "ns", {"schema": text, "upsert_rows": rows})
    computed = {"compute_attributes": {"score": ["text", "BM25", "coral"]}}
    compare(store, [{"rank_by": ["n", "asc"], "limit": 7} | computed])
    assert taken == []


def test_ranges_do_not_narrow_what_few_candidates_bill(store):
    """Below the candidate cap the documents read are billed, so a range must not reduce them."""
    write(store, "ns", {"upsert_rows": [{"id": i, "cat": str(i % 10), "n": i} for i in range(200)]})
    for body in (COUNT, {"aggregate_by": {"s": ["Sum", "n"]}}, {"rank_by": ["n", "asc"], "limit": 2}):
        expr = ["And", [["cat", "Eq", "3"], ["n", "Lt", 50]]]
        with store.transaction() as db:
            info = store.info(db, "ns")
            source = IndexedSource(store, db, info)
            search(source, body | {"filters": expr}, info["schema"], info["metric"])
            assert source.examined == 20 and not source.accounted
            # A range alone was always a scan.
            source = IndexedSource(store, db, info)
            search(source, body | {"filters": ["n", "Lt", 2]}, info["schema"], info["metric"])
            assert source.examined == 200 and source.accounted


def test_groups_with_values_too_long_for_postings(store, taken, monkeypatch):
    monkeypatch.setattr(index_settings, "disabled", set())
    rows = [{"id": i, "long": None if i % 9 == 0 else "xy"[i % 2] * (i % 5 * 100)} for i in range(90)]
    write(store, "ns", {"upsert_rows": rows})
    bodies = [COUNT | {"group_by": ["long"], "limit": 3, "offset": o} for o in range(8)]
    filtered = [body | {"filters": ["id", "Lt", 60]} for body in bodies]
    compare(store, bodies + filtered)
    assert taken == ["count_values"] * 8 + ["count_groups"] * 8
    taken.clear()
    index_settings.disabled.add("group-predicate")
    compare(store, bodies + filtered)
    assert taken == ["count_values"] * 8 + ["_aggregate_rows"] * 8
    index_settings.disabled.clear()
    # Too many to look at: the query scans.
    attributes.CANDIDATE_FRACTION = 4
    taken.clear()
    compare(store, bodies)
    assert taken == []


def test_index_follows_schema_changes(store):
    ids = seed(store, count=60)
    write(store, "ns", {"schema": {"hidden": {"filterable": True}, "n": {"filterable": False}}})
    write(store, "ns", {"schema": {"u": {"drop": True}}, "deletes": ids[:3]})
    write(store, "ns", {"patch_rows": [{"id": ids[5], "added": 1.5, "hidden": None}]})
    with store.transaction() as db:
        fields = {row[0] for row in db.execute("SELECT DISTINCT field FROM ordered")}
    assert fields == {"id", "f", "at", "full", "hidden", "added"}
    assert verified(store, "ns") == []
    rng = random.Random(2)
    compare(store, [part(rng) for _ in range(100)], scans=False)


def test_verify_reports_ordered_entries_and_sizes(store):
    seed(store, count=20)
    with store.transaction(write=True) as db:
        db.execute("UPDATE ordered SET value=value+1 WHERE field='full' AND key='7'")
        db.execute("UPDATE namespace_sizes SET bytes=bytes+1")
    problems = verified(store, "ns")
    assert [text.split(", e.g.")[0] for text in problems[:2]] == [
        "ns: 1 ordered entries missing",
        "ns: 1 unexpected ordered entries",
    ]
    assert len(problems) == 3 and problems[2].startswith("ns: namespace_sizes is ")


def test_an_aborted_write_leaves_index_and_sizes(store):
    ids = seed(store, count=30)
    with pytest.raises(RuntimeError):
        with store.transaction(write=True) as db:
            store.write(db, "ns", {"deletes": ids[:9], "upsert_rows": [document(random.Random(1), 999)]})
            raise RuntimeError("abort")
    assert verified(store, "ns") == []


def as_format_4(store):
    """Turn a database into what the build before the ordered index wrote."""
    with store.transaction(write=True) as db:
        for name in ("size_insert", "size_delete"):
            db.execute(f"DROP TRIGGER {name}")
        for name in ("ordered", "namespace_sizes"):
            db.execute(f"DROP TABLE {name}")
        db.execute("UPDATE index_meta SET version=4")


def test_upgrade_adds_only_what_format_4_lacks(tmp_path, monkeypatch, taken):
    store = Store(tmp_path / "x.db")
    seed(store)
    write(store, "stale", {"upsert_rows": [{"id": 1, "n": 1}]})
    as_format_4(store)
    upgraded = Store(tmp_path / "x.db")
    with upgraded.transaction(write=True) as db:
        codec = Codec(read_layout(db, "stale"), upgraded.keys)
        upgraded.insert(db, "stale", codec, 2, encode({"id": 2, "n": 2}))
    rng = random.Random(6)
    bodies = [part(rng) for _ in range(120)]
    compare(upgraded, bodies, scans=False)
    assert taken == []  # Not trusted before the backfill.
    rebuilt = []
    original = index.rebuild
    monkeypatch.setattr(index, "rebuild", lambda *args: rebuilt.append(args[2]) or original(*args))
    index.backfill(upgraded)
    # A write that no index update accounted for makes the old index unusable, not upgradable.
    assert rebuilt == ["stale"]
    for name in ("ns", "stale"):
        assert verified(upgraded, name) == []
        with upgraded.transaction() as db:
            assert index.valid(db, upgraded.info(db, name))
    compare(upgraded, bodies, scans=False)
    assert set(taken) == set(PATHS)


def test_sizes_stay_exact_when_another_build_writes(store):
    seed(store, count=20)
    with store.transaction(write=True) as db:
        codec = Codec(read_layout(db, "ns"), store.keys)
        db.execute("DELETE FROM docs WHERE name='ns' AND key='7'")
        store.insert(db, "ns", codec, 999, encode({"id": 999, "full": 1}))
        assert not index.valid(db, store.info(db, "ns"))
    with store.transaction() as db:
        assert source_module.payload_totals(db, "ns")[:] == index_meta.measured_totals(db, "ns")[:]
        assert db.execute("SELECT count(*) FROM namespace_sizes").fetchone()[0] == 1


def test_sort_of_few_matches_reads_them_instead_of_walking(store, monkeypatch, taken):
    monkeypatch.setattr(source_module, "WALKED_PER_READ", 28)
    rows = [{"id": i, "cat": "ab"[i % 40 == 0], "n": i} for i in range(400)]
    write(store, "ns", {"upsert_rows": rows})
    for expr, walked in ((["cat", "Eq", "b"], False), (["cat", "Eq", "a"], True)):
        taken.clear()
        body = {"rank_by": ["n", "desc"], "limit": 9, "filters": expr}
        with monkeypatch.context() as patch:
            patch.setattr(index_settings, "disabled", {"walk-predicate"})
            compare(store, [body])
        assert taken == ["_first_ordered"] * walked
        # A predicate sorts the few keys itself, so only the page is read.
        taken.clear()
        compare(store, [body])
        assert taken == ["_first_ordered"]


def test_aggregations_use_columns_only_where_they_cost_less(store):
    rows = [{"id": i, **{name: i for name in "abcd"}} for i in range(1000)]
    write(store, "ns", {"upsert_rows": rows})
    with store.transaction() as db:
        source = IndexedSource(store, db, store.info(db, "ns"))
        assert [source._columns_pay_off(1000, columns) for columns in (1, 3, 4)] == [True, True, False]
        # A quarter of the documents can be read by key.
        assert source._columns_pay_off(250, 1) and not source._columns_pay_off(250, 2)
        assert source._columns_pay_off(251, 2) and not source._columns_pay_off(10, 1)


def test_an_and_of_very_many_comparisons(store, taken):
    seed(store)
    many = ["And", [["n", "Gt", value] for value in range(-2994, 6)]]
    bodies = [COUNT | {"filters": many}, {"rank_by": ["n", "asc"], "limit": 9, "filters": many}]
    compare(store, bodies + [COUNT | {"filters": ["And", [many, ["full", "Lt", 5]]]}])
    assert taken == ["count_matches", "_first_ordered", "count_matches"]


def test_values_of_another_type_are_left_to_the_documents(store, taken):
    """Documents written past the API: the index must neither fail on them nor hide them."""
    seed(store)
    odd = [{"id": 1, "f": 2, "at": "2024-01-01T00:00:00Z", "full": 3}, {"id": 2, "n": 1.5, "full": 3}]
    with store.transaction(write=True) as db:
        codec = Codec(read_layout(db, "ns"), store.keys)
        for row in odd:
            store.insert(db, "ns", codec, row["id"], encode(row))
        index.rebuild(store, db, "ns")
    assert verified(store, "ns") == []
    leaves = [["n", "Lt", 7], ["f", "Gte", 0], ["at", "Lt", 1709164800001]]
    odd_part = [COUNT | {"filters": leaf} for leaf in leaves]
    odd_part += [{"rank_by": [name, "asc"], "limit": 90} for name in ("n", "f", "at")]
    odd_part += [{"aggregate_by": {"m": ["Max", name]}} for name in ("f", "at")]
    compare(store, odd_part)
    # The equality postings hold any value of `n` as JSON; the other two have no other index.
    assert taken == ["_aggregate_rows"]
    taken.clear()
    compare(store, [COUNT | {"filters": ["full", "Lt", 7]}, {"rank_by": ["u", "asc"], "limit": 90}])
    assert taken == ["count_matches", "_first_ordered"]


def test_a_filter_a_document_can_fail_is_left_to_the_scan(tmp_path, monkeypatch):
    """An empty range must not hide a comparison that fails on a stored array."""
    store = Store(tmp_path / "x.db")
    rows = [{"id": i, "p": i, "a": [1, 2] if i % 50 == 3 else [5]} for i in range(400)]
    write(store, "ns", {"schema": {"id": "uint", "p": "int", "a": "[]int"}, "upsert_rows": rows})
    failing = ["And", [["a", "Lt", [1, None]], ["p", "Lt", -1]]]
    filters = ["Or", [failing, ["p", "Gte", 0]]]
    bodies = [
        {"rank_by": ["p", "asc"], "limit": 3, "filters": filters},
        {"aggregate_by": {"n": ["Count"]}, "filters": filters},
        {"aggregate_by": {"n": ["Sum", "p"]}, "filters": filters},
    ]
    for body in bodies:
        outcomes = []
        for enabled in ("1", "0"):
            monkeypatch.setenv("REEF_INDEX", enabled)
            with store.transaction() as db:
                info = store.info(db, "ns")
                source = (
                    IndexedSource(store, db, info)
                    if enabled == "1"
                    else ListSource(list(store.documents(db, "ns")))
                )
                try:
                    outcomes.append(search(source, body, info["schema"], info["metric"]))
                except ValueError as error:
                    outcomes.append(str(error))
        assert isinstance(outcomes[1], str), body
        assert outcomes[0] == outcomes[1], body


def test_a_format_4_index_serves_and_follows_writes_until_it_is_upgraded(tmp_path, monkeypatch, taken):
    """Before the upgrade the old index answers what it always could, and writes keep it usable."""
    store = Store(tmp_path / "x.db")
    seed(store)
    as_format_4(store)
    old = Store(tmp_path / "x.db")
    write(old, "ns", {"upsert_rows": [document(random.Random(5), 5)], "deletes": [7]})
    with old.transaction() as db:
        info = old.info(db, "ns")
        assert index.indexed(db, info) and not index.current(db, info)
        source = IndexedSource(old, db, info)
        assert source.indexed and not source.covered and source.ranges is None
    rng = random.Random(8)
    bodies = [part(rng) for _ in range(120)]
    compare(old, bodies, scans=False)
    assert taken == []  # Nothing reads the structures that format 4 lacks.
    rebuilt = []
    original = index.rebuild
    monkeypatch.setattr(index, "rebuild", lambda *args: rebuilt.append(args[2]) or original(*args))
    index.backfill(old)
    assert rebuilt == []  # The light upgrade was enough: the write had kept the index valid.
    assert verified(old, "ns") == []
    with old.transaction() as db:
        assert index.current(db, old.info(db, "ns"))
    compare(old, bodies, scans=False)
    assert set(taken) == set(PATHS)
