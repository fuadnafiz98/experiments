"""Keys read from SQLite as one value per column equal the rows that a cursor returns."""

import base64
import json
import random
import sqlite3

import pytest
from conftest import write

from reef import bulk, ordered
from reef.config import index_settings
from reef.deadline import QueryTimeout, query_deadline
from reef.layout import Codec, read_layout
from reef.models import search
from reef.source import IndexedSource, ListSource
from reef.store import Store, encode
from tests import differential

# Every character class that JSON escapes or an implementation could cut, split or replace.
TEXTS = [
    *("", "\0", "\0\0", "a\0b", '"', 'say "hi"', "\\", "back\\slash", '\\"', "\\u0000", "\\ud800"),
    *("\x01\x1f\x7f\x80", "\t\r\n\b\f", "\u2028\u2029", "é", "e\u0301", "\ud7ff", "\ue000", "\ufeff"),
    *("\uffff", "\U00010000", "\U0010ffff", "𝄞", "🐠" * 90, "[1]", '{"a":1}', "null", "1", "01", " "),
]
# 17 significant digits are needed for these, and -0.0 and infinity have no JSON form.
FLOATS = [0.30000000000000004, 0.1, -0.0, 0.0, 1.7976931348623157e308, 5e-324, 1 / 3, float("inf")]
INTEGERS = [0, 1, -1, 2**53 + 1, 2**63 - 1, -(2**63)]


@pytest.fixture
def db():
    """Tables shaped like the index tables, holding every text in every place of a sort."""
    rng = random.Random(16)
    db = sqlite3.connect(":memory:")
    db.execute(
        """CREATE TABLE entries(name TEXT, value, key TEXT, number INTEGER,
        PRIMARY KEY(name, value, key)) WITHOUT ROWID"""
    )
    values = [*FLOATS, *INTEGERS, *TEXTS, b"", b"\xff"]
    for name in "ab":
        rows = {
            (name, rng.choice(values), rng.choice(TEXTS) + rng.choice(TEXTS)): rng.choice(INTEGERS)
            for _ in range(600)
        }
        db.executemany(
            "INSERT OR IGNORE INTO entries VALUES(?,?,?,?)", [(*k, n) for k, n in rows.items()]
        )
        db.executemany("INSERT INTO entries VALUES(?,?,?,?)", [(name + "k", 0, t, 1) for t in TEXTS])
    yield db
    db.close()


@pytest.fixture(params=["arrays", "rows because of SQLite", "rows because of the switch"])
def form(request, monkeypatch, db):
    """Each way of reading; afterwards, check that it was the one in use."""
    statements = []
    db.set_trace_callback(statements.append)
    if request.param == "rows because of SQLite":
        monkeypatch.setattr(bulk, "AVAILABLE", False)
    elif request.param == "rows because of the switch":
        monkeypatch.setattr(index_settings, "disabled", {"bulk"})
    yield request.param
    reads = [sql for sql in statements if "entries" in sql and "today" not in sql]
    assert reads and all(("json_group_array" in sql) == (request.param == "arrays") for sql in reads)


def rows(db, sql, params):
    return db.execute(f"{sql} /* today */", params).fetchall()


def joined(pages, width):
    """The rows of all pages, and the number of rows of each."""
    pages = list(pages)
    assert all(len(page) == width for page in pages)
    return [row for page in pages for row in zip(*page, strict=True)], [len(page[0]) for page in pages]


def test_this_sqlite_is_read_in_bulk():
    assert bulk.AVAILABLE


@pytest.mark.parametrize("size", [1, 7, 34, 50_000])
def test_pages_equal_the_rows_of_a_cursor(db, form, monkeypatch, size):
    monkeypatch.setattr(bulk, "PAGE", size)
    names = "key", "number"
    for name in ("ak", "none"):
        expected = rows(
            db, "SELECT key,number FROM entries WHERE name=? AND value=0 ORDER BY key", (name,)
        )
        for limit in (None, 0, 1, 6, 7, 8, len(TEXTS), len(TEXTS) + 1):
            pages = bulk.pages(db, "entries WHERE name=? AND value=0", (name,), names, limit=limit)
            found, sizes = joined(pages, 2)
            assert found == expected[:limit]
            assert not sizes or max(sizes) <= size and set(sizes[:-1]) <= {size} and sizes[-1] > 0
    keys = bulk.keys(db, "entries WHERE name=? AND value=0", ("ak",), limit=9)
    assert keys == sorted(TEXTS)[:9]


