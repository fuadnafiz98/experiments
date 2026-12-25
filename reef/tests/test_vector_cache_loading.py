"""Columns that several searches read into memory at once stay within the memory limit."""

import random
import sqlite3
from contextlib import ExitStack, closing

import pytest
from conftest import write
from test_vector_cache import NEAR, SCHEMA, answer, rows

from reef import vector_cache
from reef.source import IndexedSource
from reef.store import Store

NAMES = [f"ns{number}" for number in range(8)]


@pytest.fixture
def store(tmp_path, monkeypatch):
    """Eight namespaces, and a memory limit that is just enough for the column of one."""
    store = Store(tmp_path / "x.db")
    for name in NAMES:
        body = {"schema": SCHEMA, "distance_metric": "cosine_distance"}
        write(store, name, body | {"upsert_rows": rows(random.Random(1), range(50))})
    monkeypatch.setenv("REEF_VECTOR_CACHE_BYTES", str(vector_cache._size(50, 4)))
    return store


def test_searches_that_load_at_once_take_the_limit_once(store):
    with closing(store._connect(False)) as db, ExitStack() as stack:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        sources = [IndexedSource(store, db, store.info(db, name)) for name in NAMES]
        loads = [stack.enter_context(vector_cache.loading(one, "v", 4)) for one in sources]
        taken = sum(load.matrix.nbytes for load in loads if load is not None)
        assert taken == 50 * 4 * 4  # Eight times as much before there was a limit.
        # A search that may not keep its column answers all the same.
        scanned = answer(store, db, NEAR, frozenset({"vector-cache"}), "ns7")
        assert answer(store, db, NEAR, name="ns7") == scanned
        assert vector_cache.used(store) == 0


def test_the_memory_is_free_again_after_a_load_that_failed(store):
    with closing(store._connect(False)) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN")
        first, second = (IndexedSource(store, db, store.info(db, name)) for name in NAMES[:2])
        with pytest.raises(ZeroDivisionError), vector_cache.loading(first, "v", 4) as load:
            assert load is not None
            raise ZeroDivisionError
        with vector_cache.loading(second, "v", 4) as load:
            assert load is not None
        assert vector_cache.load(second, "v", 4)
        assert vector_cache.used(store) == vector_cache._size(50, 4)
