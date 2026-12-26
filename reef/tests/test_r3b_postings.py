"""An attribute has its postings in one table, and what an older release wrote stays in use."""

import json
import random

import pytest
from conftest import add_doubled_postings, verified, write
from test_r2b_attribute_indexes import KINDS, TEXTS, VALUES, compare, document, seed

from reef import attributes, builder, index, ordered
from reef import source as source_module
from reef.config import index_settings
from reef.index_meta import DOUBLED_FORMAT, NUMERIC_FORMAT, UPGRADABLE_FORMAT, read_meta
from reef.source import IndexedSource
from reef.store import Store

EQUALITIES = ("Eq", "NotEq", "In", "NotIn")
ELEMENTS = ("Contains", "NotContains", "ContainsAny", "NotContainsAny", "Eq")


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "x.db")


def fields_of(store, table):
    with store.transaction() as db:
        return {row[0] for row in db.execute(f"SELECT DISTINCT field FROM {table}")}


def test_no_value_is_in_two_tables(store):
    row = {name: VALUES[kind.removeprefix("[]")][1] for name, kind in KINDS.items()}
    row |= {name: [row[name]] for name, kind in KINDS.items() if kind.startswith("[]")}
    schema = {"id": "string", "flag": "bool", **KINDS}
    write(store, "ns", {"schema": schema, "upsert_rows": [{"id": "a", "flag": True, **row}]})
    assert fields_of(store, "attrs") == {"id", "flag"}
    assert fields_of(store, "ordered") == KINDS.keys()
    assert verified(store, "ns") == []


def equality(rng):
    """Return a random equality on a scalar or an array, some with null or a value no row has."""
    name = rng.choice([*KINDS])
    kind = KINDS[name].removeprefix("[]")
    values = [*VALUES[kind], *(["none", "x" * 300, 'ab"c'] if kind == "string" else [])]
    array = KINDS[name].startswith("[]")
    op = rng.choice(ELEMENTS if array else EQUALITIES)
    if op.endswith(("In", "Any")) or op == "Eq" and array:
        return [name, op, rng.choices(values, k=rng.randrange(4))]
    return [name, op, None if rng.random() < 0.1 and not array else rng.choice(values)]


def query(rng):
    """Return a query that reads equality postings, groups or whole columns."""
    expr = equality(rng)
    if rng.random() < 0.4:
        expr = [rng.choice(["And", "Or"]), [expr, equality(rng)]]
    name = rng.choice([name for name, kind in KINDS.items() if not kind.startswith("[]")])
    array = rng.choice(["ints", "uints", "bools", "uuids", "strings"])
    count = {"n": ["Count"]}
    body = rng.choice(
        [
            {"rank_by": ["id", "asc"], "limit": 300},
            {"rank_by": ["full", "desc"], "limit": 7},
            {"aggregate_by": count},
            {"aggregate_by": count | {"d": ["CountDistinct", "t"], "e": ["CountDistinct", "s"]}},
            {"aggregate_by": count, "group_by": [name], "limit": 500},
            {"aggregate_by": count | {"d": ["CountDistinct", "s"]}, "group_by": ["full"], "limit": 500},
            {"aggregate_by": {"m": ["Max", "n"]}, "group_by": ["g", name], "limit": 500},
            {"aggregate_by": count, "group_by": [{"g": ["ForEachUnique", array]}], "limit": 500},
        ]
    )
    return body | ({} if rng.random() < 0.2 else {"filters": expr})


@pytest.mark.parametrize("fraction", [1, 4])
@pytest.mark.parametrize("kind", ["uint", "string", "uuid"])
def test_equalities_groups_and_columns_answer_as_the_scan_does(store, monkeypatch, kind, fraction):
    monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", fraction)
    monkeypatch.setattr(source_module, "SCAN_COST", 100)
    rng = random.Random(f"{kind}/{fraction}")
    seed(store, rng, kind)
    assert verified(store, "ns") == []
    paths = compare(store, [query(rng) for _ in range(900)])
    assert {"candidates", "count-index", "group-index", "ordered-walk"} <= paths.keys()


@pytest.mark.parametrize("text", [*TEXTS, "\x00" * 100, '"' * 200])
def test_a_text_is_looked_up_if_its_whole_form_is_stored(store, monkeypatch, text):
    """Check that the limit counts the bytes of the text itself and not those of its JSON form."""
    monkeypatch.setattr(attributes, "CANDIDATE_FRACTION", 1)
    write(store, "ns", {"schema": {"s": "string"}, "upsert_rows": [{"id": 1, "s": text}, {"id": 2}]})
    with store.transaction() as db:
        info = store.info(db, "ns")
        source = IndexedSource(store, db, info)
        expr = ["s", "Eq", text]
        found = attributes.matching_keys(source, expr, info["schema"], source.ranges)
        assert found == ({"1"} if ordered.fits(text) else None)
        assert source.count_values("s", info["schema"]) == {text: 1, None: 1}