@pytest.mark.parametrize("size", [1, 7, 34, 50_000])
def test_pages_sorted_by_a_column_of_any_type(db, form, size):
    """Equal values, some of different types, lie on both sides of a page boundary."""
    ends = [
        ("", ()),
        (" AND value>=? AND value<?", (0, "b")),
        (" AND value>? AND value>=?", (-0.0, 0.1)),
    ]
    for rest, operands in ends:
        sql = f"SELECT key FROM entries WHERE name=?{rest} ORDER BY value,key"
        for limit in (None, 100):
            found = bulk.keys(
                db,
                "entries WHERE name=?",
                ("a",),
                order=("value", "key"),
                rest=rest,
                rest_params=operands,
                limit=limit,
                size=size,
            )
            assert len(found) > 50
            assert found == [key for (key,) in rows(db, sql, ("a", *operands))][:limit]


def test_columns_keep_the_order_and_the_limit_of_a_statement(db, form):
    for tail in ("ORDER BY number DESC,key LIMIT 9", "ORDER BY key", "AND number>5 LIMIT 0"):
        sql = f"SELECT number,key FROM entries WHERE name=? AND value=0 {tail}"
        numbers, keys = bulk.columns(db, sql, ("bk",), ("number", "key"))
        assert list(zip(numbers, keys, strict=True)) == rows(db, sql, ("bk",))


def test_random_statements(db, form):
    rng = random.Random(3)
    for _ in range(300):
        low, high = rng.choice(INTEGERS + TEXTS), rng.choice(INTEGERS + TEXTS)
        limit, size = rng.choice([None, rng.randrange(1, 300)]), rng.randrange(5, 200)
        source, params = "entries WHERE name=? AND number>?", (rng.choice("ab"), rng.choice(INTEGERS))
        operators = f" AND value{rng.choice(['>', '>='])}? AND value{rng.choice(['<', '<='])}?"
        found, _ = joined(
            bulk.pages(
                db,
                source,
                params,
                ("number", "key"),
                order=("value", "key"),
                rest=operators,
                rest_params=(low, high),
                limit=limit,
                size=size,
            ),
            2,
        )
        sql = f"SELECT number,key FROM {source}{operators} ORDER BY value,key"
        assert found == rows(db, sql, (*params, low, high))[:limit]


@pytest.mark.parametrize("fault", ["cuts at a zero byte", "has no JSON functions", "writes bad JSON"])
def test_the_self_test_refuses_an_unfit_sqlite(monkeypatch, fault):
    assert bulk._survives()
    arrays = bulk._arrays

    def faulty(*args):
        if fault == "has no JSON functions":
            raise sqlite3.OperationalError("no such function: json_group_array")
        if fault == "writes bad JSON":
            raise ValueError("Unterminated string")
        (numbers, texts), greatest = arrays(*args)
        return [numbers, [text.partition("\0")[0] for text in texts]], greatest

    monkeypatch.setattr(bulk, "_arrays", faulty)
    assert not bulk._survives()


