"""Which way a vector search takes by default: from memory if the column fits there, else by probing.

The thresholds are lowered, so that a column of a few thousand vectors counts as a large one.
"""

import json
import threading
import uuid

import numpy as np
import pytest
from conftest import write

from reef import ann, attributes, vector_cache, warm
from reef.config import index_settings
from reef.models import search
from reef.source import IndexedSource, PlannedSource
from reef.store import Store

ROWS, DIMS = 3000, 16
SIZE = vector_cache._size(ROWS, DIMS)
NAMES = ("vector", "other")


@pytest.fixture
def lowered(monkeypatch):
    """Take columns above 1,000 vectors for large, and probe a tenth of their clusters."""
    monkeypatch.delenv("REEF_ANN_PROBES", raising=False)
    monkeypatch.delenv("REEF_ANN_EXACT_BELOW", raising=False)
    monkeypatch.setattr(ann, "DEFAULT_EXACT_BELOW", 1000)
    monkeypatch.setattr(index_settings, "min_probes", 1)
    monkeypatch.setattr(index_settings, "probe_fraction", 0.1)


def vectors(rng, clustered):
    """Return unit vectors in tight topics, or without any clusters."""
    data = rng.normal(size=(ROWS, DIMS))
    if clustered:
        data = rng.normal(size=(100, DIMS))[rng.integers(0, 100, ROWS)] + 0.1 * data
    return data / np.linalg.norm(data, axis=1, keepdims=True)


def create(path, clustered=True, names=("ns",)):
    """Create a Store whose namespaces have two large vector columns each."""
    store, rng = Store(path), np.random.default_rng(3)
    schema = {name: {"type": f"[{DIMS}]f32", "ann": True} for name in NAMES}
    for name in names:
        columns = [vectors(rng, clustered) for _ in NAMES]
        rows = [
            {"id": key, "bucket": key % 100} | dict(zip(NAMES, map(np.ndarray.tolist, both)))
            for key, both in enumerate(zip(*columns))
        ]
        body = {"schema": schema | {"id": "uint", "bucket": "uint"}, "upsert_rows": rows}
        write(store, name, body | {"distance_metric": "cosine_distance"})
    return store


def ask(store, column="vector", name="ns", kind=IndexedSource, operator="ANN", seed=0, **more):
    """Return (IDs, path, vectors compared) of a search."""
    query = np.random.default_rng(seed).normal(size=DIMS).tolist()
    with store.transaction() as db:
        info = store.info(db, name)
        source = kind(store, db, info)
        body = {"rank_by": [column, operator, query], "limit": 10} | more
        rows = search(source, body, info["schema"], info["metric"])[0]["rows"]
        return [row["id"] for row in rows], source.plans[-1].path, source.vectors


def cached(store):
    """Return the names of the cached columns."""
    return {column for _, column in vector_cache._of(store)._columns}


def allow(monkeypatch, size):
    monkeypatch.setenv(vector_cache.BYTES_VARIABLE, str(int(size)))


def test_a_large_column_that_fits_is_compared_in_memory(tmp_path, lowered):
    store = create(tmp_path / "x.db")
    for _ in range(2):
        found, path, compared = ask(store)
        assert path == "vector-exact" and compared == ROWS and cached(store) == {"vector"}
        assert found == ask(store, operator="kNN")[0]


def test_a_column_larger_than_the_memory_is_probed_and_never_loaded(tmp_path, lowered, monkeypatch):
    store = create(tmp_path / "x.db")
    allow(monkeypatch, SIZE - 1)
    for _ in range(3):
        _, path, compared = ask(store)
        assert path == "vector-probe" and compared < ROWS / 2 and not cached(store)


def test_two_columns_that_fit_one_at_a_time_do_not_push_each_other_out(tmp_path, lowered, monkeypatch):
    store = create(tmp_path / "x.db")
    allow(monkeypatch, 1.5 * SIZE)
    assert ask(store)[1] == "vector-exact"
    for _ in range(3):
        assert ask(store, "other")[1] == "vector-probe" and ask(store)[1] == "vector-exact"
        assert cached(store) == {"vector"}
    monkeypatch.setattr(vector_cache, "IN_USE_SECONDS", 0.0)
    assert ask(store, "other")[1] == "vector-exact" and cached(store) == {"other"}


def test_small_columns_do_not_push_each_other_out_either(tmp_path, monkeypatch):
    store = create(tmp_path / "x.db")
    allow(monkeypatch, 1.5 * SIZE)
    for column in ("vector", "other", "vector", "other"):
        _, path, compared = ask(store, column)
        assert path == "vector-exact" and compared == ROWS and cached(store) == {"vector"}