def as_format(store, version):
    """Turn an index into what a release that wrote every posting into `attrs` left behind."""
    with store.transaction(write=True) as db:
        add_doubled_postings(store, db, "ns")
        kept = ordered.sorted_fields(store.info(db, "ns")["schema"])
        if version != DOUBLED_FORMAT:
            for (field,) in db.execute("SELECT DISTINCT field FROM ordered").fetchall():
                if version == UPGRADABLE_FORMAT or field not in kept:
                    db.execute("DELETE FROM ordered WHERE field=?", (field,))
        db.execute("UPDATE index_meta SET version=?", (version,))


@pytest.mark.parametrize("version", [UPGRADABLE_FORMAT, NUMERIC_FORMAT, DOUBLED_FORMAT])
@pytest.mark.parametrize("in_steps", [False, True])
def test_an_older_index_answers_and_follows_writes_until_it_is_upgraded(
    store, monkeypatch, version, in_steps
):
    monkeypatch.setattr(index_settings, "drain_pause", 0)
    monkeypatch.setattr(index, "rebuild", lambda *args: pytest.fail("rebuilt"))
    if in_steps:
        for name, value in (("FIRST_WORK_MS", 0), ("GROUP_ROWS", 7), ("CLEAR_ROWS", 200)):
            monkeypatch.setattr(builder, name, value)
    else:
        monkeypatch.setattr(builder, "GROUP_ROWS", 1000)
    rng = random.Random(version)
    keys = seed(store, rng)
    as_format(store, version)
    bodies = [query(rng) for _ in range(60)]
    versions = []

    def act():
        rows = [document(rng, key) for key in rng.sample(keys, 4)]
        write(store, "ns", {"upsert_rows": rows[:2], "deletes": [rows[2]["id"]]})
        write(store, "ns", {"patch_rows": [{"id": rows[3]["id"], "s": "ab", "ints": [7]}]})
        compare(store, rng.sample(bodies, 3))
        with store.transaction() as db:
            versions.append(read_meta(db, "ns").version)
        assert versions[-1] == UPGRADABLE_FORMAT or verified(store, "ns") == []

    act()
    if in_steps:

        def next_size(*args, **options):
            if len(versions) < 120 and rng.random() < 0.6:
                act()
            return 0

        monkeypatch.setattr(builder, "next_size", next_size)
    index.backfill(store)
    act()
    assert set(versions) - {version, DOUBLED_FORMAT} == {index.FORMAT}
    assert not in_steps or DOUBLED_FORMAT in versions
    assert verified(store, "ns") == []
    assert fields_of(store, "attrs") == set()
    compare(store, bodies)


def test_an_unfinished_filter_set_goes_on_after_the_upgrade(store, monkeypatch):
    """Check that the postings an older release had already added to the set are deleted too."""
    monkeypatch.setattr(index_settings, "drain_pause", 0)
    monkeypatch.setattr(index, "rebuild", lambda *args: pytest.fail("rebuilt"))
    rng = random.Random(3)
    seed(store, rng)
    as_format(store, DOUBLED_FORMAT)
    write(store, "ns", {"schema": {"s": {"type": "string", "filterable": False}}})
    write(store, "ns", {"schema": {"s": {"type": "string", "filterable": True}}})
    with store.transaction(write=True) as db:
        builder._record(db, "ns", "filters", "s", "s", "building")
        db.execute("UPDATE field_sets SET cursor='35'")
        db.execute("DELETE FROM ordered WHERE field='s' AND key>'35'")
        posted = db.execute("SELECT key FROM ordered WHERE field='s'").fetchall()
        db.executemany("INSERT INTO attrs VALUES('ns','s','\"old\"',?)", posted)
        described = index.signature(store.info(db, "ns")["schema"], "cosine_distance")
        db.execute("UPDATE index_meta SET signature=?,version=?", (described, DOUBLED_FORMAT))
    index.backfill(store)
    builder.run_sets(store, "ns")
    assert verified(store, "ns") == []
    assert fields_of(store, "attrs") == set()
    assert json.dumps(compare(store, [{"aggregate_by": {"n": ["Count"]}, "filters": ["s", "Eq", "ab"]}]))