def test_an_expired_deadline_stops_before_the_next_statement(db, monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("reef.deadline.monotonic", lambda: clock[0])
    statements = []
    db.set_trace_callback(statements.append)
    with pytest.raises(QueryTimeout), query_deadline(10):
        pages = bulk.pages(db, "entries WHERE name=? AND value=0", ("ak",), ("key",), size=7)
        assert len(next(pages)[0]) == 7
        clock[0] = 11
        next(pages)
    assert len(statements) == 1


def test_each_page_of_the_index_tables_is_a_seek(tmp_path, monkeypatch):
    """Later pages neither sort nor read the earlier ones again."""
    store = Store(tmp_path / "x.db")
    schema = {
        "id": "uint",
        "n": "int",
        "cat": "string",
        "text": {"type": "string", "full_text_search": True},
    }
    documents = [{"id": i, "n": i // 9, "cat": "abc"[i % 3], "text": "coral kelp"} for i in range(300)]
    write(store, "ns", {"schema": schema, "upsert_rows": documents})
    monkeypatch.setattr(bulk, "PAGE", 40)
    counts = {
        "attrs WHERE name=? AND field=? AND value=?": (("ns", "cat", '"a"'), {}, 100),
        "postings WHERE name=? AND field=? AND term=?": (("ns", "text", "coral"), {}, 300),
        "docs WHERE name=?": (("ns",), {}, 300),
        "attrs WHERE name=? AND field=?": (("ns", "cat"), {"order": ("value", "key")}, 300),
        "ordered WHERE name=? AND field=?": (
            ("ns", "n"),
            {"order": ("value", "key"), "rest": " AND value>=? AND value<?", "rest_params": (2, 30)},
            252,
        ),
    }
    with store.transaction() as db:
        for source, (params, options, count) in counts.items():
            statements = []
            db.set_trace_callback(statements.append)
            assert len(bulk.keys(db, source, params, **options)) == count
            db.set_trace_callback(None)
            assert len(statements) == count // 40 + 1
            bound = "(value,key)>(?,?)" if options else "key>?"
            for page, sql in enumerate(statements):
                plan = " ".join(row[3] for row in db.execute(f"EXPLAIN QUERY PLAN {sql}"))
                assert "PRIMARY KEY" in plan and "TEMP B-TREE" not in plan, plan
                assert (bound in plan) == (page > 0), plan


def test_float_groups_and_sums_keep_every_bit(tmp_path, monkeypatch):
    """SQLite writes floats into JSON with 15 digits, so the ordered values are not read in bulk."""
    monkeypatch.setattr(bulk, "PAGE", 7)
    monkeypatch.setattr(IndexedSource, "_columns_pay_off", lambda *args: True)
    store = Store(tmp_path / "x.db")
    stored = [value for value in FLOATS if value != float("inf")]
    documents = [{"id": i, "f": stored[i % len(stored)], "n": i % 5} for i in range(60)]
    write(store, "ns", {"schema": {"id": "uint", "f": "float", "n": "int"}, "upsert_rows": documents})
    bodies = [
        {"aggregate_by": {"n": ["Count"]}, "group_by": ["f"], "limit": 100},
        {"aggregate_by": {"n": ["Sum", "f"]}, "filters": ["f", "Lt", 1]},
        {"aggregate_by": {"n": ["Max", "f"], "m": ["Min", "f"]}},
        {"rank_by": ["f", "asc"], "limit": 9, "filters": ["n", "Lt", 4]},
    ]
    answers = []

    def compare(taken):
        with store.transaction() as db:
            info = store.info(db, "ns")
            rows = list(store.documents(db, "ns"))
            for body in bodies:
                source = IndexedSource(store, db, info)
                found = repr(search(source, body, info["schema"], info["metric"])[0])
                assert found == repr(search(ListSource(rows), body, info["schema"], info["metric"])[0])
                assert (source.scanned is None and source.partial is None) == taken, body
                answers.append(found)

    compare(taken=True)
    assert "0.30000000000000004" in answers[0] and "1.7976931348623157e+308" in answers[0]
    # An entry that no document written by a request can have: the documents answer instead.
    with store.transaction(write=True) as db:
        odd = {"id": 1000, "f": 2, "n": 9}
        store.insert(db, "ns", Codec(read_layout(db, "ns"), store.keys), 1000, encode(odd))
        entries = [("ns", *entry) for entry in ordered.entries(odd, {"f": "float", "n": "int"})]
        assert ("ns", "f", ordered.UNSORTABLE, "1000") in entries
        db.executemany("INSERT INTO ordered(name,field,value,key) VALUES(?,?,?,?)", entries)
    del bodies[1:]
    compare(taken=False)


@pytest.mark.parametrize("family", ["ordered", "count", "group", "bm25", "bm25_filter"])
def test_requests_agree_with_the_scan_when_pages_are_tiny(tmp_path, monkeypatch, family):
    floats = differential.VALUES["float"] + [0.30000000000000004, 1.7976931348623157e308, 1 / 3]
    monkeypatch.setitem(differential.VALUES, "float", floats)
    monkeypatch.setitem(differential.SHRUNK_CONSTANTS, (bulk, "PAGE"), (1, 7, 40))
    keys = tmp_path / "keys.json"
    keys.write_text(json.dumps({"k": base64.b64encode(bytes(32)).decode()}))
    monkeypatch.setenv("REEF_KEYS_FILE", str(keys))
    harness = differential.Harness(tmp_path, 16)
    try:
        harness.run(harness.differential("shrunk", family, 150))
    finally:
        harness.close()