def test_others_probe_while_one_query_loads_the_column(tmp_path, lowered):
    store = create(tmp_path / "x.db")
    with store.transaction() as db:
        source = IndexedSource(store, db, store.info(db, "ns"))
        with vector_cache.loading(source, "vector", DIMS) as load:
            assert load is not None
            assert ask(store)[1] == "vector-probe"
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(vector_cache, "in_memory", lambda *args: True)
            with vector_cache.loading(source, "vector", DIMS):
                assert ask(store)[1] == "vector-probe"
    assert ask(store)[1] == "vector-exact"


@pytest.mark.parametrize("variable", ["REEF_ANN_EXACT_BELOW", "REEF_ANN_PROBES"])
def test_a_setting_of_the_operator_decides_alone(tmp_path, lowered, monkeypatch, variable):
    store = create(tmp_path / "x.db")
    monkeypatch.setenv(variable, "2")
    assert ask(store)[1] == "vector-probe" and not cached(store)
    if variable == "REEF_ANN_EXACT_BELOW":
        monkeypatch.setenv(variable, str(ROWS))
        allow(monkeypatch, SIZE - 1)
        assert ask(store)[1] == "vector-exact"
        monkeypatch.setenv(variable, "")
        assert ask(store)[1] == "vector-probe"


@pytest.mark.parametrize(
    "filters", [None, ["bucket", "Lt", 50], ["bucket", "Lt", 10], ["bucket", "Eq", 1]]
)
def test_a_column_without_clusters_is_not_probed(tmp_path, lowered, monkeypatch, filters):
    """Check recall where the first probes find about half of the right answers."""
    store = create(tmp_path / "x.db", clustered=False)
    monkeypatch.setattr(index_settings, "attribute_cap", 4)
    allow(monkeypatch, SIZE - 1)
    more = {"filters": filters} if filters else {}
    hits = []
    for seed in range(20):
        found, path, compared = ask(store, seed=seed, **more)
        few = filters in (["bucket", "Lt", 10], ["bucket", "Eq", 1])
        assert path == "vector-exact" and (compared < ROWS / 5 if few else compared == ROWS)
        hits += [key in found for key in ask(store, operator="kNN", seed=seed, **more)[0]]
    assert np.mean(hits) >= 0.9


def test_probing_is_tried_once_per_training(tmp_path, lowered, monkeypatch):
    store = create(tmp_path / "x.db", clustered=False)
    allow(monkeypatch, SIZE - 1)
    tried = []
    original = ann._tried
    monkeypatch.setattr(ann, "_tried", lambda *args: tried.append(original(*args)) or tried[-1])
    assert ask(store, kind=PlannedSource)[1] == "vector-probe" and not tried
    threads = [threading.Thread(target=ask, args=(store,)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    write(store, "ns", {"deletes": [1]})
    ask(store)
    assert len(tried) == 1 and 0.2 < tried[0] < ann.PROBED_RECALL
    assert ask(store, kind=PlannedSource)[1] == "vector-exact"
    ask(store, "other")
    assert len(tried) == 2


def test_the_trial_agrees_with_the_recall_of_searches(tmp_path, lowered, monkeypatch):
    for clustered in (False, True):
        store = create(tmp_path / f"{clustered}.db", clustered)
        monkeypatch.setenv("REEF_ANN_EXACT_BELOW", "1")
        hits = []
        for seed in range(100):
            found = ask(store, seed=seed)[0]
            hits += [key in found for key in ask(store, operator="kNN", seed=seed)[0]]
        with store.transaction() as db:
            source = IndexedSource(store, db, store.info(db, "ns"))
            for metric in ("cosine_distance", "euclidean_squared"):
                share = ann._tried(source, "vector", DIMS, metric)
                assert share > 0.97 if clustered else abs(share - np.mean(hits)) < 0.15
        monkeypatch.delenv("REEF_ANN_EXACT_BELOW")


def test_the_columns_of_a_deleted_namespace_leave_the_memory(tmp_path, lowered, monkeypatch):
    store = create(tmp_path / "x.db", names=("ns", "gone"))
    allow(monkeypatch, 1.5 * SIZE)
    monkeypatch.setattr(vector_cache, "SWEEP_SECONDS", 0.0)
    ask(store, name="gone")
    assert ask(store)[1] == "vector-probe"
    with store.transaction(write=True) as db:
        db.execute("DELETE FROM namespaces WHERE name='gone'")
    assert ask(store)[1] == "vector-exact"
    assert vector_cache.used(store) == SIZE
    vector_cache.forget(store, "ns")
    assert vector_cache.used(store) == 0


def test_a_warm_hint_loads_what_fits(tmp_path, lowered, monkeypatch):
    store = create(tmp_path / "x.db")
    allow(monkeypatch, 1.5 * SIZE)
    warm.Warmer(store)._warm("ns")
    assert len(cached(store)) == 1 and vector_cache.used(store) == SIZE


def test_answers_are_those_of_the_scan(tmp_path, lowered):
    store = create(tmp_path / "x.db")
    for seed in range(5):
        for more in ({}, {"filters": ["bucket", "Lt", 40]}, {"filters": ["bucket", "Eq", 7]}):
            found = ask(store, seed=seed, **more)[0]
            with pytest.MonkeyPatch.context() as patch:
                patch.setenv("REEF_INDEX", "0")
                assert json.dumps(found) == json.dumps(ask(store, seed=seed, **more)[0])


def _seen(expected):
    """What Reef returns of a value to compare: the class counts, as True equals 1."""
    return [(type(value), value) for value in expected]


@pytest.mark.parametrize("table", ["attrs", "ordered"])
@pytest.mark.parametrize("kind", ["uuid", "uint", "int", "string", "datetime"])
def test_long_operand_lists_are_encoded_as_single_operands_are(kind, table):
    plain = "0b0e7b1c-0000-4000-8000-00000000000a"
    lists = [
        [plain, plain[:-1] + "b"],
        [plain, plain.upper()],
        [plain.replace("-", "")],
        [plain, None],
        [5, 0, 2**63 - 1],
        [2**63, 1],
        [-1],
        [True, 1],
        ["2026-01-31T00:00:00Z"],
        ["a,b", plain + "," + plain],
        [],
    ]
    found = attributes.Postings("f", table, kind, False)
    for values in lists:
        try:
            expected = [found.encode(value) for value in values]
        except (ValueError, TypeError) as failure:
            with pytest.raises(type(failure)):
                found.encode_all(values)
        else:
            assert _seen(found.encode_all(values)) == _seen(expected)


@pytest.mark.parametrize("kind", ["uint", "string", "uuid"])
@pytest.mark.parametrize("cap", [1024, 4])
def test_lists_of_ids_are_answered_as_by_the_scan(tmp_path, monkeypatch, kind, cap):
    monkeypatch.setattr(index_settings, "attribute_cap", cap)
    store, rng = Store(tmp_path / "x.db"), np.random.default_rng(1)

    def named(number):
        return number if kind == "uint" else str(uuid.UUID(int=number))

    data = rng.integers(-3, 4, (400, 4)).tolist()
    rows = [{"id": named(number), "v": vector} for number, vector in enumerate(data)]
    schema = {"id": kind, "v": {"type": "[4]f32", "ann": True}}
    write(store, "ns", {"schema": schema, "upsert_rows": rows, "distance_metric": "euclidean_squared"})
    lists = [
        [named(number) for number in rng.permutation(500)[:count].tolist()] for count in (1, 20, 90)
    ]
    lists += [[named(3)] * 5, [named(7), named(8)], [named(450)], [], [1, "a"], [None], [True], [-1]]
    lists += [[named(9), str(uuid.UUID(int=10)).upper()], ["x" * 5000, named(4)], [2**64], [[1]]]

    def answered(ids):
        with store.transaction() as db:
            info = store.info(db, "ns")
            source = IndexedSource(store, db, info)
            body = {"rank_by": ["v", "ANN", [1, 0, 2, 1]], "limit": 15, "filters": ["id", "In", ids]}
            try:
                rows = search(source, body, info["schema"], info["metric"])[0]["rows"]
            except ValueError as failure:
                return str(failure)
            return json.dumps(rows)

    for ids in lists:
        found = answered(ids)
        with monkeypatch.context() as patch:
            patch.setenv("REEF_INDEX", "0")
            assert found == answered(ids), ids


def test_a_uuid_too_long_for_a_posting_is_not_looked_up(monkeypatch):
    monkeypatch.setattr(attributes, "MAX_POSTING_BYTES", 20)
    for table in ("attrs", "ordered"):
        found = attributes.Postings("f", table, "uuid", False)
        assert found.encode_all(["0b0e7b1c-0000-4000-8000-00000000000a"]) == [None]


def test_deleting_a_namespace_frees_the_memory_of_its_columns(client):
    row = {"id": 1, "vector": [1, 0]}
    body = {"distance_metric": "cosine_distance", "upsert_rows": [row]}
    query = {"rank_by": ["vector", "ANN", [1, 0]], "limit": 1}
    store = client.app.state.startup.store
    for name in ("gone", "kept"):
        assert client.post(f"/v2/namespaces/{name}", json=body).is_success
        assert client.post(f"/v2/namespaces/{name}/query", json=query).is_success
    assert vector_cache.used(store) > 0 and len(vector_cache._of(store)._columns) == 2
    assert client.delete("/v2/namespaces/gone").is_success
    assert {name for name, _ in vector_cache._of(store)._columns} == {"kept"}
